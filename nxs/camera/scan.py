# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's scan law and its sweep law. The scan law finds the
nodes an owner finds behind the camera connector a root takes, read through
the hold the root is open on. The sweep law finds what answers on an open
leaf bus no declaration states, each block where its `answers` place it
(`sweep`).

The sweep reads the installed node packages, each block by the type its
entry point of `nxs.nodes` names (`blocks.find`): a block's `answers` say
where it answers, and an NXS Hub pack's laws name its links' aliases
(`aliases`), where a pod and a bare head behind it answer.

The owner's connectors are its node's laws (`OwnerPackage.connectors`). A
root at a port the owner states no camera connector for finds nothing.
Presence is the bus read of the block the connector takes (`PortLaws.probe`,
`PortProbe.locked`): it opens no window and holds no link off, so a link
that streams keeps streaming. A link that does not lock is a line of that
block's node, never a node of a type. On a connector that takes nothing,
an NXS Hub that reads its id is found first (`nxs_hub`). Behind a link that
locks (`link`), and on a connector that takes no NXS Hub (`lone_head`), the
law finds what rides there one place a pass: the link's serializer
(`source`), an NXS Pod at its
address with the head its personality names, else an NXS Camera's door,
else a head its identity register names (`pod`). Behind a link each is
read at the link's alias, which its serializer translates once a bring-up
wrote the pair. On the port's only link that locks it is read where it
straps too, since no other link answers there, so a first scan finds it
before any pair is written and seeds it at the link's aliases. Where
another link locks too and nothing rides the link at its aliases, the
block holds the other links off (`PortProbe.isolate`) while the rider is
read where it straps, then gives them back (`isolated`). A link that does
not lock again after the give-back has its line (`NOT_BACK`). Links a run
killed inside that hold left held off are given back before any lock is read
(`_given_back`). A link the block runs off (`PortProbe.off`), as a bring-up
of the other link alone leaves it, is read the same way: the block holds the
other links off, which opens it, its serializer is named and its rider read
where it straps, and the links are given back (`dark`). A port that runs
(`laws.runs`) and a dry run hold no link off and give none back. A declared head is judged
by its identity register, or by trial where its pod's door disowns it
(`head`), and one that answers as another part keeps its type and says so.
A declared link that does not lock is tried on its own: its declared
head's reset and join lock it again, then the shipped cam personalities
are tried where that names nothing (`relock`).
One the trial cannot identify is unverified (`laws.Unverified`).
A dry run's scan tries no head (`laws.trying`): the head's line names what
a run would try.
The part each camera's door serves comes from one status read of the root
and is laid as that camera's `chromacity` pin."""

from __future__ import annotations

import contextlib
import functools
import operator
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from ruamel.yaml.scalarint import HexInt

from nxs import blocks, discovery, packages
from nxs._generated_constants import NxsDevices, NxsMap
from nxs.camera import personalities, scan_reads, trial
from nxs.camera.declared import ALIAS, DOOR
from nxs.camera.lone import CAMERA_DOOR
from nxs.camera.laws import served_part
from nxs.description import DescriptionError
from nxs.finding import Finding
from nxs.personality.pins import CHROMACITY
from nxs.personality.description_pod import ADDRESS, POD_TYPE, SERIAL, serial_at
from nxs.laws import Found, Mismatch, Swept, Unverified, runs, trying
from nxs.owner import Owner
from nxs.records.fields import PART_PARAM
from nxs.roots import RootView

#: Where an NXS Pod answers on a bus nothing translates: its register map's strap.
STRAP = int(NxsDevices.RBDevice.NXS)
#: Why an NXS Pod's camera door disowns its head, by the door's probe verdict (`NxsMap.ProbeVerdict`).
DISOWNED = {int(NxsMap.ProbeVerdict.MISMATCH): "its probe mismatched",
            int(NxsMap.ProbeVerdict.SILENT): "its probe heard no device"}
#: The next step of a link where nothing answers, held alone or not: a rig profile declares what rides it.
PROFILES = "declare what rides it from a rig profile in /opt/aliensense/profiles/, then nxs compose"
#: The line of a link that locks beside another with nothing found past its serializer, even with the other
#: links held off (`isolated`).
UNREAD = ("{}: nothing answers at the link's aliases, nor where a rider straps with the other links held off; "
          + PROFILES)
#: The line of such a link whose lock does not return with the other links held off.
UNLOCKED_ALONE = "{}: the link does not lock with the other links held off; " + PROFILES
#: The line of such a link on a port that runs: holding a link off would drop the port's streams.
STREAMS = ("{}: nothing answers at the link's aliases, and no link is held off while the port streams; "
           "nxs down {}, then nxs generate")
