# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The steps a head takes in each slot of `nxs.camera.slots`, its programs
and its action inputs. `runs` says who runs the head's steps: its NXS
Pod (`POD`), its camera door (`DOOR`) or the owner on a bare head
(`BARE`).

`link` is the link's settled facts at the block's port
(`nxs.camera.settled`). A head's actions run on its NXS Pod or on a bare
head's camera block, and its row commits on its camera block, a door's or a
bare head's. Each runner takes its own steps of a slot: a pod the actions,
a door the commits, a bare head both. A head whose family serves its own
door, an NXS Camera, takes every turn as a commit on that door."""

from __future__ import annotations

from typing import Any, FrozenSet, List, Mapping, Optional, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.blocks import Refused
from nxs.camera import settled
from nxs.camera.head import Head
from nxs.camera.slots import (GAIN, HEAD_CONFIGURED, HEAD_PARKED, HEAD_RETIMED, HEAD_STARTED, STREAM_OFF, STREAM_ON,
                              TRIGGER_FAST, TRIGGER_FREE, TRIGGER_PARKED, UP)
from nxs.compose import Program, Step
from nxs.records.fields import (ACTION_PARAM, ACTIONS, FRAME_PERIOD_PARAM, LINE_TIME_PARAM, MODE_PARAM,
                                TRIGGER_PARAM)

ParamId, ParamKind = NxsMap.ParamId, NxsDriverImage.ParamKind
CONFIGURE, PARK, START = ACTIONS["configure"], ACTIONS["park"], ACTIONS["start"]
TIMING, TRIGGER = ACTIONS["timing"], ACTIONS["trigger"]
#: Who runs a head's steps.
POD, DOOR, BARE = "pod", "door", "bare"
#: The inputs a head's actions take, each at its staging index.
INPUTS = (MODE_PARAM, TRIGGER_PARAM, LINE_TIME_PARAM, FRAME_PERIOD_PARAM)
#: The programs of a camera block: the conversion of its trigger, and the commits of the rows a caller stages.
TRIGGER_PROGRAM, SET_PROGRAM = "trigger", "set"

Link = Mapping[str, int]


class _Steps:
    """The steps of one head on one link for one runner: a step another runner takes is None."""

    def __init__(self, head: Head, link: Link, runs: str):
        self._head = head
        self._link = link
        self._runs = runs
        self.native = head.native and runs == DOOR

    def action(self, action: int, fast: Optional[int] = None) -> Optional[Step]:
        """The head's camera action, on its pod or its bare head. Every action past the configure
        stages the `action` parameter, so a personality without it takes none."""
        if self._runs == DOOR:
            return None
        if action != CONFIGURE and self._head.index(ACTION_PARAM) is None:
            raise Refused(f"{self._head.name} declares no action parameter, so no step starts or parks its head",
                          ["the action parameter, its start and park arms writing the stream gate"])
        if fast is None:
            return Step(int(action))
        return Step(int(action), value=int(fast), stage=INPUTS.index(TRIGGER_PARAM))

    def commit(self, pid: int, value: int) -> Optional[Step]:
        """Row `pid` committed at `value` on the head's camera block."""
        if self._runs == POD:
            return None
        if int(pid) not in self._head.rows:
            name = ParamId._NAMES.get(int(pid), str(pid)).lower()
            raise Refused(f"{self._head.name} serves no {name} row on its camera door")
        row, kind = self._head.rows[int(pid)]
        return Step(NxsMap.FIRST_ROW_ENTRY + int(row), value=int(value), kind=int(kind))

    def timed(self) -> bool:
        """Whether a rate law fixes the link's frame, which the timing action stages."""
        return int(self._link.get(settled.FRAME_LENGTH, 0)) != 0

    def timing(self) -> Optional[Step]:
        """The head's timing at the frame a rate law fixed, else its start."""
        return self.action(TIMING if self.timed() else START)

    def rate(self) -> List[Optional[Step]]:
        """An NXS Camera's rate on its rate row, none where its mode keeps its own."""
        rate = int(self._link.get(settled.RATE_MFPS, 0))
        return [self.commit(ParamId.FRAME_RATE_MFPS, rate)] if rate else []

    def stream(self, on: bool) -> Optional[Step]:
        """The head's stream row at `on`."""
        return self.commit(ParamId.STREAM, int(on))

    def configured(self) -> List[Optional[Step]]:
        """A head's first turn: its configure, or an NXS Camera's stream off, its mode and its rate."""
        if self.native:
            return [self.stream(False), self.commit(ParamId.MODE, self._head.mode), *self.rate()]
        return [self.action(CONFIGURE)]

    def started(self) -> List[Optional[Step]]:
        """A head started at the frame its port fixed."""
        return [self.stream(True) if self.native else self.timing()]

    def brought_up(self) -> List[Optional[Step]]:
        """A head's first turn and its start. A configure opens the gate, so an untimed head takes no start."""
        return self.configured() + (self.started() if self.native or self.timed() else [])

    def retimed(self) -> List[Optional[Step]]:
        """A head at the frame its port runs."""
        return self.rate() if self.native else [self.timing()]

    def parked(self) -> List[Optional[Step]]:
        """A head in standby."""
        return [self.stream(False) if self.native else self.action(PARK)]

    def trigger(self, fast: bool, streams: bool = True) -> List[Optional[Step]]:
        """A head's trigger conversion: a commit of its trigger row, else its trigger action. A RUN trigger
        row commits between the stream row off and, where the order streams after it, on again."""
        rows = self._head.rows
        if int(ParamId.TRIGGER) not in rows:
            return [self.action(TRIGGER, self._fast() if fast else None)]
        steps = [self.commit(ParamId.TRIGGER, self._fast() if fast else self._head.trigger_free)]
        if rows[int(ParamId.TRIGGER)][1] == ParamKind.RUN and int(ParamId.STREAM) in rows:
            steps = [self.stream(False)] + steps + ([self.stream(True)] if streams else [])
        return steps

    def _fast(self) -> int:
        """The head's fast trigger value. Refused for a head that offers none."""
        if self._head.trigger_fast is None or self._head.index(TRIGGER_PARAM) is None:
            raise Refused(f"{self._head.name} offers no fast trigger")
        return int(self._head.trigger_fast)

    def gained(self) -> List[Optional[Step]]:
        """The head's declared live values: the declared gain on its gain row, then the declared
        exposure on its exposure row where one is declared and no pulse paces the link, none where
        no gain is declared. The exposure goes last, since the head holds it to the frame in effect."""
        if settled.GAIN_MDB not in self._link:
            return []
        steps = [self.commit(ParamId.GAIN_MDB, int(self._link[settled.GAIN_MDB]))]
        exposure = int(self._link.get(settled.EXPOSURE_US, 0))
        if exposure and not int(self._link.get(settled.PULSED, 0)):
            steps.append(self.commit(ParamId.EXPOSURE_US, exposure))
        return steps

    def lone(self, on: bool) -> List[Optional[Step]]:
        """A lone head's stream opened or closed: its stream row where it serves one, else its start and park."""
        if self.native or int(ParamId.STREAM) in self._head.rows:
            return [self.stream(on)]
        return [self.action(START if on else PARK)]


