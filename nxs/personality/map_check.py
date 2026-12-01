# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The conformance checks `nxs run check` runs at one door of the NXS
Device Interface, a pod's, an NXS Camera's or a maker's device's, against
the description the door serves: the header, the region table, the
description through the paged window, the rows, the mode table, the
power-up state, the commits the manual's commit runs and refuses, the
staged set and its discard, `RUN_MS`, the `STEP` 0 rule, the epoch, the
read latch and the cells that read 0. Each check carries the word of the
cells it proves: required, constant or absent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs.version import release_text
from nxs._generated_constants import NxsMap, Personality
from nxs.personality._libnxs_map import (COMMIT_KINDS, ERRNO_EINVAL, Door, MapRefused, MapReg, MapState,
                             ParamId, ParamKind, RegionType, driver_door_serves, header_fact,
                             regions_fact, split_trailers)
from nxs.records.fields import RecordError
from nxs.records.parameters import Parameter

#: The bytes a read of the zero cells and of the latch takes at a time.
_READ = 128
#: The words of a door's cells: a cell a reader acts on, a cell that repeats its row, and a
#: cell the door serves no value in, which reads 0.
REQUIRED, CONSTANT, ABSENT = "required", "constant", "absent"
#: The words in the order `run check` prints its checks under them.
WORDS = (REQUIRED, CONSTANT, ABSENT)
#: The rows whose `MIN` and `MAX` the device paints for the mode and the frame in effect.
#: Every other row's range repeats the row's own.
MOVING_RANGES = frozenset({ParamId.EXPOSURE_US, ParamId.FRAME_RATE_MFPS})
@dataclass
class Check:
    """One conformance check: its name, whether it held, the fact read, the
    word of the cells it proves, and whether the door's state left it
    nothing to judge, its reason the fact."""
    name: str
    ok: bool
    detail: str = ""
    word: str = REQUIRED
    skipped: bool = False


@dataclass
class CheckReport:
    """What `run check` found, in order."""
    checks: List[Check] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str = "", word: str = REQUIRED) -> bool:
        self.checks.append(Check(name, bool(ok), detail, word))
        return bool(ok)

    def skip(self, name: str, reason: str, word: str = REQUIRED) -> None:
        """A check the door's state leaves nothing to judge: it holds, `reason` its detail."""
        self.checks.append(Check(name, True, reason, word, skipped=True))

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def grouped(self) -> List[Tuple[str, List[Check]]]:
        """The checks under each word that has one, in `WORDS` order, each
        word's checks in the order they ran."""
        groups = [(word, [c for c in self.checks if c.word == word]) for word in WORDS]
        return [(word, checks) for word, checks in groups if checks]

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok,
                "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail, "word": c.word,
                            "skipped": c.skipped} for c in self.checks]}


@dataclass
class _Door:
    """What the check learned of the door before its first commit: the
    header, the trailers, the rows and their owners, and the camera
    personality's law and trailer where the door serves one, the first
    trailer that carries a `CAMERA_MAP` record."""
    header: Dict[str, Any]
    trailers: List[List[Tuple[int, bytes]]]
    rows: List[Parameter]
    owners: List[int]
    info: Optional[Dict[str, Any]]
    camera: Optional[int] = None


def _in_range(row: Parameter, cell: Dict[str, int]) -> int:
    """A value the row takes in the state in effect: an enum's value in
    effect, its default where `LIVE` reads off the list, so a row judged
    with another, a CAN profile's two rates, stays a pair the device takes;
    a range's default held inside the range on its step grid, and the
    rate's fastest, the shortest frame, so the check never asks for a long
    frame."""
    if not row.is_range:
        return cell["live"] if cell["live"] in row.values else row.default
    low, high, step = cell["min"], cell["max"], max(1, cell["step"])
    if row.id == ParamId.FRAME_RATE_MFPS:
        return high
    value = min(max(row.default, low), high)

    return low + (value - low) // step * step


def _tolerance(row: Parameter, cell: Dict[str, int], line_us: int) -> int:
    """How far `LIVE` may read from a staged value: a line for the
    exposure, which the sensor counts in lines, the step for another range,
    nothing for an enum."""
    if row.id == ParamId.EXPOSURE_US:
        return line_us
    return max(1, cell["step"]) if row.is_range else 0


def _reads_back(row: Parameter, cell: Dict[str, int], value: int, live: int, line_us: int) -> bool:
    """Whether `LIVE` reads a staged value back: the rate within a line and
    a microsecond of the frame period it asks for, since the sensor counts
    the frame in lines; another row within its tolerance."""
    if row.id == ParamId.FRAME_RATE_MFPS:
        return value > 0 and live > 0 and abs(1e9 / live - 1e9 / value) <= line_us + 1
    return abs(live - value) <= _tolerance(row, cell, line_us)