#: The line of a link that locked before an isolation and does not lock again once the links are given back.
NOT_BACK = ("{}: the link did not lock again when the scan gave the links back; check its power and cabling, "
            "then nxs generate")
#: The line of such a link on a dry run, which changes nothing on the rig.
DRY = "{}: nothing answers at the link's aliases; a run holds the other links off to read where its rider straps"
#: The lines of a link the NXS Hub runs off: read with the other links held off, on a port that runs, whose
#: streams a held link would drop, and on a dry run.
OFF_READ = "{}: the NXS Hub runs the link off; the scan read it with the other links held off"
OFF_STREAMS = ("{}: the NXS Hub runs the link off, and no link is held off while the port streams; "
               "nxs down {}, then nxs generate")
OFF_DRY = "{}: the NXS Hub runs the link off; a run holds the other links off to read it"


class Place(NamedTuple):
    """Where a head rides: the end it joins (an owner's connector or a link's serializer output), the
    suffix its nodes' names take (`cam0-a`), the label of its lines (`cam0/A`), where a pod and an NXS
    Camera's door answer, and where a bare head's identity register answers, None for each personality's
    own address, each in the order they are read. `linked` says whether the place lies behind an NXS Hub's
    link, where the first pod and door addresses are the link's aliases."""

    end: str
    suffix: str
    label: str
    pods: Tuple[int, ...]
    doors: Tuple[int, ...]
    heads: Tuple[Optional[int], ...]
    linked: bool


def scan(view: RootView, owner: Owner, hold) -> List[Found]:
    """The nodes the owner `owner` finds behind the camera connector of the root `view` reads,
    through `hold`: on a connector that takes nothing an NXS Hub, else what answers there; else what
    the block it takes finds (`links`, `lone_head`), then each camera with the part its door serves.
    [] for a root that is no camera connector's."""
    if not _stated(view):
        return []
    taken = _behind(view, view.root.owner, view.root.port)
    if taken is None:
        return nxs_hub(view, hold) or lone_head(view, hold, None)
    found = links(view, taken, hold) if _probe(view, taken) is not None else lone_head(view, hold, taken)

    return [*found, *_heads(view, owner)]


def _stated(view: RootView) -> bool:
    """Whether the owner states a camera connector at the root's port."""
    laws = view.node(view.root.owner).description.laws
    return view.root.port in {connector.name for connector in getattr(laws, "connectors", tuple)()}


def _behind(view: RootView, node: str, port: str) -> Optional[str]:
    """The node of the root's tree that `node`'s port `port`, or a member of it, takes; None for none."""
    return next((name for name, (above, at) in view.tree.items()
                 if above == node and (at == port or str(at).startswith(f"{port}."))), None)


def _probe(view: RootView, node: str):
    """The bus operations at scan time of the block `node`, None for a block that states none."""
    probe = getattr(view.node(node).description.laws, "probe", None)
    return probe() if probe is not None else None


def nxs_hub(view: RootView, hold) -> List[Found]:
    """The NXS Hub whose deserializer reads an id its pack names at its `answers` on the bus of the
    connector that takes nothing, named for the connector (`nxs-hub-cam0`); none where none answers."""
    compatible = next((named for _address, _id, named in _nxs_hubs(hold) if named is not None), None)
    if compatible is None:
        return []
    name = f"nxs-hub-{view.root.port}"

    return [Found(name, compatible, connections={f"{name}.csi": (f"{view.root.owner}.{view.root.port}",)})]


def links(view: RootView, name: str, hold) -> List[Found]:
    """The NXS Hub `name` with a line for each of its links that does not lock or whose lock does not
    read, each read once on `hold` at its settled address, the line saying nothing is behind a link that
    declares nothing, then what rides each link that locks (`link`) and the declared head of each that
    does not, tried on its own (`relock`). An NXS Hub no lock of which reads does not answer, and its
    line is its block's own (`blocks.unanswered`), headed by the port."""
    node, address = view.node(name), _settled(view, name)
    _given_back(view, name, hold, address)  # a link that does not lock again reads down in `states`
    states = _probe(view, name).locked(hold, address)
    if states and all(locked is None for locked in states.values()):
        said = blocks.unanswered(node.type)
        line = (str(Finding(view.root.port, said[0], [said[1]])) if said is not None else
                f"NXS Hub {node.type} @0x{address:02X} does not answer and is not written (check its power and "
                f"cabling, then generate again)")
        return [Found(name, node.type, lines=(line,))]
    off = _off(view, name, hold, address, states)
    lines = tuple(_unlocked(view, name, letter, locked) for letter, locked in states.items()
                  if not locked and letter not in off)
    found = [Found(name, node.type, lines=lines)] if lines else []
    alone = sum(1 for locked in states.values() if locked) == 1 and None not in states.values()

    return found + [one for letter, locked in states.items()
                    for one in (dark(view, name, letter, hold) if letter in off
                                else _rides(view, name, letter, locked, hold, alone))]


