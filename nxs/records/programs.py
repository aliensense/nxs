# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The GRAPH_PROGRAMS record of a graph image: each block's programs by
name, one `PROGRAM_ROW_SIZE` row each in the `ProgramField` layout of
constants/nxs_map.yaml. A row names the block that declares the program,
the schedule that runs it, the block's one entry, or neither for a program
of a registered runner's block that commits the rows a caller stages, its event
(`Event`), what a witness watches (a watched value, the edge, a
debounce, a run limit, an escalation), the failed runs in a row that park
its resource, what it holds and the resource it acts for. A step's line
names an entry by the program that runs it."""

from __future__ import annotations

import dataclasses
import struct
from typing import List, Optional, Sequence

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError, _field_name, _row_name, _u, _u_none

GRAPH_PROGRAMS = NxsDriverImage.TrailerRecord.GRAPH_PROGRAMS
Event = NxsMap.Event
Edge = NxsMap.ProgramEdge
NONE = NxsMap.GRAPH_NONE

#: One program row: block, name, schedule, event, watched block and value, edge, debounce,
#: limit, touches, entry, resource, escalation, failed runs, tail.
_PROGRAM = struct.Struct("<B32sBBBBBHBBBBBB18x")
assert _PROGRAM.size == NxsMap.PROGRAM_ROW_SIZE
assert struct.calcsize("<B32sBBBBB") == NxsMap.ProgramField.DEBOUNCE_MS
assert struct.calcsize("<B32sBBBBBHBB") == NxsMap.ProgramField.ENTRY
assert struct.calcsize("<B32sBBBBBHBBBB") == NxsMap.ProgramField.ESCALATE
assert struct.calcsize("<B32sBBBBBHBBBBB") == NxsMap.ProgramField.FAILS
_NAME_LEN = NxsMap.BLOCK_NAME_LEN


@dataclasses.dataclass(frozen=True)
class GraphProgram:
    """One program of a block of a graph image: the block (its index), its
    name, the schedule that runs it (its index), the block's entry, or
    neither for a program that runs the arguments a caller stages alone, its
    event, and what a witness watches: the watched block and the index of
    its value in that block's slice, the edge, the debounce in
    milliseconds, the runs it allows per edge (0 for no limit), what it
    holds (`PROGRAM_TOUCH_*`), the resource it acts for, the row of the
    program a second edge inside the debounce makes due, and the failed runs
    in a row after which the executor parks that resource (0 for none)."""

    block: int
    name: str
    schedule: Optional[int] = None
    entry: Optional[int] = None
    event: int = Event.FORCED
    watch_block: Optional[int] = None
    watch_value: Optional[int] = None
    edge: int = Edge.FALL
    debounce_ms: int = 0
    limit: int = 0
    touches: int = 0
    resource: Optional[int] = None
    escalate: Optional[int] = None
    fails: int = 0


def _back(value: int) -> Optional[int]:
    return None if value == NONE else int(value)


def encode_programs(programs: Sequence[GraphProgram], what: str = "graph") -> bytes:
    """The GRAPH_PROGRAMS payload, `GRAPH_PROGRAMS_MAX` rows at most, in the
    order the policy runs each event's. The programs a port Context
    follows, each witness program that watches a value and each one an
    escalation names, fit its `CONTEXT_POLICIES_MAX` policy entries."""
    _check_fit(programs, what)
    out = bytearray()
    for index, p in enumerate(programs):
        where = f"{what} program {p.name}"
        _check_runs(p, where)
        _check_escalation(p, index, len(programs), where)
        out += _row(p, where)
    return bytes(out)


def _check_fit(programs: Sequence[GraphProgram], what: str) -> None:
    """Refuse more programs than a graph carries, or more under an event than a port Context follows, on write
    and in the graph records' reader (`nxs.records.graph`), as the kernel's parse does."""
    if len(programs) > NxsMap.GRAPH_PROGRAMS_MAX:
        raise RecordError(f"{what}: {len(programs)} programs, a graph carries "
                          f"{NxsMap.GRAPH_PROGRAMS_MAX} at most")
    followed = ({i for i, p in enumerate(programs)
                 if int(p.event) == Event.WITNESS and p.watch_block is not None}
                | {int(p.escalate) for p in programs if p.escalate is not None})
    if len(followed) > NxsMap.CONTEXT_POLICIES_MAX:
        raise RecordError(f"{what}: {len(followed)} programs under an event, a port "
                          f"Context follows {NxsMap.CONTEXT_POLICIES_MAX} at most")


def _check_runs(p: GraphProgram, where: str) -> None:
    """Refuse a row whose run, event, edge or watched value it cannot hold (`_check_row`). The writer alone
    refuses a watched value of no block and a witness of no debounce and no limit, which the kernel's parse
    takes."""
    _check_row(p, where)
    if p.watch_block is None and p.watch_value is not None:
        raise RecordError(f"{where}: a watched value names its block and its value")
    if int(p.event) == Event.WITNESS and p.debounce_ms == 0 and p.limit == 0:
        raise RecordError(f"{where}: an edge's program with no debounce and no limit runs "
                          f"on every tick")


def _check_row(p: GraphProgram, where: str) -> None:
    """Refuse a row of a schedule and an entry, an event or an edge no kind names, and a watched block of no
    value, on write and in the graph records' reader (`nxs.records.graph`), as the kernel's parse does."""
    if p.schedule is not None and p.entry is not None:
        raise RecordError(f"{where}: a program runs a schedule or one entry of its block, "
                          f"not both")
    if int(p.event) not in Event._NAMES:
        raise RecordError(f"{where}: event {p.event!r} is not an Event")
    if int(p.edge) not in Edge._NAMES:
        raise RecordError(f"{where}: edge {p.edge!r} is not a ProgramEdge")
    if p.watch_block is not None and p.watch_value is None:
        raise RecordError(f"{where}: a watched value names its block and its value")


def _check_escalation(p: GraphProgram, index: int, count: int, where: str) -> None:
    """Refuse an escalation of row `index` to a row past the `count` programs, or to its own row, on write and
    in the graph records' reader (`nxs.records.graph`), as the kernel's parse does."""
    if p.escalate is not None and not 0 <= int(p.escalate) < count:
        raise RecordError(f"{where}: escalates to row {p.escalate}, past the {count} "
                          f"programs")
    if p.escalate is not None and int(p.escalate) == index:
        raise RecordError(f"{where}: escalates to its own row {index}")


def _row(p: GraphProgram, where: str) -> bytes:
    """One checked program row's bytes."""
    return _PROGRAM.pack(_u(p.block, 8, f"{where} block"), _row_name(p.name, _NAME_LEN, where),
                         _u_none(p.schedule, 8, f"{where} schedule"), int(p.event),
                         _u_none(p.watch_block, 8, f"{where} watched block"),
                         _u_none(p.watch_value, 8, f"{where} watched value"), int(p.edge),
                         _u(p.debounce_ms, 16, f"{where} debounce"), _u(p.limit, 8, f"{where} limit"),
                         _u(p.touches, 8, f"{where} touches"), _u_none(p.entry, 8, f"{where} entry"),
                         _u_none(p.resource, 8, f"{where} resource"),
                         _u_none(p.escalate, 8, f"{where} escalation"),
                         _u(p.fails, 8, f"{where} failed runs"))