def _index(rows: Sequence[Parameter], pid: int, owners: Optional[Sequence[int]] = None,
           owner: int = 0) -> Optional[int]:
    """The first row of id `pid`, of personality `owner` when `owners` is given."""
    return next((i for i, r in enumerate(rows) if r.id == pid and (owners is None or owners[i] == owner)),
                None)


def _live_of(door: Door, rows: Sequence[Parameter], owners: Sequence[int], pid: int,
             owner: int = 0) -> Optional[int]:
    """The `LIVE` cell of personality `owner`'s row of id `pid`, None where
    it serves none: the mode and the stream state a host reads in the rows."""
    i = _index(rows, pid, owners, owner)
    return door.cells(rows[:i + 1])[i]["live"] if i is not None else None


def _valued(value: int, row: Parameter) -> str:
    """A value with the row's unit, as a check line names it."""
    return f"{value} {row.unit}" if row.unit else str(value)


def _named(state: int) -> str:
    """A `STATE` value by its name, as a check line names it."""
    return MapState._NAMES.get(int(state), str(state))


def check(door: Door, others: Sequence[Door] = (), bus: Optional[str] = None) -> CheckReport:
    """The conformance checks at `door` against the description it serves,
    `others` the doors found beside it, which must serve its camera rows at
    the same indices. `bus` is the path of the door's bus, where the
    identity of a release 1.2 NXS Pod's camera door, and of no other door,
    asks for the door it straps (`pod_source.camera_door_at`).
    The checks stop at a door whose identity, header or region table this
    tool does not read, at a description or rows that do not decode, at a
    camera run that does not end READY, and at a commit the door refuses to
    take. A door that reads INERT takes no commit: the commit checks are
    skipped there with that reason."""
    report = CheckReport()
    learned = _check_layout(report, door, bus)
    if learned is None:
        return report
    modes = _check_modes(report, door, learned)
    if modes is None:
        return report
    table, default_row, law = modes
    line_us = max(1, round(law["line_time_ns"] / 1000)) if law is not None else 1
    from nxs.personality.map_check_cells import check_power_up, check_zero_cells
    check_power_up(report, door, learned, default_row, law, line_us)
    # The row the camera ran before the check, which the mode switch returns it to.
    ran = (_live_of(door, learned.rows, learned.owners, ParamId.MODE, learned.camera)
           if learned.camera is not None else None)
    found_row = next((r for r in table if r["value"] == ran), default_row)
    check_zero_cells(report, door, learned)
    try:
        if not _check_commits(report, door, learned, table, default_row, found_row, line_us):
            return report
        _check_read_latch(report, door)
        _check_epoch(report, door, learned)
        for other in others:
            _check_beside(report, door, other, learned)
    except MapRefused as exc:
        report.add("commit", False, str(exc))
    return report


def _check_modes(report: CheckReport, door: Door,
                 learned: _Door) -> Optional[Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]],
                                                   Optional[Dict[str, Any]]]]:
    """The mode table, its default row and, where the door serves a camera
    personality, the default row's law. None once the mode table check
    failed or the table names no default row."""
    table = door.mode_table()
    default_row = next((r for r in table if r["flags"] & NxsMap.MODE_FLAG_DEFAULT), table[0] if table else None)
    if learned.info is None:
        return table, default_row, None
    if not _check_mode_table(report, learned, table) or default_row is None:
        return None

    return table, default_row, learned.info["law_modes"][table.index(default_row)]


def _check_commits(report: CheckReport, door: Door, learned: _Door, table: Sequence[Dict[str, Any]],
                   default_row: Optional[Dict[str, Any]], found_row: Optional[Dict[str, Any]],
                   line_us: int) -> bool:
    """The checks that commit, skipped at a door that reads INERT. False
    once the camera personality's default run did not end READY, which
    stops the check."""
    rows, owners, camera = learned.rows, learned.owners, learned.camera
    if door.u8(MapReg.STATE) == MapState.INERT:
        # The host writes no COMMIT a door ignores: a RUN through its
        # main door configures it first.
        report.skip("commit", "the door reads INERT: no run has configured it, so it takes no commit")
        return True
    if learned.info is not None:
        if not _run_default(report, door, rows, owners, camera, default_row):
            return False
        state, mode = door.u8(MapReg.STATE), _live_of(door, rows, owners, ParamId.MODE, camera)
        report.add("ready", state == MapState.READY and mode == default_row["value"],
                   f"STATE {_named(state)}, the mode row's LIVE {mode}")
    timings = _check_rows(report, door, rows, line_us)
    _check_refusals(report, door, learned)
    _check_staged_set(report, door, rows, owners)
    if learned.info is not None:
        _check_trigger(report, door, rows, owners, camera)
    _check_gate(report, door, learned, table, found_row)
    _check_run_times(report, door)
    _check_apply_time(report, door, timings)

    return True