def _off(view: RootView, name: str, hold, address: int, states: Mapping[str, Optional[bool]]) -> Tuple[str, ...]:
    """The links of `states` that do not lock and that the NXS Hub `name` at `address` runs off
    (`PortProbe.off`); none for a block whose probe states none."""
    off = getattr(_probe(view, name), "off", None)
    if off is None:
        return ()

    return tuple(letter for letter in off(hold, address) if states.get(letter) is False)


def dark(view: RootView, name: str, letter: str, hold) -> List[Found]:
    """What rides link `letter` of the NXS Hub `name`, which the block runs off: the block holds every
    other link off (`PortProbe.isolate`), which opens the link, with the link put to listen at a serializer's
    strap defaults (`PortProbe.listen`) where the block can, the link is read as the port's only link
    that locks (`link`), its serializer named where none is declared and its rider read where it straps,
    then the block gives the links back as it found them, the NXS Hub's line for each link that does not
    lock again (`NOT_BACK`). The NXS Hub's line where the port runs (`laws.runs`), whose streams a held
    link would drop, and on a dry run, which holds nothing off. A link that does not lock alone keeps the
    line of a link that does not lock, a declared one tried on its own (`relock`)."""
    node, label = view.node(name), f"{view.root.port}/{letter}"
    if runs(view.root.name):
        return [Found(name, node.type, lines=(OFF_STREAMS.format(label, view.root.port),))]
    if not trying():
        return [Found(name, node.type, lines=(OFF_DRY.format(label),))]
    address, serializer, probe = _settled(view, name), _behind(view, name, f"gmsl.{letter}"), _probe(view, name)
    with contextlib.ExitStack() as held:
        if getattr(probe, "listen", None) is not None:
            held.enter_context(probe.listen(hold, letter, address))
        locked = held.enter_context(probe.isolate(hold, letter, address))
        found = _opened(view, name, letter, hold, serializer) if locked else []
    down = [Found(name, node.type, lines=(NOT_BACK.format(f"{view.root.port}/{link}"),))
            for link in _given_back(view, name, hold, address)]
    if not locked:
        unlocked = Found(name, node.type, lines=(_unlocked(view, name, letter, False),))
        return [unlocked, *down, *relock(view, name, letter, hold)]

    return [Found(name, node.type, lines=(OFF_READ.format(label),)), *found, *down]


def _opened(view: RootView, name: str, letter: str, hold, serializer: Optional[str]) -> List[Found]:
    """What rides link `letter` of the NXS Hub `name` while it is the only link that locks (`link`): where
    no serializer is declared, the serializer it names and the rider read where it straps behind it."""
    found = link(view, name, letter, hold, True)
    if serializer is not None:
        return found

    return found + _ridden(view, hold, _strapped(_place(view, name, letter, found[0].node)), None)


def _given_back(view: RootView, name: str, hold, address: int) -> Tuple[str, ...]:
    """The links of the NXS Hub `name` at `address` that an isolation left held off, given back
    (`PortProbe.give_back`): before a lock is read, so the scan starts where a clean run would, and after
    each isolation. The links that locked before the isolation and do not lock now, () for none. A dry run
    and a port that runs give nothing back, as they hold nothing off, and so does a block whose probe gives
    nothing back. A transfer that fails ends the give-back alone: the block keeps its record, and the lock
    read that follows says what answers."""
    give_back = getattr(_probe(view, name), "give_back", None)
    if give_back is None or not trying() or runs(view.root.name):
        return ()
    try:
        return tuple(give_back(hold, address) or ())
    except OSError:
        return ()


def _settled(view: RootView, name: str) -> int:
    """The settled address of the NXS Hub `name`: its `address` pin, else the address its description straps."""
    node = view.node(name)

    return int(node.pins.get(ADDRESS, node.description.identity.address))


def _rides(view: RootView, name: str, letter: str, locked: Optional[bool], hold, alone: bool) -> List[Found]:
    """What link `letter` of the NXS Hub `name` gives the scan: what rides it where it locks (`link`),
    `alone` where it is the port's only link that locks and every other link's lock reads, its declared
    head tried on its own where it does not (`relock`), nothing where its lock does not read."""
    if locked:
        return link(view, name, letter, hold, alone)

    return relock(view, name, letter, hold) if locked is False else []


