# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The checks `nxs run check` makes of the cells a door paints before its
first commit: the power-up state, and the cells the door serves no value
in, which read 0."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.personality._libnxs_map import EMPTY_RUN_MS, Door, MapReg, MapState, ParamId, RegionType, driver_door_serves
from nxs.personality.map_check import _READ, ABSENT, CheckReport, _Door, _named, _reads_back
from nxs.records.parameters import Parameter

#: The byte the zero check writes into a reserved header cell.
_ZERO_PROBE = 0xA5
#: The header bytes a door serves no value in: the reserved spans of `MapReg` below the
#: region table in constants/nxs_map.yaml, the retired cells among them.
_RESERVED = tuple((start, end + 1) for start, end in (
    (0x0006, 0x0006), (0x0007, 0x0009), (0x0019, 0x0019), (0x001C, 0x001D), (0x0025, 0x0025), (0x0031, 0x003F),
    (0x004B, 0x007F)))
#: The header cells a host writes and every door reads 0 in: `COMMIT`, which a write probe would take.
_WRITE_ONLY = ((MapReg.COMMIT, MapReg.COMMIT + 1),)
#: The header cells a pod serves and every other device reads 0 in.
_POD_CELLS = (MapReg.VM_STATE, MapReg.RUNNER_STATE, MapReg.CLICK_ADDR, MapReg.VM_ERROR, MapReg.PROBE_RETRIES,
              MapReg.CALIBRATION_EPOCH)
#: The offset of a region-table entry's reserved bytes, which read 0: past its `SIZE`.
_ENTRY_RESERVED = NxsMap.RegionField.SIZE + 2


def _fresh(door: Door, boot: Mapping[str, Any]) -> bool:
    """Whether a pod's main door shows a fresh power-up: `APPLY_COUNT`,
    `FAULT_COUNT` and the `RUNS` counter of `DIAG` at 0, where the door
    lists `DIAG`. A port's `up` or an earlier check moved them."""
    if boot["apply_count"] or boot["fault_count"]:
        return False
    device = door.region(RegionType.DEVICE)
    if device is None or not device["flags"] & NxsMap.REGION_FLAG_DIAG:
        return True
    at = device["base"] + (MapReg.DIAG - NxsMap.REGION_DEVICE) + 2 * NxsMap.DiagCounter.RUNS
    return door.u16(at) == 0


def check_power_up(report: CheckReport, door: Door, learned: _Door, default_row: Optional[Dict[str, Any]],
                    law: Optional[Mapping[str, int]], line_us: int) -> None:
    """The state a device powers up in, read before the check's first
    commit: READY, standby, its counts 0, `RUN_MS` the empty set's, nothing staged,
    `DESC_PAGE` 0, an enum row's range 0 to its count less one by 1, and
    each row's value its default as the hardware applies it inside its
    range; a camera's rate at the default row's shortest frame, its line
    at the mode's, a read-only row unread or inside its range. A device
    whose hardware failed at power-up reads FAULT with its errno instead.
    A driver door that reads INERT is held to the cells every power-up
    paints there: the counts, `RUN_MS`, `DESC_PAGE`, nothing staged and
    every row's `STEP` 0. A pod's driver door that reads other than INERT
    was configured before the check, a port's `up` or an earlier check,
    and the check skips it with that reason. A pod's main door is judged
    at a fresh power-up whatever its state (`_fresh`), held to the counts,
    `RUN_MS`, `DESC_PAGE`, nothing staged and the enum ranges, since its
    own rows keep what the device stored; else it is skipped the same."""
    boot = learned.header
    pod = boot["module_kind"] in (NxsMap.ModuleKind.POD, NxsMap.ModuleKind.MODULE)
    inert = boot["door"] == NxsMap.Door.DRIVER and boot["state"] == MapState.INERT
    if _configured(door, boot, pod, inert):
        report.skip("power_up", "configured before the check; read the power-up state first after a power cycle")
        return
    if not inert and boot["state"] == MapState.FAULT and boot["error"]:
        report.add("power_up", True, f"FAULT error {boot['error']}: the hardware failed at power-up")
        return
    found = _header_found(door, boot, learned.rows, inert)
    mode = default_row["value"] if default_row is not None else 0xFF
    _rows_found(found, door, learned, (pod, inert), (mode, _fastest(learned, default_row), law, line_us))
    report.add("power_up", not found, _power_up_line(found, pod, inert))


def _want(found: List[str], what: str, read: Any, expected: Any) -> None:
    """`check_power_up`'s line for a cell that reads other than its power-on value."""
    if read != expected:
        found.append(f"{what} reads {read}, power-on reads {expected}")