#: Each slot's steps, by the slot's name.
_FILLS = {
    HEAD_CONFIGURED: _Steps.configured, HEAD_STARTED: _Steps.started, HEAD_RETIMED: _Steps.retimed,
    TRIGGER_FAST: lambda s: s.trigger(True), TRIGGER_FREE: lambda s: s.trigger(False),
    TRIGGER_PARKED: lambda s: s.trigger(False, streams=False), GAIN: _Steps.gained, HEAD_PARKED: _Steps.parked,
    STREAM_ON: lambda s: s.lone(True), STREAM_OFF: lambda s: s.lone(False), UP: _Steps.brought_up,
}


def fills(head: Head, link: Mapping[str, int], asked: FrozenSet[str], runs: str) -> Mapping[str, Tuple[Step, ...]]:
    """The steps `head` takes on the link whose settled facts are `link` in each slot of `asked` it fills,
    by slot; a slot it takes no step of `runs`'s in is left out."""
    steps = _Steps(head, link, runs)
    out = {slot: tuple(step for step in _FILLS[slot](steps) if step is not None)
           for slot in sorted(asked) if slot in _FILLS}
    return {slot: taken for slot, taken in out.items() if taken}


def programs(head: Head, link: Mapping[str, int], runs: str) -> Tuple[Program, ...]:
    """The programs `head` states on the link whose settled facts are `link`: its `trigger` where `runs`
    runs it, and on a camera block its `set` and a bare head's camera actions."""
    del link
    entry = _trigger_entry(head, runs)
    out = [_program(TRIGGER_PROGRAM, entry)] if entry is not None else []
    if runs == POD:
        return tuple(out)
    out.append(Program(SET_PROGRAM, NxsMap.Event.FORCED, touches=NxsMap.PROGRAM_TOUCH_RESOURCE))
    if runs == BARE:
        out += [_program(name, code) for name, code in sorted(ACTIONS.items(), key=lambda item: item[1])
                if not (name == TRIGGER_PROGRAM and entry is not None)]
    return tuple(out)


def _program(name: str, entry: int) -> Program:
    return Program(name, NxsMap.Event.FORCED, entry=int(entry), touches=NxsMap.PROGRAM_TOUCH_RESOURCE)


def _trigger_entry(head: Head, runs: str) -> Optional[int]:
    """The entry that converts `head`'s trigger where `runs` runs it: its trigger row's commit on a camera
    block, else its trigger action on its pod or bare head; None for a head that takes no trigger."""
    if int(ParamId.TRIGGER) in head.rows:
        return NxsMap.FIRST_ROW_ENTRY + int(head.rows[int(ParamId.TRIGGER)][0]) if runs != POD else None
    if runs == DOOR or head.index(ACTION_PARAM) is None or head.index(TRIGGER_PARAM) is None:
        return None
    return TRIGGER


def action_inputs(head: Head, link: Mapping[str, int]) -> Any:
    """The action inputs `head` stages on the link whose settled facts are `link`, in their staging order
    (`INPUTS`): the mode, the free-run trigger, and the line and frame periods where the personality takes
    both and the link settles them."""
    values = {MODE_PARAM: head.mode, TRIGGER_PARAM: head.trigger_free}
    if head.index(LINE_TIME_PARAM) is not None and head.index(FRAME_PERIOD_PARAM) is not None:
        values[LINE_TIME_PARAM] = int(link.get(settled.LINE_NS, 0)) or None
        values[FRAME_PERIOD_PARAM] = int(link.get(settled.FRAME_NS, 0)) or None
    return tuple((i, int(values[name])) for i, name in enumerate(INPUTS) if values.get(name) is not None)