def relock(view: RootView, name: str, letter: str, hold) -> List[Found]:
    """The declared head behind link `letter` of the NXS Hub `name`, a link that does not lock, tried on
    its own: its reset and join (`trial.trial` with the declared type alone), then the link's lock read
    again on `hold`. A link that does not lock again keeps the declared head unverified. One the declared
    head names keeps it, unverified where its presence probe answers alone; else the shipped cam
    personalities are tried (`_tried`). A dry run tries nothing and says what a run would do. Nothing for
    a link that declares no head."""
    camera = _declared_head(view, name, letter)
    if camera is None:
        return []
    label, declared = f"{view.root.port}/{letter}", view.node(camera).type
    if not trying():
        return [Found(camera, declared, lines=(f"{label}: the link is down; a run locks it again by its declared "
                                               f"head's reset and join, and tries the shipped cam personalities "
                                               f"only where that names nothing",))]
    own = trial.trial(view, hold, camera, [declared])
    if not _probe(view, name).locked(hold, _settled(view, name)).get(letter):
        return [Unverified(camera, declared, lines=(f"{label}: the link did not lock again after its head reset and "
                                                    f"join; the declared head is seeded unverified", *own.lines))]
    said = f"{label}: the link locked again after its head reset and join"
    if own.named is not None:
        return [(Unverified if own.guess else Found)(camera, declared, lines=(said, *own.lines))]
    tried = trial.trial(view, hold, camera, [one for one in trial.candidates() if one != declared])

    return _tried(view, camera, label, tried, (f"{said}; trying the shipped cam personalities", *own.lines,
                                               *tried.lines))


def _declared_head(view: RootView, name: str, letter: str) -> Optional[str]:
    """The head the declaration states behind link `letter` of the NXS Hub `name`: on its serializer's
    output, or on the head of an NXS Pod there. None for none."""
    serializer = _behind(view, name, f"gmsl.{letter}")
    rider = _behind(view, serializer, "csi") if serializer is not None else None
    if rider is not None and view.node(rider).type == POD_TYPE:
        return _behind(view, rider, "head")

    return rider


def _unlocked(view: RootView, name: str, letter: str, locked: Optional[bool]) -> str:
    """The line of link `letter` of the NXS Hub `name`, which does not lock, or whose lock does not read
    (`locked` None): nothing is behind it where the declaration states nothing there."""
    if locked is None:
        return f"{view.root.port}/{letter}: link lock not read"
    nothing = "" if _behind(view, name, f"gmsl.{letter}") is not None else ", nothing behind it"

    return f"{letter}: link not locked{nothing}"


def link(view: RootView, name: str, letter: str, hold, alone: bool) -> List[Found]:
    """What rides link `letter` of the NXS Hub `name`: its serializer where none is declared (`source`),
    else what rides the serializer's output (`_ridden`). A rider is read at the link's alias. On the
    port's only link that locks (`alone`) it is read where it straps too, since no other link's rider
    answers there and a serializer whose power came up holds no pair until a bring-up writes one. Where
    another link locks too and nothing is found past a declared serializer, it is read where it straps
    with the other links held off (`isolated`)."""
    serializer = _behind(view, name, f"gmsl.{letter}")
    if serializer is None:
        return source(name, letter, view.node(name).description.laws.serializer(), view.root.port)
    place = _place(view, name, letter, serializer)
    rider = _behind(view, serializer, "csi")
    if alone:
        return _ridden(view, hold, _strapped(place), rider)
    found = _ridden(view, hold, place, rider)
    if found or rider is not None:
        return found

    return isolated(view, name, letter, hold, place)


def _place(view: RootView, name: str, letter: str, serializer: str) -> Place:
    """The place behind the serializer `serializer` of link `letter` of the NXS Hub `name`: read at the
    link's aliases."""
    aliases = view.node(name).description.laws.aliases()[letter]

    return Place(f"{serializer}.csi", f"{view.root.port}-{letter.lower()}", f"{view.root.port}/{letter}",
                 (int(aliases.pod),), (int(aliases.door),), (int(aliases.head),), True)


def _strapped(place: Place) -> Place:
    """`place` read where its rider straps too, after the link's aliases."""
    return place._replace(pods=(*place.pods, STRAP), doors=(*place.doors, CAMERA_DOOR), heads=(*place.heads, None))


