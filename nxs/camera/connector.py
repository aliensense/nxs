# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""An owner's plan of one camera connector: its bring-up around the links,
the settled names staged into the connector's rows, and the connector's
description.

The connector is the root's port, the owner's `solved.through`. What the
settle law left there (`nxs.camera.settled`) shapes the plan: a link fact at
the connector says it takes a lone head, `owned` 0 that another node masters
the bus of the NXS Hub it takes, and `staged` 0 that the image touches no
head. The owner's runner reads its staged values by index, in the order
`staging` gives them."""

from __future__ import annotations

from typing import Mapping, Sequence, Tuple, Union

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.camera import settled, slots
from nxs.compose import Plan, Program, Resource, Slot, Step
from nxs.host.buses import connector_ports, stream_inputs
from nxs.host.generic import rate_row
from nxs.records.present import RowPresentation
from nxs.records.parameters import Parameter, fixed_row
from nxs.roots import Solved, planned_in

Event = NxsMap.Event
#: The virtual channel a stream place stages where no stream rides it.
NO_STREAM = 0xFF
#: The lane counts a CSI connector takes, the connector's own lanes the most.
LANE_COUNTS = (1, 2, 4)
#: The owner's schedules on a lone head beside its bring-up, each the slots its link's blocks fill:
#: the program's name, its event, the slots in order and whether a step's failure lets the order go
#: on. A retime settles the head's rows at their defaults, so the timing ends on the GAIN slot,
#: which commits the declared gain and then the declared exposure, as the bring-up's own order does
#: before the owner's steps after the links (`_ordered`). The GAIN slot, and the gain's program with
#: it, stand only where a gain is declared.
LONE_PROGRAMS = (("gain", Event.FORCED, (slots.GAIN,), False),
                 ("park", Event.PARK, (slots.HEAD_PARKED,), True),
                 ("gate-on", Event.FORCED, (slots.STREAM_ON,), False),
                 ("gate-off", Event.FORCED, (slots.STREAM_OFF,), False),
                 ("timing", Event.FORCED, (slots.HEAD_RETIMED, slots.GAIN), False))
#: What the owner stages after its stream places and its connection: the timed stream's line, frame period and
#: virtual channel.
_TAIL = (settled.TIMED_LINE_NS, settled.TIMED_FRAME_NS, settled.TIMED_VC)


def plan(solved: Solved, before, after, names, per_link=()) -> Plan:
    """The owner's plan at its connector in the root `solved` reads, with its programs `before` and
    `after` the links and its entry names `names`.

    `before` and `after` are the entries of the owner's runner that run before and after the links,
    and `names` names each entry. The plan stages the connector's stream places, its connection
    and its timed stream (`staging`). A lone head and a described port hold the connector as their
    resource, named by the root's port. The bring-up runs `before`, the slot `up` on the connector and `after`, and each
    entry a step runs is a program of its own by its name. Each entry of `per_link` also runs once for each camera
    link of a port with an NXS Hub, for that link's resource, before `after` (`_linked`): the kernel skips the
    step of a link that is down, so the owner learns which links came up."""
    connector = next(p.name for p in connector_ports(solved.through) if p.type == NxsMap.PortType.CSI)
    found = solved.attributes.get(connector, {})
    lone = any(name in found for name in settled.LINK_FACTS)
    alone = lone or int(solved.facts.get(settled.OWNED, 1)) == 0
    ordered = _ordered(solved, connector, found, tuple(before), tuple(after), lone, _linked(solved, per_link))
    entries = _entries(ordered, names)
    holds = lone or _described(solved)
    held = (Resource(connector, named=solved.through),) if holds else ()
    return Plan(runner="owner", staging=staging(found), resources=held,
                programs=ordered + entries if alone else entries + ordered, entries=dict(names))


def _described(solved: Solved) -> bool:
    """Whether the root `solved` is planned in is a described port's (`solve.described_rows`), whose frames
    outputs hold the connector as a lone head's do."""
    from nxs.camera.solve import described_rows

    view = planned_in(solved)
    return view is not None and described_rows(view) is not None


def staging(found: Mapping[str, int]) -> Tuple[Tuple[int, int], ...]:
    """What the owner stages of the names `found` settled at its connector, each at its index: the
    virtual channel, the camera door and the part of each of the connector's `vcs` stream places,
    a place with no stream at its door and part 0, then the connection's lanes and rate
    (`_connection`), then the values of `_TAIL`, 0 for one unsettled."""
    values = []
    streamed = False
    for k in range(int(found.get("vcs", 0))):
        vc = int(found.get(f"{settled.STREAM_VC}{k}", NO_STREAM))
        stream = (vc, int(found.get(f"{settled.STREAM_DOOR}{k}", 0)), int(found.get(f"{settled.STREAM_PART}{k}", 0)))
        values += [NO_STREAM, 0, 0] if vc == NO_STREAM else list(stream)
        streamed = streamed or vc != NO_STREAM
    values += [*_connection(found, streamed), *(int(found.get(name, 0)) for name in _TAIL)]
    return tuple(enumerate(values))


def _connection(found: Mapping[str, int], streamed: bool) -> Tuple[int, int]:
    """The lanes and the lane rate the owner stages of the connection into its connector: a lone
    head's own lanes at no rate, the solved lanes and rate where a camera's stream rides a place
    (`streamed`), else none."""
    if settled.HEAD_LANES in found:
        return int(found[settled.HEAD_LANES]), 0
    if not streamed:
        return 0, 0
    return int(found.get("lanes", 0)), int(found.get("rate_mbps", 0))