def _check_layout(report: CheckReport, door: Door, bus: Optional[str] = None) -> Optional[_Door]:
    """The identity, the header, the region table, the description through
    the window and the rows: what the check learns before it commits.
    None once a check that the rest stands on failed. `bus` is the door's
    bus, as `check` takes it."""
    from nxs.personality.records import camera_map_info
    from nxs.records.fields import CAMERA_MAP

    head = _check_head(report, door, bus)
    if head is None:
        return None
    trailers = _check_description(report, door, head)
    if trailers is None:
        return None
    found = _check_owners(report, door, trailers)
    if found is None:
        return None
    rows, owners = found
    camera = next((k for k, records in enumerate(trailers) if any(int(t) == CAMERA_MAP for t, _ in records)), None)
    info = camera_map_info(trailers[camera]) if camera is not None else None

    return _Door(header=head, trailers=trailers, rows=rows, owners=owners, info=info, camera=camera)


def _check_head(report: CheckReport, door: Door, bus: Optional[str]) -> Optional[Dict[str, Any]]:
    """The identity, the header and the region table: the header, None
    once one of the three failed. `bus` is the door's bus, as `check`
    takes it."""
    from nxs.camera.pod_source import camera_door_at

    head = door.header()
    refused = door.identity_refusal(head, lambda: camera_door_at(bus, door.address))
    if not report.add("identity", refused is None,
                      refused or f"MAP_ID {head['id']:#04x}, RELEASE {release_text(head['release'])}"):
        return None
    fact = header_fact(head)
    if not report.add("header", fact is None, fact or (
            f"DOOR {head['door']}, MODULE_KIND {head['module_kind']}, {head['param_count']} rows of "
            f"{head['row_capacity']}, {head['personality_count']} personalities, {head['region_count']} regions")):
        return None
    fact = regions_fact(head)
    if not report.add("regions", fact is None, fact or ", ".join(
            f"{RegionType._NAMES.get(r['type'], r['type'])} {r['base']:#06x}+{r['size']}"
            for r in head["regions"] if r["type"] != RegionType.NONE)):
        return None

    return head