def isolated(view: RootView, name: str, letter: str, hold, place: Place) -> List[Found]:
    """What rides link `letter` of the NXS Hub `name`, at `place`, where another link locks too and
    nothing answers at the link's aliases: the NXS Hub's block holds every other link off
    (`PortProbe.isolate`), the rider is read at the aliases and where it straps (`_ridden`), then the
    block gives the links back as it found them, the NXS Hub's line for each link that does not lock again
    (`NOT_BACK`). The serializer's line where nothing answers, where the link does not lock alone, where
    the port runs (`laws.runs`), whose streams a held link would drop, and on a dry run, which holds
    nothing off."""
    serializer = place.end.split(".")[0]
    if runs(view.root.name):
        line = STREAMS.format(place.label, view.root.port)
    elif not trying():
        line = DRY.format(place.label)
    else:
        address = _settled(view, name)
        with _probe(view, name).isolate(hold, letter, address) as locked:
            found = _ridden(view, hold, _strapped(place), None) if locked else []
        down = [Found(name, view.node(name).type, lines=(NOT_BACK.format(f"{view.root.port}/{link}"),))
                for link in _given_back(view, name, hold, address)]
        if found:
            return found + down
        line = (UNREAD if locked else UNLOCKED_ALONE).format(place.label)
        return [Found(serializer, view.node(serializer).type, lines=(line,)), *down]

    return [Found(serializer, view.node(serializer).type, lines=(line,))]


def link_of(view: RootView, pod_node: str) -> Optional[str]:
    """The label of the NXS Hub's link the NXS Pod `pod_node` rides behind its serializer (`cam0/A`), None
    where it rides none, or the block there states no bus operations at scan time."""
    serializer = view.tree.get(pod_node, (None, None))[0]
    name, port = view.tree.get(serializer, (None, None)) if serializer is not None else (None, None)
    if name is None or not str(port).startswith("gmsl.") or _probe(view, name) is None:
        return None

    return f"{view.root.port}/{str(port).rpartition('.')[2]}"


def strapped(view: RootView, hold, pod_node: str,
             act: Callable[[int], Any]) -> Optional[Tuple[Any, Tuple[str, ...]]]:
    """`act(address)` on the declared NXS Pod `pod_node` behind a link of an NXS Hub, at the address every
    NXS Pod straps, while no other NXS Pod answers there: on the port's only link that locks as it is, else
    with the other links held off (`PortProbe.isolate`) and then given back as they were. The act's answer,
    None where it did not run, and the lines of what kept it from running and of each link that does not
    lock again (`NOT_BACK`). None where the link's lock does not read, as an NXS Hub that does not answer
    leaves it: nothing there says whether the link locks."""
    serializer = view.tree[pod_node][0]
    name, port = view.tree[serializer]
    letter = str(port).rpartition(".")[2]
    label, address = link_of(view, pod_node), _settled(view, name)
    _given_back(view, name, hold, address)
    states = _probe(view, name).locked(hold, address)
    if states.get(letter) is None:
        return None
    if not states[letter]:
        return None, (f"{label}: the link does not lock; check its power and cabling",)
    if sum(1 for locked in states.values() if locked) == 1:
        return act(STRAP), ()
    with _probe(view, name).isolate(hold, letter, address) as locked:
        answer = act(STRAP) if locked else None
    down = tuple(NOT_BACK.format(f"{view.root.port}/{link}") for link in _given_back(view, name, hold, address))
    if not locked:
        return None, (f"{label}: the link does not lock with the other links held off; check its power and "
                      f"cabling", *down)

    return answer, down


def source(nxs_hub_node: str, letter: str, part: str, port: str) -> List[Found]:
    """The serializer `part` of link `letter` of the NXS Hub `nxs_hub_node` on the connector `port`, named for
    its place (`ser-cam0-a`)."""
    name = f"ser-{port}-{letter.lower()}"

    return [Found(name, part, connections={f"{name}.gmsl": (f"{nxs_hub_node}.gmsl.{letter}",)})]


def lone_head(view: RootView, hold, taken: Optional[str]) -> List[Found]:
    """What rides the owner's connector with no NXS Hub on it: the node `taken` there judged, or what
    answers on the connector's own bus where none is (`_ridden`)."""
    port = view.root.port
    place = Place(f"{view.root.owner}.{port}", port, port, tuple(pod_addresses()), (CAMERA_DOOR,), (None,),
                  False)

    return _ridden(view, hold, place, taken)