def describe_connector(name: str, lanes: int, vcs: int):
    """The description of the camera connector `name` with `lanes` lanes and `vcs` virtual channels.

    The ports are the connector with its CSI input, its I²C and reset outputs, and a value input
    for the virtual channel, the door and the part of each stream place. The rows are
    `<name>_lanes` (each lane count up to `lanes`), `<name>_rate` (any lane rate a CSI lane
    carries) and `<name>_vcs`. Returns the ports and the rows."""
    counts = tuple(n for n in LANE_COUNTS if n <= int(lanes)) or (int(lanes),)
    lane_row = Parameter(name=f"{name}{settled.LANES_ROW}", unit="", id=NxsMap.ParamId.CUSTOM,
                         kind=NxsDriverImage.ParamKind.RUN, values=counts, default=counts[-1], is_range=False,
                         present=RowPresentation(unit="", exponent=0))
    return ((*connector_ports(name), *stream_inputs(name, vcs)),
            (lane_row, rate_row(name), fixed_row(f"{name}_vcs", int(vcs))))


def _ordered(solved: Solved, connector: str, found: Mapping[str, int], before: Tuple[int, ...],
             after: Tuple[int, ...], lone: bool, linked: Tuple[Step, ...]) -> Tuple[Program, ...]:
    """The owner's programs with an order. None where the image touches no head, or a lone
    connector carries no camera. Where another node masters the NXS Hub's bus the bring-up runs the
    owner's own steps alone, those after the links whether or not a camera rides the port, each
    link's steps `linked` before them. A lone head's declared gain is written before them all, since
    the owner counts the head's frames there, as an NXS Hub's part of the bring-up writes its heads'."""
    cameras = _carries_camera(found)
    if _unstaged(solved, lone, cameras):
        return ()
    passive = int(solved.facts.get(settled.OWNED, 1)) == 0
    gained = lone and not passive and settled.GAIN_MDB in found
    gain = (Slot(slots.GAIN, connector),) if gained else ()
    up = _up(connector, before, (*gain, *linked, *_steps(after)) if cameras or passive else (), passive, lone)
    return up + (_lone(connector, found) if lone and not passive else ())


def _carries_camera(found: Mapping[str, int]) -> bool:
    """Whether a camera's stream rides one of the connector's `vcs` stream places."""
    return any(int(found.get(f"{settled.STREAM_VC}{k}", NO_STREAM)) != NO_STREAM
               for k in range(int(found.get("vcs", 0))))


def _unstaged(solved: Solved, lone: bool, cameras: bool) -> bool:
    """Whether the owner's image touches no head, or a lone connector carries no camera."""
    return int(solved.facts.get(settled.STAGED, 1)) == 0 or (lone and not cameras)


def _up(connector: str, before: Tuple[int, ...], after: Tuple[Union[Step, Slot], ...], passive: bool,
        lone: bool) -> Tuple[Program, ...]:
    """The owner's bring-up: its steps `before`, the slot `up` on the connector unless the owner is
    passive, then the steps `after`; none where that leaves no step. It touches the port unless the
    head is lone or the owner passive."""
    middle = () if passive else (Slot(slots.UP, connector),)
    order = (*_steps(before), *middle, *after)
    touches = 0 if lone or passive else NxsMap.PROGRAM_TOUCH_PORT
    return (Program("up", Event.INITIALIZATION, order=order, touches=touches),) if order else ()


def _steps(entries: Sequence[int]) -> Tuple[Step, ...]:
    """One step of the owner's runner for each of `entries`, in order."""
    return tuple(Step(int(entry)) for entry in entries)


def _linked(solved: Solved, entries: Sequence[int]) -> Tuple[Step, ...]:
    """One step of each of `entries` for each camera link of the root's port, in link order, acting for the
    resource the NXS Hub holds at the link (`frames_offer.held`). None on a port with no NXS Hub, and for a
    root a test plans by hand, which names no link."""
    from nxs.camera.frames_offer import cameras, held
    from nxs.camera.port import PortView

    view = planned_in(solved) if entries else None
    port = PortView.of(view) if view is not None else None
    if port is None or port.nxs_hub is None:
        return ()

    return tuple(Step(int(entry), resource=held(view, port, link)) for link in cameras(port) for entry in entries)


def _lone(connector: str, found: Mapping[str, int]) -> Tuple[Program, ...]:
    """A lone head's schedules (`LONE_PROGRAMS`), each the slots its link's blocks fill on the
    connector; the GAIN slot only where a gain is declared, and a schedule left with no slot
    not at all."""
    gained = settled.GAIN_MDB in found
    stated = ((name, event, tuple(slot for slot in taken if gained or slot != slots.GAIN), soft)
              for name, event, taken, soft in LONE_PROGRAMS)
    return tuple(Program(name, event, order=tuple(Slot(slot, connector, soft=soft) for slot in taken))
                 for name, event, taken, soft in stated if taken)


def _entries(ordered: Sequence[Program], names: Mapping[int, str]) -> Tuple[Program, ...]:
    """A one-entry program for each entry of the owner's that a step of `ordered` runs, by its name."""
    ops = sorted({step.entry for program in ordered for step in program.order if isinstance(step, Step)})
    return tuple(Program(names[op], Event.FORCED, entry=op) for op in ops)
