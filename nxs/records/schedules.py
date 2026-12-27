# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The GRAPH_SCHEDULES record of a graph image: its schedules by name, each
the ordered steps of one or more of its programs. The record is a
`GraphSchedulesField` head with the count, then per schedule a
`ScheduleField` head (the name and the step count) and its steps in the
`GraphStepField` layout of constants/nxs_map.yaml. A step is one program
entry of one block, on a resource or none. The executor runs a schedule by
its index and knows no name: the names are the ones the blocks' packages
give their programs, and an owner finds a schedule by its name."""

from __future__ import annotations

import dataclasses
import struct
from typing import List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError, _field_name, _row_name, _u

GRAPH_SCHEDULES = NxsDriverImage.TrailerRecord.GRAPH_SCHEDULES
NONE = NxsMap.GRAPH_NONE

_HEAD = struct.Struct("<B3x")
_SCHEDULE = struct.Struct("<32sB31x")
_STEP = struct.Struct("<BBBBI")
assert _HEAD.size == NxsMap.GRAPH_SCHEDULES_HEAD_SIZE
assert _SCHEDULE.size == NxsMap.GRAPH_SCHEDULE_HEAD_SIZE
assert struct.calcsize("<32s") == NxsMap.ScheduleField.STEP_COUNT
assert _STEP.size == NxsMap.GRAPH_STEP_SIZE
assert struct.calcsize("<BBBB") == NxsMap.GraphStepField.VALUE
_NAME_LEN = NxsMap.BLOCK_NAME_LEN
_INDEX_SHIFT = 4


@dataclasses.dataclass(frozen=True)
class Step:
    """One step of a schedule: the block that runs it (its row of
    GRAPH_BLOCKS), the block's entry, the resource it acts for (`NONE` for
    none), the flags with an override's parameter or a commit's kind in
    their high bits, and the value."""

    block: int
    entry: int = 0
    resource: int = NONE
    flags: int = 0
    value: int = 0

    @property
    def index(self) -> int:
        """The parameter an override stages, or the kind a runner's commit runs as."""
        return (self.flags & NxsMap.GRAPH_STEP_INDEX) >> _INDEX_SHIFT

    @property
    def overrides(self) -> bool:
        return bool(self.flags & NxsMap.GRAPH_STEP_OVERRIDE)

    @property
    def soft(self) -> bool:
        return bool(self.flags & NxsMap.GRAPH_STEP_SOFT)

    @property
    def at(self) -> Optional[int]:
        """The address the step runs its block's program at, None for the block's own."""
        return int(self.value) if self.flags & NxsMap.GRAPH_STEP_AT else None


@dataclasses.dataclass(frozen=True)
class Schedule:
    """One schedule: its name and its ordered steps."""

    name: str
    steps: Tuple[Step, ...] = ()


def step_flags(override: Optional[Tuple[int, int]] = None, soft: bool = False,
               at: bool = False, kind: Optional[int] = None) -> int:
    """A step's flags: an override's parameter or a commit's kind in the
    index bits, the soft bit, the at bit."""
    flags = (NxsMap.GRAPH_STEP_SOFT if soft else 0) | (NxsMap.GRAPH_STEP_AT if at else 0)
    if override is not None:
        flags |= NxsMap.GRAPH_STEP_OVERRIDE | (int(override[0]) << _INDEX_SHIFT)
    if kind is not None:
        flags |= int(kind) << _INDEX_SHIFT
    return flags


def encode_step(step: Step, what: str = "step") -> bytes:
    """One step's bytes."""
    return _STEP.pack(_u(step.block, 8, f"{what} block"), _u(step.entry, 8, f"{what} entry"),
                      _u(step.resource, 8, f"{what} resource"), _u(step.flags, 8, f"{what} flags"),
                      _u(step.value, 32, f"{what} value"))


def decode_step(raw: bytes, pos: int = 0) -> Step:
    """One step back from its bytes at `pos`."""
    return Step(*_STEP.unpack_from(raw, pos))


def encode_schedules(schedules: Sequence[Schedule], what: str = "graph") -> bytes:
    """The GRAPH_SCHEDULES payload, `GRAPH_SCHEDULES_MAX` schedules at most,
    each name once and `GRAPH_STEPS_MAX` steps at most."""
    _check_fit(schedules, what)
    names = [str(s.name) for s in schedules]
    if len(set(names)) != len(names):
        raise RecordError(f"{what}: a schedule is named once")
    out = bytearray(_HEAD.pack(len(schedules)))
    for s in schedules:
        where = f"{what} schedule {s.name}"
        out += _SCHEDULE.pack(_row_name(s.name, _NAME_LEN, where), len(s.steps))
        for i, step in enumerate(s.steps):
            out += encode_step(step, f"{where} step {i}")
    return bytes(out)


def _check_fit(schedules: Sequence[Schedule], what: str) -> None:
    """Refuse more schedules than a graph carries and more steps than a schedule holds, on write and in the
    graph records' reader (`nxs.records.graph`), as the kernel's parse does."""
    if len(schedules) > NxsMap.GRAPH_SCHEDULES_MAX:
        raise RecordError(f"{what}: {len(schedules)} schedules, a graph carries "
                          f"{NxsMap.GRAPH_SCHEDULES_MAX} at most")
    for s in schedules:
        if len(s.steps) > NxsMap.GRAPH_STEPS_MAX:
            raise RecordError(f"{what} schedule {s.name}: {len(s.steps)} steps, a schedule holds "
                              f"{NxsMap.GRAPH_STEPS_MAX} at most")


def decode_schedules(payload: bytes) -> List[Schedule]:
    """The GRAPH_SCHEDULES payload back to its schedules, in their order."""
    if len(payload) < _HEAD.size:
        raise RecordError(f"GRAPH_SCHEDULES record of {len(payload)} B has no head")
    (count,) = _HEAD.unpack_from(payload)
    pos = _HEAD.size
    out = []
    for i in range(count):
        if pos + _SCHEDULE.size > len(payload):
            raise RecordError(f"GRAPH_SCHEDULES record truncated at schedule {i}")
        raw, steps = _SCHEDULE.unpack_from(payload, pos)
        pos += _SCHEDULE.size
        if pos + steps * _STEP.size > len(payload):
            raise RecordError(f"GRAPH_SCHEDULES record truncated inside schedule {i}")
        name = _field_name(raw, "GRAPH_SCHEDULES name")
        out.append(Schedule(name, tuple(decode_step(payload, pos + k * _STEP.size)
                                        for k in range(steps))))
        pos += steps * _STEP.size
    if pos != len(payload):
        raise RecordError(f"GRAPH_SCHEDULES record of {len(payload)} B is not its schedules")
    return out


def index_of(schedules: Sequence[Schedule], name: str) -> Optional[int]:
    """The index of the schedule named `name`, None for none."""
    return next((i for i, s in enumerate(schedules) if s.name == name), None)


__all__ = ["GRAPH_SCHEDULES", "NONE", "Schedule", "Step", "decode_schedules", "decode_step",
           "encode_schedules", "encode_step", "index_of", "step_flags"]