def decode_programs(payload: bytes) -> List[GraphProgram]:
    """The GRAPH_PROGRAMS payload back to its rows."""
    if len(payload) % _PROGRAM.size:
        raise RecordError(f"GRAPH_PROGRAMS record of {len(payload)} B is not whole "
                          f"{_PROGRAM.size}-byte rows")
    out = []
    for pos in range(0, len(payload), _PROGRAM.size):
        (block, name, schedule, event, watch_block, watch_value, edge, debounce, limit, touches,
         entry, resource, escalate, fails) = _PROGRAM.unpack_from(payload, pos)
        out.append(GraphProgram(block=block, name=_field_name(name, "GRAPH_PROGRAMS name"), schedule=_back(schedule), entry=_back(entry),
                                event=event, watch_block=_back(watch_block),
                                watch_value=_back(watch_value), edge=edge, debounce_ms=debounce,
                                limit=limit, touches=touches, resource=_back(resource),
                                escalate=_back(escalate), fails=fails))
    return out


def entry_name(programs: Sequence[GraphProgram], block: int, entry: int) -> Optional[str]:
    """The name of block `block`'s program that runs entry `entry`, None for none."""
    return next((p.name for p in programs if p.block == block and p.entry == entry), None)


def scheduled(programs: Sequence[GraphProgram], schedule: int) -> List[GraphProgram]:
    """The programs schedule `schedule` runs, in the table's order."""
    return [p for p in programs if p.schedule == schedule]


def program_lines(payload: bytes, blocks: Sequence[str] = (), resources: Sequence[str] = (),
                  schedules: Sequence[str] = ()) -> List[str]:
    """The lines `nxs personality records` prints under a GRAPH_PROGRAMS
    record, the blocks, the resources and the schedules by name where the
    image names them."""
    rows = decode_programs(payload)
    return [_line(p, rows, blocks, resources, schedules) for p in rows]


def _named(names: Sequence[str], index: int, what: str) -> str:
    return names[index] if 0 <= index < len(names) and names[index] else f"{what} {index}"


def _line(p: GraphProgram, rows: Sequence[GraphProgram], blocks: Sequence[str], resources: Sequence[str],
          schedules: Sequence[str]) -> str:
    """One row's line: what runs it, its event, its resource, what it watches, its limit, its
    escalation and what it holds."""
    runs = (f"schedule {_named(schedules, p.schedule, 'schedule')}" if p.schedule is not None
            else f"entry {p.entry}" if p.entry is not None else "its arguments")
    text = f"{_named(blocks, p.block, 'block')} {p.name}: {runs}, {Event._NAMES.get(p.event, p.event).lower()}"
    if p.resource is not None:
        text += f", resource {_named(resources, p.resource, 'resource')}"
    text += _watch_text(p, blocks)
    if p.limit:
        text += f", {p.limit} runs at most"
    if p.escalate is not None:
        target = rows[p.escalate].name if p.escalate < len(rows) else p.escalate
        text += f", escalates to {target}"
    return text + _touch_text(p.touches)


def _watch_text(p: GraphProgram, blocks: Sequence[str]) -> str:
    """The watched value, its edge and its debounce, empty for a row that watches none."""
    if p.watch_block is None:
        return ""
    text = (f", watches {_named(blocks, p.watch_block, 'block')} value {p.watch_value} "
            f"{Edge._NAMES.get(p.edge, p.edge).lower()}")
    if p.debounce_ms:
        text += f" past {p.debounce_ms} ms"
    return text


def _touch_text(touches: int) -> str:
    """What a row holds by its `PROGRAM_TOUCH_*` bits, empty for none."""
    words = [word for bit, word in ((NxsMap.PROGRAM_TOUCH_RESOURCE, "resource"),
                                    (NxsMap.PROGRAM_TOUCH_PORT, "port"),
                                    (NxsMap.PROGRAM_TOUCH_BUS, "bus")) if touches & bit]
    return f", touches {' '.join(words)}" if words else ""


__all__ = ["Edge", "GRAPH_PROGRAMS", "GraphProgram", "NONE", "Event", "decode_programs",
           "encode_programs", "entry_name", "program_lines", "scheduled"]