def _ridden(view: RootView, hold, place: Place, rider: Optional[str]) -> List[Found]:
    """What `place` holds: what answers where nothing rides (`pod`), a declared NXS Pod's head
    (`head`), else the declared head `rider` judged by its identity register (`_judged`)."""
    if rider is None:
        return pod(view, hold, place)
    if view.node(rider).type == POD_TYPE:
        return head(view, hold, place, rider)

    return _judged(view, rider, place.label, _identified_at(hold, place))


def pod(view: RootView, hold, place: Place) -> List[Found]:
    """What answers at `place` where nothing rides: an NXS Pod with the click it runs and the head its
    identity register names beside it, else its personality names; else an NXS Camera; else a head its
    identity register names."""
    answered = scan_reads.answering_pod(hold, place.pods)
    if answered is None:
        return _door(view, hold, place) or _camera(place, place.end, _identified_at(hold, place))
    name = f"nxs-pod-{place.suffix}"
    beside = None if place.linked else _identified_at(hold, place)
    found = Found(name, POD_TYPE, _pins(place, answered), {f"{name}.ser": (place.end,)},
                  tuple(f"{name}: {line}" for line in answered.lines))

    return [found, *discovery.found_click(name, answered.click, answered.click_bus),
            *_camera(place, f"{name}.head", beside or answered.camera)]


def _pins(place: Place, answered: scan_reads.Pod) -> Dict[str, Any]:
    """The pins of the NXS Pod `answered` at `place`: behind a link the link's alias pair, wherever it
    answered, on a connector its address where that is not the strap, each written in hex; then its
    serial where it reads one that is not all zeros, as a chip whose serial was never written reads."""
    if place.linked:
        pins: Dict[str, Any] = {ALIAS: HexInt(place.pods[0]), DOOR: HexInt(place.doors[0])}
    else:
        pins = {ADDRESS: HexInt(answered.address)} if answered.address != STRAP else {}

    return {**pins, SERIAL: answered.serial} if answered.serial.strip("0") else pins


def _camera(place: Place, end: str, compatible: Optional[str], lines: Tuple[str, ...] = ()) -> List[Found]:
    """The camera of `compatible` joining `end`, named for `place`; none where nothing names it."""
    if not compatible:
        return []
    name = f"camera-{place.suffix}"

    return [Found(name, compatible, connections={f"{name}.csi": (end,)}, lines=lines)]


def _door(view: RootView, hold, place: Place) -> List[Found]:
    """The NXS Camera whose door answers at `place`, with its line, connected with no pod. A door
    whose description names no camera is the line of the node `place` joins."""
    named = scan_reads.answering_door(hold, place.doors)
    if named is None:
        return []
    compatible, line = named
    said = (f"{place.label}: {line}",)
    if not compatible:
        node = place.end.split(".")[0]
        return [Found(node, view.node(node).type, lines=said)]

    return _camera(place, place.end, compatible, said)


def head(view: RootView, hold, place: Place, pod_node: str) -> List[Found]:
    """The head behind the declared NXS Pod `pod_node` at `place`: where none is declared, the head its
    personality names; else the declared head judged where the pod's door disowns it, by trial over the
    held cam personalities but the pod's own (`trial.trial`)."""
    pins = view.node(pod_node).pins
    address = int(pins.get(ALIAS, pins.get(ADDRESS, place.pods[0])))
    answered = scan_reads.answering_pod(hold, (address,))
    camera = _behind(view, pod_node, "head")
    if answered is None:
        return []
    if camera is None:
        return _camera(place, f"{pod_node}.head", answered.camera)
    verdict = scan_reads.door_verdict(hold, address)
    if verdict in trial.NAMED:
        return []
    said, declared = _disowned(place.label, verdict), view.node(camera).type
    if not trying():
        return [Found(camera, declared, lines=(f"{said}; a run tries the shipped cam personalities",))]
    tried = trial.trial(view, hold, camera, trial.candidates(answered.camera, first=declared))

    return _tried(view, camera, place.label, tried, (f"{said}; trying the shipped cam personalities", *tried.lines))


def _identified_at(hold, place: Place) -> Optional[str]:
    """The compatible a bare head's identity register names at `place`, at the first of its addresses
    where one cam personality's reads its id (`identified`); None for none."""
    return next((named for at in place.heads if (named := identified(hold, at)) is not None), None)


def identified(hold, at: Optional[int] = None) -> Optional[str]:
    """The compatible of the one cam personality whose identity register reads its id on `hold`, at its
    own address or at `at`; None for none or for two."""
    named = {compatible for compatible, answer in _identities() if _reads(hold, answer, at)}
    return named.pop() if len(named) == 1 else None