def _check_description(report: CheckReport, door: Door,
                       head: Dict[str, Any]) -> Optional[List[List[Tuple[int, bytes]]]]:
    """The description splits into one trailer per personality, its size
    and its rows the header's, and the window serves it: its trailers,
    None once the description failed."""
    from nxs.records.fields import PARAMS
    from nxs.records.parameters import ROW

    door.verify()
    description = door.description()
    pages = max(1, -(-len(description) // NxsMap.DESC_PAGE_SIZE))
    try:
        trailers = split_trailers(description, head["personality_count"])
    except (ValueError, RecordError) as exc:
        report.add("description", False, f"DESC_SIZE {head['desc_size']} in {pages} pages: {exc}")
        return None
    ROW_SIZE = ROW.size
    # The rows each trailer's PARAMS record holds, counted by their size:
    # whether each decodes is the rows check's.
    counts = [sum(len(p) for t, p in records if int(t) == PARAMS) // ROW_SIZE for records in trailers]
    if not report.add("description", len(description) == head["desc_size"] and sum(counts) == head["param_count"],
                      f"DESC_SIZE {head['desc_size']} in {pages} pages, {len(trailers)} trailers, "
                      f"{sum(counts)} rows against PARAM_COUNT {head['param_count']}"):
        return None
    _check_window(report, door, description)

    return trailers


def _check_owners(report: CheckReport, door: Door,
                  trailers: Sequence[Sequence[Tuple[int, bytes]]]) -> Optional[Tuple[List[Parameter], List[int]]]:
    """Each trailer's rows decode and each row's owner bits name its
    trailer: the rows and their owners, None once the rows failed."""
    from nxs.personality.records import param_rows

    try:
        decoded = [param_rows(records) for records in trailers]
    except RecordError as exc:
        report.add("rows", False, str(exc))
        return None
    rows = [row for trailer_rows in decoded for row in trailer_rows]
    owners = door.owners()
    named = [k for k, trailer_rows in enumerate(decoded) for _ in trailer_rows]
    stray = next((i for i, (owner, k) in enumerate(zip(owners, named)) if owner != k), None)
    if not report.add("rows", stray is None,
                      f"{len(rows)} rows, their owner bits their trailers'" if stray is None
                      else f"row {stray} carries owner {owners[stray]} in trailer {named[stray]}"):
        return None

    return rows, owners


def _check_window(report: CheckReport, door: Door, description: bytes) -> None:
    """The window serves the description's pages at `DESC_PAGE`: page 0 its
    first bytes, each later page its own, a page past the description 0,
    and `DESC_PAGE` reads 0 again after the check moves it back."""
    window = door.region(RegionType.DESCRIPTION)["base"]
    page = NxsMap.DESC_PAGE_SIZE
    pages = max(1, -(-len(description) // page))
    found = []
    for p in range(pages + 1):
        door.write(MapReg.DESC_PAGE, p.to_bytes(2, "little"))
        want = description[p * page:p * page + _READ].ljust(_READ, b"\0")
        if door.read(window, _READ) != want:
            found.append(p)
    door.write(MapReg.DESC_PAGE, (0).to_bytes(2, "little"))
    at_zero = door.u16(MapReg.DESC_PAGE)
    report.add("window", not found and at_zero == 0,
               f"{pages} pages served at DESC_PAGE, page {pages} reads 0" if not found and at_zero == 0
               else (f"page {found[0]} serves other bytes than the description's" if found
                     else f"DESC_PAGE reads {at_zero} after a write of 0"))


def _check_mode_table(report: CheckReport, learned: _Door, table: Sequence[Dict[str, Any]]) -> bool:
    """The camera personality's `CAMERA_MAP` record counts its modes, one
    row is the default, the record carries a law row for each, and the
    mode row offers each mode's value."""
    defaults = sum(1 for r in table if r["flags"] & NxsMap.MODE_FLAG_DEFAULT)
    i = _index(learned.rows, ParamId.MODE, learned.owners, learned.camera)
    offered = sorted(learned.rows[i].values) if i is not None else sorted(r["value"] for r in table)
    held = len(table) == learned.info["mode_count"] and defaults == 1 \
        and len(learned.info["law_modes"]) >= len(table) > 0 and offered == sorted(r["value"] for r in table)
    return report.add("mode_table", held, f"the record's {len(table)} modes, {defaults} default, "
                                          f"the mode row's {len(offered)} values")


def _run_default(report: CheckReport, door: Door, rows: Sequence[Parameter], owners: Sequence[int],
                 camera: int, default_row: Dict[str, Any]) -> bool:
    """The run a driver's probe starts: the camera personality's stream
    parked, then its default row committed. Whether the run ended READY."""
    stream = _index(rows, ParamId.STREAM, owners, camera)
    mode = _index(rows, ParamId.MODE, owners, camera)
    if stream is not None:
        door.commit({stream: 0}, ParamKind.GATE)
    if mode is None:
        return report.add("run", False, "the camera personality serves no mode row to run")
    state, error = door.commit({mode: default_row["value"]}, ParamKind.RUN)
    return report.add("run", state == MapState.READY,
                      f"row {default_row['value']} ended {_named(state)} error {error}")


def _check_rows(report: CheckReport, door: Door, rows: Sequence[Parameter],
                line_us: int) -> List[Tuple[int, int, int, bool]]:
    """Every row the door applies takes a value in range and reads it back
    within its tolerance, and every unsigned range but the rate clamps a
    value past its maximum. Each row is then committed back at the value
    it read before, so the check leaves the device's own rows, a node id or
    a decimation, as it found them. Returns each apply's `(state, held_ms,
    run_ms, written)`."""
    timings: List[Tuple[int, int, int, bool]] = []

    def apply(i: int, value: int) -> Tuple[int, int]:
        state, error = door.commit({i: value}, ParamKind.APPLY)
        timings.append((state, door.last_commit_ms, door.last_run_ms, door.last_commit_written))
        return state, error

    for i, row in enumerate(rows):
        if row.kind != ParamKind.APPLY or row.is_read_only:
            continue
        cell = door.cells(rows)[i]
        if cell["step"] == 0:
            continue
        found = cell["live"]
        judged = _judged_apply(door, rows, i, cell, apply, line_us)
        for name, held, detail, word in _judged_back(door, rows, i, found, apply, judged):
            report.add(name, held, detail, word)
    return timings


#: One row's judged commit: its check name, whether it held, the fact and the word.
_Judged = Tuple[str, bool, str, str]


def _judged_apply(door: Door, rows: Sequence[Parameter], i: int, cell: Dict[str, int],
                  apply: Callable[[int, int], Tuple[int, int]], line_us: int) -> List[_Judged]:
    """Row `i` takes a value in range and reads it back within its
    tolerance, and an unsigned range but the rate clamps a value past its
    maximum: the judged lines, the apply's first."""
    row = rows[i]
    value = _in_range(row, cell)
    before = door.u8(MapReg.APPLY_COUNT)
    state, error = apply(i, value)
    live = door.cells(rows)[i]["live"]
    judged = [(f"apply_{row.name}", state == MapState.READY
               and door.u8(MapReg.APPLY_COUNT) == (before + 1) & 0xFF
               and _reads_back(row, cell, value, live, line_us),
               f"{_valued(value, row)} read {live}, ended {_named(state)} error {error}", REQUIRED)]
    if row.is_range and not row.is_signed and row.id != ParamId.FRAME_RATE_MFPS:
        judged.extend(_judged_clamp(door, rows, i, apply, line_us))

    return judged


def _judged_clamp(door: Door, rows: Sequence[Parameter], i: int,
                  apply: Callable[[int, int], Tuple[int, int]], line_us: int) -> List[_Judged]:
    """Row `i`, an unsigned range, reads at most its served maximum after a
    commit past it: the clamp's line, none where that value takes more
    than 32 bits."""
    row = rows[i]
    cell = door.cells(rows)[i]
    # Past the tolerance too, so an unclamped value reads as one.
    past = cell["max"] + max(cell["step"], 2 * _tolerance(row, cell, line_us))
    if past > 0xFFFFFFFF:
        return []
    state, error = apply(i, past)
    live = door.cells(rows)[i]["live"]

    return [(f"clamp_{row.name}", state == MapState.READY
             and live <= cell["max"] + _tolerance(row, cell, line_us),
             f"{_valued(past, row)} read {live}, served max {cell['max']}, ended {_named(state)}",
             REQUIRED if row.id in MOVING_RANGES else CONSTANT)]


def _judged_back(door: Door, rows: Sequence[Parameter], i: int, found: int,
                 apply: Callable[[int, int], Tuple[int, int]], judged: List[_Judged]) -> List[_Judged]:
    """Row `i` committed back at `found`, the value it read before the
    check, where it reads another: `judged` with its last line failed when
    that commit did not end READY."""
    if door.cells(rows)[i]["live"] == found:
        return judged
    state, error = apply(i, found)
    if state != MapState.READY:
        name, _held, detail, word = judged[-1]
        judged[-1] = (name, False, f"{detail}; committed back at {found}, it ended {_named(state)} "
                                   f"error {error}", word)

    return judged


def _gated(rows: Sequence[Parameter], owners: Sequence[int]) -> List[Tuple[int, int]]:
    """`(owner, row)` of each personality's `STREAM` row, in trailer order:
    the gate checks run for every personality that serves one."""
    seen: Dict[int, int] = {}
    for i, row in enumerate(rows):
        if row.id == ParamId.STREAM:
            seen.setdefault(owners[i], i)
    return sorted(seen.items())


def _check_refusals(report: CheckReport, door: Door, learned: _Door) -> None:
    """The sets the manual refuses with `EINVAL`: two kinds, two
    personalities, a read-only row, an enum value off its list, row
    `PARAM_COUNT` and a RUN of the mode row while streaming; then the
    empty set clears the FAULT. The kind and the streaming refusals run for
    every personality that serves a `STREAM` row, and a gate the streaming
    refusal opened parks again: the refusals leave each gate as they found it."""
    rows, owners = learned.rows, learned.owners
    gated = _gated(rows, owners)

    def writable(i: int, row: Parameter) -> bool:
        return row.kind in COMMIT_KINDS and not row.is_read_only

    applies = [i for i, r in enumerate(rows) if r.kind == ParamKind.APPLY and writable(i, r)]
    _refuse_mixed(report, door, rows, owners, gated, applies)
    _refuse_rows(report, door, learned, writable)
    opened = _refuse_mode_while_streaming(report, door, rows, owners, gated)
    _check_fault_cleared(report, door)
    for stream in opened:
        door.commit({stream: 0}, ParamKind.GATE)


def _where(owner: int, gated: Sequence[Tuple[int, int]]) -> str:
    """The trailer a gate check's line names, where more than one
    personality serves a `STREAM` row."""
    return f"trailer {owner}: " if len(gated) > 1 else ""


def _refused(name: str, report: CheckReport, door: Door, staged: Mapping[int, int], kind: int,
             where: str = "") -> None:
    """A set the manual refuses ends FAULT with `EINVAL`: the line `name`,
    `where` the trailer it names."""
    state, error = door.commit(staged, kind)
    report.add(name, state == MapState.FAULT and error == ERRNO_EINVAL,
               f"{where}ended {_named(state)} error {error}")


def _refuse_mixed(report: CheckReport, door: Door, rows: Sequence[Parameter], owners: Sequence[int],
                  gated: Sequence[Tuple[int, int]], applies: Sequence[int]) -> None:
    """A set of an APPLY row and a personality's `STREAM` row, for each
    personality that serves both, and a set of two personalities' APPLY
    rows."""
    for owner, stream in gated:
        mine = next((i for i in applies if owners[i] == owner), None)
        if mine is not None:
            _refused("mixed_kind", report, door, {mine: rows[mine].default, stream: 0}, ParamKind.APPLY,
                     _where(owner, gated))
    second = next((i for i in applies if owners[i] != owners[applies[0]]), None) if applies else None
    if second is not None:
        _refused("mixed_owner", report, door, {applies[0]: rows[applies[0]].default, second: rows[second].default},
                 ParamKind.APPLY)


def _refuse_rows(report: CheckReport, door: Door, learned: _Door,
                 writable: Callable[[int, Parameter], bool]) -> None:
    """A set of a read-only row, of an enum value off its list and of row
    `PARAM_COUNT`, where the door serves such a row."""
    rows = learned.rows
    read_only = next((i for i, r in enumerate(rows) if r.is_read_only), None)
    if read_only is not None:
        _refused("read_only_row", report, door, {read_only: rows[read_only].default}, rows[read_only].kind)
    enum = next((i for i, r in enumerate(rows) if not r.is_range and writable(i, r)), None)
    if enum is not None:
        _refused("enum_off_list", report, door, {enum: max(rows[enum].values) + 1}, rows[enum].kind)
    if len(rows) < learned.header["row_capacity"]:
        _refused("unserved_row", report, door, {len(rows): 0}, ParamKind.APPLY)


def _refuse_mode_while_streaming(report: CheckReport, door: Door, rows: Sequence[Parameter],
                                 owners: Sequence[int], gated: Sequence[Tuple[int, int]]) -> List[int]:
    """A RUN of each personality's mode row with its gate open: the
    `STREAM` rows of the gates this opened, which the caller parks again."""
    opened: List[int] = []
    for owner, stream in gated:
        mode = _index(rows, ParamId.MODE, owners, owner)
        if mode is None or not rows[mode].values:
            continue
        # A value off the mode row's own list: the mode in effect where it reads one.
        now = door.cells(rows[:mode + 1])[mode]["live"]
        value = now if now in rows[mode].values else rows[mode].values[0]
        if not _live_of(door, rows, owners, ParamId.STREAM, owner):
            door.commit({stream: 1}, ParamKind.GATE)
            opened.append(stream)
        _refused("mode_while_streaming", report, door, {mode: value}, ParamKind.RUN, _where(owner, gated))
    return opened


def _check_fault_cleared(report: CheckReport, door: Door) -> None:
    """Where the refusals left FAULT, the empty set clears it and applies
    nothing."""
    if door.u8(MapReg.STATE) != MapState.FAULT:
        return
    count = door.u8(MapReg.APPLY_COUNT)
    state, error = door.commit({}, ParamKind.APPLY)
    report.add("fault_cleared", state == MapState.READY and error == 0
               and door.u8(MapReg.APPLY_COUNT) == count,
               f"the empty set ended {_named(state)} error {error}")


def _check_staged_set(report: CheckReport, door: Door, rows: Sequence[Parameter],
                      owners: Sequence[int]) -> None:
    """The staged set the device keeps without a mask: a write of a
    `STAGED` cell paints `RUN_MS` above 0, `COMMIT` 2 clears the set and
    leaves the empty set's `EMPTY_RUN_MS`, and `COMMIT` 1 then applies
    nothing."""
    from nxs.personality._libnxs_map import CELL_ARRAYS, EMPTY_RUN_MS

    target = next((i for i, r in enumerate(rows) if r.kind == ParamKind.APPLY and not r.is_read_only
                   and r.is_range and door.cells(rows)[i]["step"] > 0), None)
    if target is None:
        return
    cell = door.cells(rows)[target]
    value = cell["min"] if cell["live"] != cell["min"] else cell["min"] + max(1, cell["step"])
    before = (door.u8(MapReg.APPLY_COUNT), cell["live"])
    door.write(door.cell_reg(CELL_ARRAYS[4], target), (value & 0xFFFFFFFF).to_bytes(4, "little"))
    painted = door.u16(MapReg.RUN_MS)
    report.add("run_ms_painted", painted > 0,
               f"one staged {rows[target].name} painted RUN_MS {painted} ms")
    door.discard()
    cleared = door.u16(MapReg.RUN_MS)
    state, error = door.commit({}, ParamKind.APPLY)
    after = (door.u8(MapReg.APPLY_COUNT), door.cells(rows)[target]["live"])
    report.add("discard", cleared == EMPTY_RUN_MS and state == MapState.READY and after == before,
               f"COMMIT 2 left RUN_MS {cleared}, the commit after it ended {_named(state)} with "
               f"{rows[target].name} {after[1]}, APPLY_COUNT {after[0]}")


def _check_trigger(report: CheckReport, door: Door, rows: Sequence[Parameter], owners: Sequence[int],
                   camera: int) -> None:
    """Where the camera personality serves a trigger row, a RUN commit of
    its default ends READY with `RUN_MS` above 0. Under a trigger other
    than free run the rate row reads `STEP` 0 and a commit of it ends FAULT
    with `EINVAL`, and free run gives the rate its step back. A RUN is
    refused while the gate is open, so the trigger's RUNs commit in
    standby: a gate open before them parks first and starts again after."""
    trigger = _index(rows, ParamId.TRIGGER, owners, camera)
    if trigger is None:
        return
    stream = _index(rows, ParamId.STREAM, owners, camera)
    streamed = stream is not None and bool(_live_of(door, rows, owners, ParamId.STREAM, camera))
    if streamed:
        door.commit({stream: 0}, ParamKind.GATE)
    value = rows[trigger].default
    state, error = door.commit({trigger: value}, ParamKind.RUN)
    painted = door.last_run_ms
    report.add("trigger", state == MapState.READY and painted > 0,
               f"{value} ended {_named(state)} error {error}, RUN_MS {painted} ms")
    _check_step_zero(report, door, rows, owners, camera, trigger)
    if streamed:
        door.commit({stream: 1}, ParamKind.GATE)


def _check_step_zero(report: CheckReport, door: Door, rows: Sequence[Parameter], owners: Sequence[int],
                     camera: int, trigger: int) -> None:
    """Where the trigger row defaults to free run and offers another
    trigger and the camera personality serves a rate row: under the other
    trigger the rate reads `STEP` 0 and its commit ends FAULT with
    `EINVAL`, and free run gives the rate its step back."""
    value = rows[trigger].default
    rate = _index(rows, ParamId.FRAME_RATE_MFPS, owners, camera)
    other = next((v for v in rows[trigger].values if v != Personality.TriggerCode.FREERUN), None)
    if rate is None or other is None or value != Personality.TriggerCode.FREERUN:
        return
    door.commit({trigger: other}, ParamKind.RUN)
    step = door.cells(rows)[rate]["step"]
    state, error = door.commit({rate: door.cells(rows)[rate]["live"]}, ParamKind.APPLY)
    door.commit({trigger: value}, ParamKind.RUN)
    back = door.cells(rows)[rate]["step"]
    report.add("step_zero", step == 0 and state == MapState.FAULT and error == ERRNO_EINVAL and back > 0,
               f"under trigger {other} the rate's STEP read {step} and its commit ended {_named(state)} "
               f"error {error}; free run gave it STEP {back}")


def _check_run_times(report: CheckReport, door: Door) -> None:
    """`RUN_MS` as the door painted it for the check's commits: every run
    and gate commit the check ran read a bound above 0 ms. The line names
    each kind's shortest, longest and last."""
    painted = door.run_ms_applied
    names = {ParamKind.RUN: "run", ParamKind.GATE: "gate"}
    ran = [kind for kind in names if kind in painted]
    if not ran:
        return
    report.add("run_times", all(painted[kind].least > 0 for kind in ran),
               ", ".join(f"{names[kind]} {painted[kind].least} to {painted[kind].most} ms, last "
                         f"{painted[kind].last} ms" for kind in ran) + " painted")


def _check_apply_time(report: CheckReport, door: Door, timings: Sequence[Tuple[int, int, int, bool]]) -> None:
    """Every APPLY of the check found the commit engine out of BUSY once the
    bound left that `RUN_MS` serves while BUSY had passed, before staging,
    and every APPLY that wrote its `COMMIT` left BUSY within the `RUN_MS`
    the door painted for it, where the host reads `STATE` once, and that
    bound is above 0."""
    if not timings:
        return
    written = [t for t in timings if t[3]]
    unstaged = len(timings) - len(written)
    report.add("apply_staged", unstaged == 0,
               f"{len(timings)} applies, {unstaged} met the commit engine busy before staging")
    if not written:
        report.skip("apply_time", "no APPLY of the check wrote its COMMIT")
        return
    late = [t for t in written if t[0] == MapState.BUSY]
    _state, held, painted, _written = max(written, key=lambda t: t[1])
    report.add("apply_time", not late and all(t[2] > 0 for t in written),
               f"{len(written)} applies, the longest held the bus {held} ms against RUN_MS "
               f"{painted} ms, {len(late)} past it")


def _check_read_latch(report: CheckReport, door: Door) -> None:
    """A read that starts below `MAP_LATCH_SIZE` serves every header byte
    from one snapshot: one read of the header and one across its end serve
    the bytes their cells read one at a time."""
    size = NxsMap.MAP_LATCH_SIZE
    whole = door.read(MapReg.MAP_ID, size)
    parts = b"".join(door.read(at, _READ) for at in range(0, size, _READ))
    across = door.read(size - _READ // 2, _READ)
    pieces = door.read(size - _READ // 2, _READ // 2) + door.read(size, _READ // 2)
    moved = next((at for at, (a, b) in enumerate(zip(whole, parts)) if a != b), None)
    report.add("read_latch", moved is None and across == pieces,
               f"one read of {MapReg.MAP_ID:#06x} to {size - 1:#06x} serves its cells' bytes, and one "
               f"across {size:#06x}" if moved is None and across == pieces
               else (f"one read of the header serves {whole[moved]:#04x} at {moved:#06x}, its cell "
                     f"{parts[moved]:#04x}" if moved is not None
                     else f"one read across {size:#06x} serves other bytes than its cells"))


def _check_gate(report: CheckReport, door: Door, learned: _Door, table: Sequence[Dict[str, Any]],
                found_row: Optional[Dict[str, Any]]) -> None:
    """Each personality's stream gate parks and starts, where it serves a
    `STREAM` row. The camera personality's mode switch takes another row in
    standby and comes back to `found_row`, the row the camera ran before
    the check, where the rows offer them."""
    rows, owners = learned.rows, learned.owners
    gated = _gated(rows, owners)
    for owner, stream in gated:
        where = _where(owner, gated)

        def live(pid: int) -> Optional[int]:
            return _live_of(door, rows, owners, pid, owner)

        state, _error = door.commit({stream: 0}, ParamKind.GATE)
        off = live(ParamId.STREAM)
        report.add("stream_off", state == MapState.READY and off == 0,
                   f"{where}ended {_named(state)} in {door.last_commit_ms} ms, the stream row's LIVE {off}")
        mode = _index(rows, ParamId.MODE, owners, owner)
        if owner == learned.camera and mode is not None and found_row is not None and len(table) > 1:
            _check_mode_switch(report, door, stream, mode, table, found_row, live)
        state, _error = door.commit({stream: 1}, ParamKind.GATE)
        on = live(ParamId.STREAM)
        state, _error = door.commit({stream: 0}, ParamKind.GATE)
        off = live(ParamId.STREAM)
        report.add("stream_on_off", on == 1 and state == MapState.READY and off == 0,
                   f"{where}the stream row's LIVE {on} then {off}")


def _check_mode_switch(report: CheckReport, door: Door, stream: int, mode: int, table: Sequence[Dict[str, Any]],
                       found_row: Dict[str, Any], live) -> None:
    """A RUN of another mode-table row in standby, then of `found_row`,
    each ending READY with the mode row's `LIVE` its value."""
    other = next(r for r in table if r is not found_row)
    state, error = door.commit({mode: other["value"]}, ParamKind.RUN)
    now = live(ParamId.MODE)
    report.add("mode_switch", state == MapState.READY and now == other["value"],
               f"row {other['value']}: ended {_named(state)} error {error} in {door.last_commit_ms} ms, "
               f"the mode row's LIVE {now}")
    # A RUN leaves the gate as it found it: the switch back starts from standby all the same.
    if live(ParamId.STREAM):
        door.commit({stream: 0}, ParamKind.GATE)
    state, error = door.commit({mode: found_row["value"]}, ParamKind.RUN)
    report.add("mode_back", state == MapState.READY and live(ParamId.MODE) == found_row["value"],
               f"row {found_row['value']}: ended {_named(state)} error {error} in {door.last_commit_ms} ms")


def _check_epoch(report: CheckReport, door: Door, learned: _Door) -> None:
    """`DESCRIPTOR_EPOCH` stood through the check, and the description the
    window serves at its end is the one it served at its start."""
    from nxs.image import trailer_bytes

    # The window reads again past the client's cache: a device that changes
    # its description without moving the epoch serves other bytes here.
    head, again = door.read_description()
    epoch = head["epoch"]
    held = epoch == learned.header["epoch"] and again == b"".join(trailer_bytes(t) for t in learned.trailers)
    report.add("epoch", held, f"DESCRIPTOR_EPOCH {learned.header['epoch']} then {epoch}, the description "
                              f"{'the same' if held else 'moved'}")


def _check_beside(report: CheckReport, door: Door, other: Door, learned: _Door) -> None:
    """A door found beside the checked one: one commit engine and one set
    of camera rows. The other door serves the camera personality's rows at
    the same indices with the same `LIVE` cells, and a camera door reads 0
    in the header cells the contract does not flag for it."""
    theirs = other.rows()
    camera = [i for i, owner in enumerate(learned.owners) if owner == learned.camera]
    mine = [learned.rows[i] for i in camera]
    if not mine or not theirs:
        report.skip("both_doors", f"{'this door' if not mine else f'@{other.address:#04x}'} serves no camera "
                                  f"personality's rows to compare")
    else:
        shared = min(len(mine), len(theirs))
        at_door = [cell["live"] for cell in door.cells(learned.rows)]
        at_door = [at_door[i] for i in camera][:shared]
        at_other = [cell["live"] for cell in other.cells(theirs)][:shared]
        report.add("both_doors", mine[:shared] == theirs[:shared] and at_door == at_other,
                   f"@{other.address:#04x} serves {len(theirs)} rows, LIVE {at_other} against {at_door}")
    head = other.header()
    if head["door"] != NxsMap.Door.DRIVER:
        return
    raw = other.read(MapReg.MAP_ID, MapReg.REGION_TABLE)
    served = [(at, byte) for at, byte in enumerate(raw) if byte and not driver_door_serves(at)]
    report.add("camera_door_filter", not served,
               f"the camera door @{other.address:#04x} reads 0 in the NXS Pod's header cells" if not served
               else f"the camera door @{other.address:#04x} serves {len(served)} bytes of the NXS Pod's cells, "
                    f"{served[0][1]:#04x} at {served[0][0]:#06x}", ABSENT)

