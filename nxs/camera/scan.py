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
else a head its identity register names (`pod`). A declared head is judged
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

import functools
import operator
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from ruamel.yaml.scalarint import HexInt

from nxs import blocks, discovery, packages
from nxs._generated_constants import NxsDevices, NxsMap
from nxs.camera import personalities, scan_reads, trial
from nxs.camera.declared import ALIAS, DOOR
from nxs.camera.lone import CAMERA_DOOR
from nxs.camera.laws import served_part
from nxs.description import DescriptionError
from nxs.personality.pins import CHROMACITY
from nxs.personality.description_pod import ADDRESS, POD_TYPE, serial_at
from nxs.laws import Found, Mismatch, Swept, Unverified, trying
from nxs.owner import Owner
from nxs.records.fields import PART_PARAM
from nxs.roots import RootView

#: Where an NXS Pod answers on a bus nothing translates: its register map's strap.
STRAP = int(NxsDevices.RBDevice.NXS)
#: Why an NXS Pod's camera door disowns its head, by the door's probe verdict (`NxsMap.ProbeVerdict`).
DISOWNED = {int(NxsMap.ProbeVerdict.MISMATCH): "its probe mismatched",
            int(NxsMap.ProbeVerdict.SILENT): "its probe heard no device"}


class Place(NamedTuple):
    """Where a head rides: the end it joins (an owner's connector or a link's serializer output), the
    suffix its nodes' names take (`cam0-a`), the label of its lines (`cam0/A`), where a pod and an NXS
    Camera's door answer, and where a bare head's identity register answers, None for each personality's
    own address. `linked` says whether the place lies behind an NXS Hub's link."""

    end: str
    suffix: str
    label: str
    pods: Tuple[int, ...]
    doors: Tuple[int, ...]
    head: Optional[int]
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
    line says so."""
    node, address = view.node(name), _settled(view, name)
    states = _probe(view, name).locked(hold, address)
    if states and all(locked is None for locked in states.values()):
        return [Found(name, node.type, lines=(f"NXS Hub {node.type} @0x{address:02X} does not answer and is not "
                                              f"written (check its power and cabling, then generate again)",))]
    lines = tuple(_unlocked(view, name, letter, locked) for letter, locked in states.items() if not locked)
    found = [Found(name, node.type, lines=lines)] if lines else []

    return found + [one for letter, locked in states.items() for one in _rides(view, name, letter, locked, hold)]


def _settled(view: RootView, name: str) -> int:
    """The settled address of the NXS Hub `name`: its `address` pin, else the address its description straps."""
    node = view.node(name)

    return int(node.pins.get(ADDRESS, node.description.identity.address))


def _rides(view: RootView, name: str, letter: str, locked: Optional[bool], hold) -> List[Found]:
    """What link `letter` of the NXS Hub `name` gives the scan: what rides it where it locks (`link`), its
    declared head tried on its own where it does not (`relock`), nothing where its lock does not read."""
    if locked:
        return link(view, name, letter, hold)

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


def link(view: RootView, name: str, letter: str, hold) -> List[Found]:
    """What rides link `letter` of the NXS Hub `name`: its serializer where none is declared (`source`),
    else what rides the serializer's output (`_ridden`)."""
    laws = view.node(name).description.laws
    serializer = _behind(view, name, f"gmsl.{letter}")
    if serializer is None:
        return source(name, letter, laws.serializer(), view.root.port)
    aliases = laws.aliases()[letter]
    suffix = f"{view.root.port}-{letter.lower()}"
    place = Place(f"{serializer}.csi", suffix, f"{view.root.port}/{letter}", (int(aliases.pod),),
                  (int(aliases.door), CAMERA_DOOR), int(aliases.head), True)

    return _ridden(view, hold, place, _behind(view, serializer, "csi"))


def source(nxs_hub_node: str, letter: str, part: str, port: str) -> List[Found]:
    """The serializer `part` of link `letter` of the NXS Hub `nxs_hub_node` on the connector `port`, named for
    its place (`ser-cam0-a`)."""
    name = f"ser-{port}-{letter.lower()}"

    return [Found(name, part, connections={f"{name}.gmsl": (f"{nxs_hub_node}.gmsl.{letter}",)})]


def lone_head(view: RootView, hold, taken: Optional[str]) -> List[Found]:
    """What rides the owner's connector with no NXS Hub on it: the node `taken` there judged, or what
    answers on the connector's own bus where none is (`_ridden`)."""
    port = view.root.port
    place = Place(f"{view.root.owner}.{port}", port, port, tuple(pod_addresses()), (CAMERA_DOOR,), None,
                  False)

    return _ridden(view, hold, place, taken)


def _ridden(view: RootView, hold, place: Place, rider: Optional[str]) -> List[Found]:
    """What `place` holds: what answers where nothing rides (`pod`), a declared NXS Pod's head
    (`head`), else the declared head `rider` judged by its identity register (`_judged`)."""
    if rider is None:
        return pod(view, hold, place)
    if view.node(rider).type == POD_TYPE:
        return head(view, hold, place, rider)

    return _judged(view, rider, place.label, identified(hold, place.head))


def pod(view: RootView, hold, place: Place) -> List[Found]:
    """What answers at `place` where nothing rides: an NXS Pod with the click it runs and the head its
    identity register names beside it, else its personality names; else an NXS Camera; else a head its
    identity register names."""
    answered = scan_reads.answering_pod(hold, place.pods)
    if answered is None:
        return _door(view, hold, place) or _camera(place, place.end, identified(hold, place.head))
    name = f"nxs-pod-{place.suffix}"
    beside = None if place.linked else identified(hold, place.head)
    found = Found(name, POD_TYPE, _pins(place, answered.address), {f"{name}.ser": (place.end,)},
                  tuple(f"{name}: {line}" for line in answered.lines))

    return [found, *discovery.found_click(name, answered.click), *_camera(place, f"{name}.head", beside or answered.camera)]


def _pins(place: Place, address: int) -> Dict[str, int]:
    """The pins of an NXS Pod answering at `address` at `place`: behind a link its alias pair, on a
    connector its address where that is not the strap. Each is written in hex."""
    if place.linked:
        return {ALIAS: HexInt(address), DOOR: HexInt(address + 1)}

    return {ADDRESS: HexInt(address)} if address != STRAP else {}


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