def _identities() -> List[Tuple[str, dict]]:
    """Each held cam personality's compatible with each of its `answers` that names a register and an id. A
    personality whose facts do not read names none."""
    found = []
    for name in personalities.names():
        try:
            facts = personalities.facts_of(name)
            found += [(facts.compatible, answer) for answer in facts.answers() if {"register", "id"} <= set(answer)]
        except (DescriptionError, ValueError):
            continue
    return found


def _reads(hold, answer: dict, at: Optional[int]) -> bool:
    """Whether the identity register `answer` names reads its id on `hold`, at `at` where given."""
    width = max(1, (int(answer["id"]).bit_length() + 7) // 8)
    try:
        read = hold.read(answer["address"] if at is None else at, bytes(answer["register"]), width)
    except OSError:
        return False
    return int.from_bytes(bytes(read), "big") == int(answer["id"])


def _tried(view: RootView, camera: str, label: str, tried: trial.Tried, lines: Tuple[str, ...]) -> List[Found]:
    """The declared camera `camera` at `label` as the trial `tried` leaves it, each with `lines`: unverified
    with its declared type where no candidate names the head, unverified with a guess, else judged
    (`_judged`)."""
    if tried.named is None:
        return [Unverified(camera, view.node(camera).type,
                           lines=(*lines, f"{label}: no shipped cam personality names the head; declare it"))]
    if tried.guess:
        return [Unverified(camera, tried.named, lines=lines)]

    return _judged(view, camera, label, tried.named, lines)


def _disowned(label: str, verdict: Optional[int]) -> str:
    """The line of the head at `label` whose NXS Pod's camera door disowns it, by the door's `verdict`."""
    reason = DISOWNED.get(verdict, "its probe named no part")

    return f"{label}: the head is not its personality's ({reason})"


def _judged(view: RootView, camera: str, label: str, named: Optional[str], lines: Tuple[str, ...] = ()) -> List[Found]:
    """The declared camera `camera` where `named` names its head as another part: the mismatch at the
    place `label`, the camera keeping its type. Where nothing names it otherwise, the camera with its
    `lines`, none for none."""
    declared = view.node(camera).type
    if named is None or named == declared:
        return [Found(camera, declared, lines=lines)] if lines else []

    return [Mismatch(camera, declared, lines=lines, where=label, answers=named)]


def _heads(view: RootView, owner: Owner) -> List[Found]:
    """Each node of the root's tree whose door serves a part in one status read of the root, with
    that part as its `chromacity` pin."""
    values = owner.values(owner.status().record)
    parts = {node: _part(values.get(node, {})) for node in view.tree}
    return [Found(node, view.node(node).type, {CHROMACITY: part}) for node, part in parts.items() if part is not None]


def _part(values: Mapping[str, int]) -> Optional[str]:
    """The part a node's `part` value names, None where it has none or it reads UNKNOWN."""
    code = values.get(PART_PARAM)
    return served_part(code) if code is not None else None


def sweep(bus) -> Swept:
    """What answers on the open leaf bus `bus` where no declaration states it, each block read where
    its `answers` place it: each NXS Hub whose deserializer reads an id at its register, each NXS Pod
    once, and each bare sensor by presence at a camera personality's address or a link's head alias."""
    pods = [(address, serial) for address in pod_addresses() if (serial := serial_at(bus, address)) is not None]
    return _laid(_nxs_hubs(bus), pods, [address for address in head_addresses() if _present(bus, address)])


def _installed() -> List[Tuple[str, Any]]:
    """Each installed node package's block, by the type its entry point names (`blocks.find`). A type whose
    block does not load answers nowhere."""
    found = []
    for name in dict.fromkeys(ep.name for ep in packages.entry_points()):
        try:
            block = blocks.find(name)
        except Exception:        # noqa: BLE001 (a package that does not load is passed over, as a sweep must go on)
            continue
        if block is not None:
            found.append((name, block))
    return found


def _aliases(field: str) -> Set[int]:
    """The alias `field` (`pod`, `door` or `head`) each installed NXS Hub pack's laws name for each of its
    links (`aliases`). A pack whose laws name none is passed over."""
    found: Set[int] = set()
    for _name, block in _installed():
        named = getattr(block.describe().laws, "aliases", None)
        found |= {int(getattr(alias, field)) for alias in named().values()} if named is not None else set()
    return found


def pod_addresses() -> List[int]:
    """Where a pod answers on a host bus, in order: where the block of the NXS Pod's type says it answers
    (`answers`), and the pod alias each installed NXS Hub pack names for each of its links, which the
    link's serializer translates to the strap."""
    pod = blocks.find(POD_TYPE)
    found = {int(answer["address"]) for answer in pod.answers()} if pod is not None else set()

    return sorted(found | _aliases("pod"))


def _nxs_hubs(bus) -> List[Tuple[int, int, Optional[str]]]:
    """Each NXS Hub deserializer that reads an id at its answers' register on `bus`, once per address
    and register, with the type whose answers state that id, None for an id none states."""
    answers = [(name, answer) for name, block in _installed()
               for answer in getattr(block, "answers", tuple)() if "register" in answer]
    named = {answer["id"]: compatible for compatible, answer in answers if "id" in answer}
    found = []
    for address, register in dict.fromkeys((a["address"], a["register"]) for _c, a in answers):
        try:
            read = bus.read(address, register, 1)[0]
        except OSError:
            continue
        found.append((address, read, named.get(read)))
    return found


def head_addresses() -> List[int]:
    """Where a bare head answers: each held camera personality's `answers`, and the head alias each
    installed NXS Hub pack names for its links. A personality that does not read drops its own alone."""
    found = _aliases("head")
    for name in personalities.names():
        try:
            facts = personalities.facts_of(name)
            found |= {int(answer["address"]) for answer in getattr(facts, "answers", tuple)()}
        except (DescriptionError, ValueError):
            continue
    return sorted(found)


def _present(bus, address: int) -> bool:
    """Whether a device acknowledges `address` on `bus`."""
    try:
        return bus.probe(address)
    except OSError:
        return False


def _laid(found_nxs_hubs: Sequence[Tuple[int, int, Optional[str]]], pods: Sequence[Tuple[int, str]],
          sensors: Sequence[int]) -> Swept:
    """The scan document's lists and rows of a sweep that found the NXS Hubs `found_nxs_hubs` (address, id and
    compatible), the NXS Pods `pods` (address and serial) and devices at `sensors`: behind an NXS Hub
    each pod once (`_each_pod_once`), and a sensor at an address a pod answers at left out."""
    found = _each_pod_once(list(pods)) if found_nxs_hubs else list(pods)
    taken = {address for address, _serial in found}
    document: Dict[str, Any] = {
        "nxs_hubs": [_nxs_hub_entry(*nxs_hub) for nxs_hub in found_nxs_hubs],
        "nxs_pods": [{"addr": a, "serial": s} for a, s in found],
        "sensors": [a for a in sensors if a not in taken],
    }
    return Swept(document=document, lines=_lines(document))


def _nxs_hub_entry(address: int, read: int, compatible: Optional[str]) -> Dict[str, Any]:
    """An NXS Hub's entry of the scan document: its address, the id it read and its compatible, where one names it."""
    return {"addr": address, "id": read, **({"compatible": compatible} if compatible else {})}


def _lines(document: Mapping[str, Any]) -> Tuple[str, ...]:
    """The rows of the scan document's lists of one bus: each NXS Hub, each NXS Pod, then each sensor."""
    return (*(_nxs_hub_line(nxs_hub) for nxs_hub in document["nxs_hubs"]),
            *(f"NXS Pod @0x{pod['addr']:02X} serial {pod['serial']}" for pod in document["nxs_pods"]),
            *(f"sensor @0x{a:02X}" for a in document["sensors"]))


def _nxs_hub_line(nxs_hub: Mapping[str, Any]) -> str:
    """An NXS Hub's row: its address, and its compatible or its id."""
    compatible = nxs_hub.get("compatible")
    named = f"NXS Hub {compatible}" if compatible else f"id 0x{nxs_hub['id']:02X}"

    return f"NXS Hub @0x{nxs_hub['addr']:02X} ({named})"


def _each_pod_once(pods: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    """The pods behind an NXS Hub, each listed once. A pod answers at its link's
    alias, and where the NXS Hub maps the aliases at the address every pod straps
    too: there the pods answer together, and the serial read is the AND of
    theirs. That answer is left out when the aliased pods account for it. It
    stays without a serial when a pod with no alias answers in it, and as it
    reads when it is no merge of the aliased pods: a pod of its own."""
    strap = int(NxsDevices.RBDevice.NXS)
    aliased = [(addr, serial) for addr, serial in pods if addr != strap]
    shared = next((serial for addr, serial in pods if addr == strap), None)
    if shared is None or not aliased:
        return pods
    unnamed = [(strap, "?")] + aliased
    try:
        together = functools.reduce(operator.and_, (int(serial, 16) for _addr, serial in aliased))
        answer = int(shared, 16)
    except ValueError:
        return unnamed
    if answer == together:
        return aliased
    return unnamed if answer & together == answer else pods