def _configured(door: Door, boot: Mapping[str, Any], pod: bool, inert: bool) -> bool:
    """Whether a pod's door was configured before the check: a main door
    not at a fresh power-up, a driver door that reads other than INERT."""
    if pod and boot["door"] == NxsMap.Door.MAIN:
        return not _fresh(door, boot)
    return pod and not inert


def _header_found(door: Door, boot: Mapping[str, Any], rows: list, inert: bool) -> List[str]:
    """`check_power_up`'s lines for the header cells and the staged cells."""
    from nxs.personality._libnxs_map import CELL_ARRAYS

    found: List[str] = []
    if not inert:
        _want(found, "STATE", _named(boot["state"]), _named(MapState.READY))
    for cell, expected in (("error", 0), ("apply_count", 0), ("fault_count", 0), ("run_ms", EMPTY_RUN_MS),
                           ("desc_page", 0)):
        if not inert or cell != "error":
            _want(found, cell.upper(), boot[cell], expected)
    staged = door.read(door.cell_reg(CELL_ARRAYS[4], 0), 4 * len(rows)) if rows else b""
    _want(found, "STAGED", sum(1 for byte in staged if byte), 0)
    return found


def _fastest(learned: _Door, default_row: Optional[Dict[str, Any]]) -> Optional[float]:
    """The default mode's highest frame rate the camera info names, None without one."""
    if learned.info is None or default_row is None:
        return None
    return next((m["max_fps"] for m in learned.info["modes"] if m["value"] == default_row["value"]), None)


def _rows_found(found: List[str], door: Door, learned: _Door, kind: Tuple[bool, bool],
                held: Tuple[int, Any, Any, int]) -> None:
    """`check_power_up`'s lines for the rows: an INERT door's every `STEP`,
    an enum row's range, and a device's row values (`_judge_row`); `kind`
    is whether the door is a pod's and whether it reads INERT."""
    pod, inert = kind
    for row, cell in zip(learned.rows, door.cells(learned.rows)):
        if inert:
            _want(found, f"{row.name}'s STEP", cell["step"], 0)
            continue
        if not row.is_range:
            _want(found, f"{row.name}'s range", (cell["min"], cell["max"], cell["step"]), (0, len(row.values) - 1, 1))
        if not pod:
            _judge_row(found, row, cell, held)


def _judge_row(found: List[str], row: Parameter, cell: Mapping[str, int], held: Tuple[int, Any, Any, int]) -> None:
    """`check_power_up`'s line for a device's row whose value is not its
    power-up value; `held` is the default mode, its fastest rate, the law and the line time."""
    mode, fastest, law, line_us = held
    if row.id == ParamId.FRAME_RATE_MFPS:
        _judge_rate(found, row, cell, fastest, line_us)
    elif row.is_read_only:
        _judge_unread(found, row, cell)
    elif row.id == ParamId.LINE_TIME_NS and law is not None:
        _want(found, row.name, cell["live"], law["line_time_ns"])
    elif row.id == ParamId.MODE:
        _want(found, row.name, cell["live"], mode)
    elif not row.is_range:
        _want(found, row.name, cell["live"], row.default)
    elif row.id == ParamId.EXPOSURE_US:
        _judge_exposure(found, row, cell, line_us)
    elif not cell["min"] <= cell["live"] <= cell["max"]:
        found.append(f"{row.name} reads {cell['live']}, outside its painted {cell['min']}..{cell['max']}")


def _judge_rate(found: List[str], row: Parameter, cell: Mapping[str, int], fastest: Optional[float],
                line_us: int) -> None:
    """The frame rate row's `MAX` at the default mode's fastest and its value at the shortest frame."""
    if fastest is not None:
        _want(found, f"{row.name}'s MAX", cell["max"], round(fastest * 1000))
    if not _reads_back(row, cell, cell["max"], cell["live"], line_us):
        found.append(f"{row.name} reads {cell['live']}, power-on reads the shortest frame's {cell['max']}")


def _judge_unread(found: List[str], row: Parameter, cell: Mapping[str, int]) -> None:
    """A read-only row's value unread or inside its painted range."""
    if cell["live"] != _signed_cell(row, NxsMap.ROW_UNREAD) and not cell["min"] <= cell["live"] <= cell["max"]:
        found.append(f"{row.name} reads {cell['live']}, neither unread nor inside its painted "
                     f"{cell['min']}..{cell['max']}")


def _judge_exposure(found: List[str], row: Parameter, cell: Mapping[str, int], line_us: int) -> None:
    """The exposure row's value at its default held inside its range, within one line."""
    held = min(max(row.default, cell["min"]), cell["max"])
    if abs(cell["live"] - held) > line_us:
        found.append(f"{row.name} reads {cell['live']}, power-on reads its default held at {held}")


def _power_up_line(found: List[str], pod: bool, inert: bool) -> str:
    """The power-up check's line: the first cell found and the count of the rest, else what held."""
    if found:
        more = f", and {len(found) - 1} more" if len(found) > 1 else ""
        return f"{found[0]}{more}; read the power-up state first after a power cycle"
    if inert:
        return f"INERT, the counts and DESC_PAGE at 0, RUN_MS {EMPTY_RUN_MS}, nothing staged, every STEP 0"
    if pod:
        return f"READY, the counts and DESC_PAGE at 0, RUN_MS {EMPTY_RUN_MS}, nothing staged, the enum ranges painted"
    return "READY, standby, the cells as power-on paints them"


def _signed_cell(row: Parameter, cell: int) -> int:
    """A u32 value as a row of the row's sign reads it."""
    return cell - (1 << 32) if row.is_signed and cell & 0x80000000 else cell


def _zero_spans(door: Door, learned: _Door) -> List[Tuple[int, int]]:
    """`(start, end)` spans the door serves no value in: the header's
    reserved spans and `COMMIT`, at a camera door every header byte the contract does
    not flag for it, the region table past `REGION_COUNT` entries and each
    entry's reserved bytes, the command block on a door without a `STORE`
    region, a pod's own cells on a door of a device that
    is no pod, every address outside the header and the listed regions,
    each of the four cell arrays past `PARAM_COUNT` and the window past
    `DESC_SIZE` at page 0. `STAGED`, which the host writes, is no zero
    cell."""
    head = learned.header
    spans = _header_spans(door, head) + _unlisted_spans(head)
    count, capacity = len(learned.rows), head["row_capacity"]
    for array in ("live", "min", "max", "step"):
        spans.append((door.cell_reg(array, count), door.cell_reg(array, capacity)))
    window = door.region(RegionType.DESCRIPTION)
    if head["desc_size"] < NxsMap.DESC_PAGE_SIZE:
        spans.append((window["base"] + head["desc_size"], window["base"] + window["size"]))
    return [(start, end) for start, end in spans if end > start]


def _header_spans(door: Door, head: dict) -> List[Tuple[int, int]]:
    """`_zero_spans`'s spans of the header and the region table."""
    spans = list(_RESERVED) + list(_WRITE_ONLY)
    if head["door"] == NxsMap.Door.DRIVER:
        spans += [(at, at + 1) for at in range(MapReg.REGION_TABLE) if not driver_door_serves(at)]
    entry, table = NxsMap.REGION_ENTRY_SIZE, MapReg.REGION_TABLE
    spans += [(table + entry * i + _ENTRY_RESERVED, table + entry * (i + 1)) for i in range(len(head["regions"]))]
    spans.append((table + entry * len(head["regions"]), table + entry * NxsMap.REGION_TABLE_MAX))
    if head["door"] == NxsMap.Door.MAIN:
        if door.region(RegionType.STORE) is None:
            spans += [(MapReg.CMD_ARG, MapReg.SESSION + 1)]
        if head["module_kind"] not in (NxsMap.ModuleKind.POD, NxsMap.ModuleKind.MODULE):
            spans += [(cell, cell + 1) for cell in _POD_CELLS]
    return spans


def _unlisted_spans(head: dict) -> List[Tuple[int, int]]:
    """`_zero_spans`'s spans of every address past the header outside the listed regions."""
    spans = []
    listed = sorted((r["base"], r["base"] + r["size"]) for r in head["regions"] if r["type"] != RegionType.NONE)
    at = NxsMap.MAP_LATCH_SIZE
    for start, end in listed:
        if start > at:
            spans.append((at, start))
        at = max(at, end)
    if at < NxsMap.MAP_SIZE:
        spans.append((at, NxsMap.MAP_SIZE))
    return spans


def check_zero_cells(report: CheckReport, door: Door, learned: _Door) -> None:
    """Every cell the door serves no value in reads 0 (`_zero_spans`), and
    a write to a reserved header cell changes nothing."""
    found: Dict[int, int] = {}
    for start, end in _zero_spans(door, learned):
        for at in range(start, end, _READ):
            block = door.read(at, min(_READ, end - at))
            found.update((at + i, byte) for i, byte in enumerate(block) if byte)
    for start, _end in _RESERVED:
        before = door.u8(start)
        door.write(start, bytes([_ZERO_PROBE]))
        after = door.u8(start)
        if after != before:
            found[start] = after
    served = sorted(found.items())
    report.add("zero_cells", not served,
               "every cell it serves no value in reads 0, and a write there changes nothing" if not served
               else f"{len(served)} bytes read other than 0, {served[0][1]:#04x} at {served[0][0]:#06x}",
               ABSENT)
