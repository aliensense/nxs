# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's declaration laws: what it holds of a whole
declaration beyond one connection. Each reads the declared graph and the
place a refusal names, and refuses by raising `blocks.Refused`. An NXS Hub
is a node with GMSL link inputs, `gmsl.<letter>`. Its owner is the host
node where one stands, else the node that masters its bus. The names a
link's serializer takes close the module."""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from nxs import blocks
from nxs._generated_constants import NxsDevices
from nxs.blocks import Refused
from nxs.description import PortDirection, PortType
from nxs.personality.pins import HOST_ADDRESS
from nxs.description_connectors import connector_of
from nxs.personality.description_pod import ADDRESS
from nxs.camera.dsl import EXPOSURE_IN, GAIN_IN, GAIN_OUT
from nxs.camera.laws import SYNC_PACED, SYNC_ROW
from nxs.suite.nodes import ALIAS, DOOR, Edge, End, Graph, Node, drop_line, end_text

#: The next command for a link a head is connected into straight.
WRITES_SERIALIZERS = "nxs generate (writes the serializer node of each link)"
#: The prefix of the name the tool gives an NXS Hub node, before its connector, `nxs-hub-cam0`.
NXS_HUB_PREFIX = "nxs-hub-"
#: The next command for a pod whose alias or door answers where another device does.
_WRITES_POD_ADDRESSES = "nxs generate (writes each NXS Pod's alias and door)"
#: The pod door every NXS Pod straps until its `address` pin names another; its camera door is one above.
_STRAPPED = int(NxsDevices.RBDevice.NXS)
#: How far a pod's camera door sits above its NXS Pod door.
_DOOR_ABOVE = int(NxsDevices.RBDevice.NXS_CAM) - _STRAPPED
#: The port types of a camera chain, the camera family's own.
_CHAIN = (PortType.CSI, PortType.CSI_SENSOR, PortType.GMSL)


def follower_pair(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """A follower's camera paired with its leader's on one port and of one kind.

    The executor runs one value connection on a camera chain: the leader
    camera's `gain` into the other camera's `gain_in`, both behind the links
    of one NXS Hub, once on that NXS Hub. The port is the host's connector
    the NXS Hub feeds, else the NXS Hub."""
    leaders: Dict[str, str] = {}
    for edge in graph.value_connections:
        if any(_ported(graph, end[0], _CHAIN) for end in (edge.source, edge.target)):
            _follow(graph, edge, leaders, f"{where}.connections.{end_text(edge.source)}")
    return None


def exposure_driver(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """One driver of a camera's exposure.

    A camera takes the exposure and the gain its `exposure_in` feeds as one
    commit, so a camera fed there takes no `gain_in`. A camera its NXS Hub
    paces by a pulse whose low time is its exposure takes no `exposure_in`.
    The refusal stands at the connection that feeds `exposure_in`."""
    for edge in (edge for edge in graph.edges if edge.target[1] == EXPOSURE_IN):
        camera, place = edge.target[0], f"{where}.connections.{end_text(edge.line[0])}"
        gain = next((e for e in graph.edges if e.target == (camera, GAIN_IN)), None)
        if gain is not None:
            raise Refused(f"{place}: {camera} takes its exposure and its gain at {EXPOSURE_IN}, and "
                          f"{end_text(gain.source)} feeds its {GAIN_IN} too",
                          [drop_line(gain.line), drop_line(edge.line)], where=place)
        nxs_hub = _pulsing(graph, camera)
        if nxs_hub is not None:
            raise Refused(f"{place}: {camera} rides {nxs_hub}, whose pulse paces it, and its exposure is the "
                          f"pulse's low time, so it takes no {EXPOSURE_IN}",
                          [f"{SYNC_ROW}: free on {nxs_hub}", drop_line(edge.line)], where=place)
    return None


def one_master(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """One node masters each NXS Hub's bus.

    An NXS Hub has an I²C input at each of its connectors, and one of them
    is fed. The refusal stands at the later line and offers each line
    dropped, a cable's also replaced by its stream's member line."""
    for nxs_hub in _nxs_hubs(graph):
        buses = set(_ends(nxs_hub, PortType.I2C, PortDirection.INPUT))
        fed = [edge for edge in graph.edges if edge.target in buses]
        if len(fed) > 1:
            first, later = fed[0], fed[1]
            place = f"{where}.connections.{end_text(later.line[0])}"
            raise Refused(f"{place}: {first.source[0]} feeds {end_text(first.target)} and {later.source[0]} feeds "
                          f"{end_text(later.target)}, and an NXS Hub's bus takes one master",
                          [*_unmastered(graph, later), *_unmastered(graph, first)], where=place)
    return None


def streams_fit(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """The streams an owner's connector takes fit its `streams_max`.

    The owner's connector states the virtual channels it captures in its
    `vcs` attribute row. The first output of an NXS Hub carries every camera
    link, another the links its `<output>_streams` mask names."""
    for edge in (edge for edge in graph.edges if _owned_stream(graph, edge)):
        nxs_hub, owner = graph.nodes[edge.source[0]], graph.nodes[edge.target[0]]
        row = owner.description.attributes(edge.target[1]).get("vcs")
        captures = int(owner.values.get(row.name, row.default)) if row is not None else None
        cameras = len(_carried(graph, nxs_hub, edge.source[1]))
        if captures is not None and cameras > captures:
            place = f"{where}.connections.{end_text(edge.source)}"
            connector = connector_of(owner.description, edge.target[1]) or edge.target[1]
            raise Refused(f"{place}: {nxs_hub.name} carries {cameras} camera links on {cameras} virtual channels, "
                          f"and {owner.name}.{connector} captures {captures}",
                          [f"one camera link on {nxs_hub.name}"], where=place)
    return None


def head_into_link(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """A head connects into a link that carries its stream.

    A head output joined straight to an NXS Hub's link, as a lenient read of
    a draft keeps it, is refused, naming the line by the head's connector and
    the serializer node that carries the head there."""
    for edge in graph.edges:
        head, link = graph.port_of(edge.source), graph.port_of(edge.target)
        if (head.type, head.direction, link.type, link.direction) == (
                PortType.CSI_SENSOR, PortDirection.OUTPUT, PortType.GMSL, PortDirection.INPUT):
            connector = connector_of(graph.nodes[edge.source[0]].description, edge.source[1])
            line = (edge.source[0], connector) if connector else edge.source
            shown = "carries a head output" if connector else "is a head output"
            place = f"{where}.connections.{end_text(line)}[0]"
            raise Refused(f"{place}: {end_text(line)} {shown}, and {end_text(edge.target)} is a link, which takes a "
                          f"gmsl source: a head reaches a link through the block that feeds it, a serializer node",
                          head_alternatives(graph, edge.source, edge.target), where=place)
    return None


def separable_heads(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """The heads of one port answer at addresses the owner can tell apart.

    On an NXS Hub's bus a pod answers at its alias and its door, apart from
    the NXS Hub and from each link's source. Every pod's strapped pair
    answers on every link the NXS Hub merges, so two pods answer apart only
    through their aliases. An NXS Camera answers at the camera door alias the
    NXS Hub names for its link. Of two links that clash, the later is refused."""
    for nxs_hub in _nxs_hubs(graph):
        links = _links(graph, nxs_hub)
        pods = [link for link in links if link.pod is not None]
        _free(nxs_hub, links, pods, f"{where}.nodes")
        for index, link in enumerate(pods):
            _apart(link, pods, pods[:index], f"{where}.nodes.{link.pod.name}.parameters.address")
        _cameras_apart(nxs_hub, links, pods, f"{where}.nodes")
    return None


def pod_addressed(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """A pod declares the addresses its camera chain gives it.

    Behind an NXS Hub's link the link's source translates the pod's strapped
    pair to its `alias` and `door`, so the pod declares both, seeded where
    the NXS Hub names the link's aliases. Nothing translates on a
    connector's own bus, where the pod answers at the address it straps and
    declares neither."""
    behind = _pods_behind(graph)
    for node in (node for node in graph.nodes.values() if node.is_pod()):
        place = f"{where}.nodes.{node.name}.parameters"
        if node.name in behind:
            _pod_pair(node, *behind[node.name], place)
            continue
        _refuse_stray_pair(graph, node, place)
    return None


def _pods_behind(graph: Graph) -> Dict[str, Tuple[Node, str]]:
    """Each pod a link of an NXS Hub feeds, by name: the NXS Hub and the link's letter."""
    behind = {}
    for nxs_hub in _nxs_hubs(graph):
        for letter in _nxs_hub_links(nxs_hub):
            fed = graph.source(nxs_hub.name, f"gmsl.{letter}")
            pod = _chain_pod(graph, graph.nodes[fed[0]]) if fed is not None else None
            behind.update({pod.name: (nxs_hub, letter)} if pod is not None else {})
    return behind


def _refuse_stray_pair(graph: Graph, node: Node, place: str) -> None:
    """Refuse the alias or the door a pod on a connector's own bus declares at `place`, where nothing
    translates its address."""
    stray = next((key for key in (ALIAS, DOOR) if key in node.pins), None)
    if stray is not None and _chained(graph, node):
        raise Refused(f"{place}.{stray}: nothing translates on the connector's own bus, and the NXS Pod "
                      f"answers at the address it straps", [f"drop nodes.{node.name}.parameters.{stray}"],
                      where=f"{place}.{stray}")


def _pod_pair(node: Node, nxs_hub: Node, letter: str, place: str) -> None:
    """Refuse the pod `node` behind link `letter` of `nxs_hub` where it declares no alias or no door, the
    one the NXS Hub names for the link the seed of the fix, a door one above a declared alias."""
    named = link_aliases(nxs_hub.type).get(letter)
    seeds = {ALIAS: getattr(named, "pod", None),
             DOOR: int(node.pins[ALIAS]) + _DOOR_ABOVE if ALIAS in node.pins else getattr(named, "door", None)}
    missing = next((key for key in (ALIAS, DOOR) if key not in node.pins), None)
    if missing is not None:
        seed = seeds[missing]
        raise Refused(f"{place}: an NXS Pod behind {nxs_hub.name}.gmsl.{letter} answers at the {missing} the graph "
                      f"gives it, and {node.name} declares none",
                      [_WRITES_POD_ADDRESSES, *([f"nodes.{node.name}.parameters.{missing}: {int(seed):#04x}"]
                                                if seed is not None else [])], where=place)


def _chained(graph: Graph, node: Node) -> bool:
    """Whether the pod `node` feeds a camera chain: its head output is connected."""
    head = node.head_output()

    return head is not None and bool(graph.targets(node.name, head))


def host_addressed(graph: Graph, where: str) -> Optional[Mapping[str, Any]]:
    """A `host_address` pin is a bare head's behind an NXS Hub.

    The link's serializer translates the pin to the address the head
    straps. A camera on a connector has no serializer, and an NXS Pod or an
    NXS Camera answers at its doors, so the pin is refused on each."""
    for camera in graph.nodes.values():
        fact = _pin_refused(graph, camera) if HOST_ADDRESS in camera.pins else None
        if fact is not None:
            place = f"{where}.nodes.{camera.name}.parameters.{HOST_ADDRESS}"
            raise Refused(f"{place}: {fact}", [f"drop nodes.{camera.name}.parameters.{HOST_ADDRESS}"], where=place)
    return None


def _pin_refused(graph: Graph, camera: Node) -> Optional[str]:
    """Why `camera` takes no `host_address` pin, None where it does: its chain is followed through each
    head output to a link, past any NXS Pod that carries it, or to a connector that feeds nothing on."""
    node, carried, seen = camera, False, set()
    while node.name not in seen:
        seen.add(node.name)
        out = node.link_output() or node.head_output()
        if out is None:
            return "a camera on a connector has no serializer to translate its address"
        targets = graph.targets(node.name, out)
        if not targets:
            return None
        if graph.port_of(targets[0]).type == PortType.GMSL:
            break
        node = graph.nodes[targets[0][0]]
        carried = carried or node.is_pod()
    if carried or _nxs_camera(camera):
        return ("only a bare head behind an NXS Hub takes a host address, and an NXS Pod or an NXS Camera "
                "answers at its doors")
    return None


def _pack_laws(nxs_hub_type: str) -> Any:
    """The laws the block of an NXS Hub's type publishes (`blocks.find`); None where no installed block
    describes the type."""
    try:
        block = blocks.find(nxs_hub_type)
    except Exception:        # noqa: BLE001 (an NXS Hub whose pack does not load names nothing)
        return None
    return block.describe().laws if block is not None else None


def serializer_part(nxs_hub_type: str) -> Optional[str]:
    """The serializer part an NXS Hub's links take, as its block's laws name it (`serializer`); None
    where no NXS Hub this host holds names one."""
    named = getattr(_pack_laws(nxs_hub_type), "serializer", None)

    return named() if named is not None else None


def link_aliases(nxs_hub_type: str) -> Mapping[str, Any]:
    """Where the host reaches what rides each link of an NXS Hub, by link, as its block's laws name them
    (`aliases`: each with a pod's `pod` and `door` alias and a bare head's `head`); empty where
    no NXS Hub this host holds names them."""
    named = getattr(_pack_laws(nxs_hub_type), "aliases", None)

    return dict(named()) if named is not None else {}


def serializer_name(nxs_hub: str, letter: str, taken=()) -> str:
    """The name of the serializer node on an NXS Hub's link: `ser-<port>-<l>`
    for an NXS Hub named `nxs-hub-<port>`, else `ser-<nxs_hub>-<l>`, numbered past the
    first where `taken` holds it."""
    stem = nxs_hub.removeprefix(NXS_HUB_PREFIX)
    name, n = f"ser-{stem}-{letter.lower()}", 2
    while name in taken:
        name, n = f"ser-{stem}-{letter.lower()}-{n}", n + 1
    return name


def head_alternatives(graph: Graph, source: End, link: End) -> List[str]:
    """What carries a head connected straight into a link onto it: the
    serializer node `nxs generate` writes, and the two connections through
    a serializer of the NXS Hub's part. The head's line is keyed by the
    connector that carries `source`, so a member source joins the
    serializer's `csi` connector by its own connector."""
    nxs_hub = graph.nodes[link[0]]
    letter = link[1].rsplit(".", 1)[-1]
    ser = serializer_name(nxs_hub.name, letter, graph.nodes)
    part = serializer_part(nxs_hub.type) or "<a serializer>"
    head = (source[0], connector_of(graph.nodes[source[0]].description, source[1]) or source[1])
    return [WRITES_SERIALIZERS, f'nodes.{ser}: {{type: "{part}"}}',
            f"connections.{end_text(head)}: [{ser}.csi]",
            f"connections.{ser}.gmsl: [{end_text(link)}]"]


# ── the graph as the laws read it ────────────────────────────────────

def _ends(node: Node, port_type: int, direction: int) -> Iterator[End]:
    """The node's ports of a type and a direction, each as an end, in its description's order."""
    return ((node.name, port.name) for port in node.description.ports
            if port.type == port_type and port.direction == direction)


def _ported(graph: Graph, name: str, types: Tuple[int, ...]) -> bool:
    """Whether the node `name` has a port of one of `types`."""
    return any(port.type in types for port in graph.nodes[name].description.ports)


def _nxs_hub_links(node: Node) -> List[str]:
    """The letters of the links an NXS Hub takes, its `gmsl.<letter>` inputs; none for any other node."""
    return [port.split(".", 1)[1] for _, port in _ends(node, PortType.GMSL, PortDirection.INPUT) if "." in port]


def _nxs_hubs(graph: Graph) -> List[Node]:
    """The graph's NXS Hubs in its order."""
    return [node for node in graph.nodes.values() if _nxs_hub_links(node)]


def _owned_stream(graph: Graph, edge: Edge) -> bool:
    """Whether `edge` carries an NXS Hub's CSI output into the node that owns the NXS Hub's root."""
    source = graph.nodes[edge.source[0]]
    return (bool(_nxs_hub_links(source)) and graph.port_of(edge.source).type == PortType.CSI
            and graph.nodes[edge.target[0]] is _owner(graph, source))


def _owner(graph: Graph, nxs_hub: Node) -> Optional[Node]:
    """The node that owns an NXS Hub's root: the host node where one stands, else the node that feeds
    one of the NXS Hub's I²C inputs, followed back through a bus port another node feeds."""
    host = graph.host()
    if host is not None:
        return host
    end = next((found for found in (graph.source(*bus) for bus in _ends(nxs_hub, PortType.I2C, PortDirection.INPUT))
                if found is not None), None)
    seen = set()
    while end is not None and end not in seen and graph.port_of(end).direction == PortDirection.BUS:
        seen.add(end)
        end = graph.source(*end) or end
    return graph.nodes[end[0]] if end is not None else None


def _camera(graph: Graph, nxs_hub: Node, letter: str) -> Optional[Node]:
    """The camera behind an NXS Hub's link: the last node of the chain that feeds it, through each head
    input; None where a head input in the chain is not fed."""
    found = graph.source(nxs_hub.name, f"gmsl.{letter}")
    node = graph.nodes[found[0]] if found is not None else None
    while node is not None and node.head_input() is not None:
        found = graph.source(node.name, node.head_input())
        node = graph.nodes[found[0]] if found is not None else None
    return node


def _carried(graph: Graph, nxs_hub: Node, output: str) -> List[str]:
    """The camera links an NXS Hub's output carries: every one from its first CSI output, else those
    its `<output>_streams` mask names, a bit for each link in the NXS Hub's order, every one at 0."""
    cameras = [letter for letter in _nxs_hub_links(nxs_hub) if _camera(graph, nxs_hub, letter) is not None]
    first = next(_ends(nxs_hub, PortType.CSI, PortDirection.OUTPUT), (nxs_hub.name, output))[1]
    row = f"{nxs_hub.description.attribute_prefix(output)}streams"
    mask = int(nxs_hub.values.get(row, 0)) if output != first else 0
    return [letter for index, letter in enumerate(_nxs_hub_links(nxs_hub))
            if letter in cameras and (not mask or mask & (1 << index))]


def _port_name(graph: Graph, nxs_hub: str) -> str:
    """A camera port by its name: the host's connector the NXS Hub feeds, else the NXS Hub's node."""
    host = graph.host()
    fed = [edge.target[1] for edge in graph.edges if edge.source[0] == nxs_hub and host is not None
           and edge.target[0] == host.name and graph.port_of(edge.target).type == PortType.CSI]
    return (connector_of(host.description, fed[0]) or fed[0]) if fed else nxs_hub


def _riding(graph: Graph, camera: str) -> Optional[Tuple[str, str]]:
    """The port and the link a camera rides. None for a camera that reaches no link."""
    link = _link(graph, camera)

    return None if link is None else (_port_name(graph, link[0]), link[1].split(".", 1)[1])


def _link(graph: Graph, camera: str) -> Optional[End]:
    """The NXS Hub's link input a camera rides: its chain followed through each head output to an NXS
    Hub's `gmsl.<letter>`. None for a camera that reaches no link."""
    node, seen = graph.nodes[camera], set()
    while node.name not in seen:
        seen.add(node.name)
        out = node.link_output() or node.head_output()
        targets = graph.targets(node.name, out) if out is not None else []
        if not targets:
            return None
        if graph.port_of(targets[0]).type == PortType.GMSL:
            return targets[0]
        node = graph.nodes[targets[0][0]]
    return None


def _pulsing(graph: Graph, camera: str) -> Optional[str]:
    """The NXS Hub that paces a camera by a pulse whose low time is its exposure: one whose frame sync
    row runs a pulse, on a link to a camera whose laws state a pulse-width exposure. None otherwise."""
    link = _link(graph, camera)
    if link is None or graph.nodes[link[0]].values.get(SYNC_ROW) not in SYNC_PACED:
        return None
    block = blocks.find(graph.nodes[camera].type)
    laws = getattr(block.describe(), "laws", None) if block is not None else None
    trigger = (laws.facts().raw("trigger") or {}) if laws is not None else {}

    return link[0] if (trigger.get("timing") or {}).get("pulse_width_is_exposure") else None


def _follow(graph: Graph, edge: Edge, leaders: Dict[str, str], place: str) -> None:
    """Take one value connection as its port's follower pair, noting the leading link in `leaders`."""
    if (edge.source[1], edge.target[1]) != (GAIN_OUT, GAIN_IN):
        raise Refused(f"{place}: the executor runs no value connection from {end_text(edge.source)} into "
                      f"{end_text(edge.target)}; it copies a camera's gain into another's gain_in",
                      ["connections.<camera>.gain: [<the other camera>.gain_in]"], where=place)
    lead, follower = _riding(graph, edge.source[0]), _riding(graph, edge.target[0])
    if lead is None or follower is None or lead[0] != follower[0]:
        raise Refused(f"{place}: a follower copies a gain between two cameras of one port on its bus, and "
                      f"{edge.source[0]} and {edge.target[0]} ride no one port",
                      ["two cameras on the links of one NXS Hub"], where=place)
    if lead[0] in leaders:
        raise Refused(f"{place}: {lead[0]} follows link {leaders[lead[0]]} already, and a pair runs one gain",
                      [f"drop connections.{end_text(edge.source)}"], where=place)
    leaders[lead[0]] = lead[1]


def _unmastered(graph: Graph, edge: Edge) -> List[str]:
    """The edits that take a line feeding an NXS Hub's I²C input out: drop it, and where a cable wrote
    it, write the cable's stream member lines in its place."""
    if edge.cable is None:
        return [drop_line(edge.line)]
    cable = f"connections.{end_text(edge.cable[0])}: [{end_text(edge.cable[1])}]"
    streams = [member for member in graph.cables()[edge.cable]
               if graph.port_of(member.source).type in (PortType.CSI, PortType.CSI_SENSOR)]
    return [drop_line(edge.line), *(f"connections.{end_text(member.source)}: [{end_text(member.target)}] in place "
                                    f"of {cable}" for member in streams)]


# ── the addresses on an NXS Hub's bus ────────────────────────────────

@dataclasses.dataclass(frozen=True)
class _Pod:
    """A pod behind a link: its node's name, the alias and the door the graph gives it, and the pod
    door it straps (its camera door one above)."""

    name: str
    alias: int
    door: int
    strap: int


@dataclasses.dataclass(frozen=True)
class _Link:
    """One fed link of an NXS Hub as its addresses read: its letter, where its source answers, the pod
    it carries and its camera."""

    letter: str
    source: Optional[int]
    pod: Optional[_Pod]
    camera: Optional[Node]


def _links(graph: Graph, nxs_hub: Node) -> List[_Link]:
    """Each link of `nxs_hub` a source feeds, in the NXS Hub's order."""
    out = []
    for letter in _nxs_hub_links(nxs_hub):
        fed = graph.source(nxs_hub.name, f"gmsl.{letter}")
        if fed is not None:
            source = graph.nodes[fed[0]]
            out.append(_Link(letter, _source_address(nxs_hub, letter, source), _pod(graph, source),
                             _camera(graph, nxs_hub, letter)))
    return out


def _pod(graph: Graph, source: Node) -> Optional[_Pod]:
    """The pod in the chain behind a link's source, None for none or for one the graph gives no alias or
    door (`pod_addressed` refuses it)."""
    node = _chain_pod(graph, source)
    if node is None or ALIAS not in node.pins or DOOR not in node.pins:
        return None
    return _Pod(node.name, int(node.pins[ALIAS]), int(node.pins[DOOR]), int(node.pins.get(ADDRESS, _STRAPPED)))


def _chain_pod(graph: Graph, source: Node) -> Optional[Node]:
    """The pod node in the chain behind a link's source, followed down each head input; None for none."""
    node: Optional[Node] = source
    while node is not None and not node.is_pod():
        found = graph.source(node.name, node.head_input()) if node.head_input() is not None else None
        node = graph.nodes[found[0]] if found is not None else None
    return node


def _source_address(nxs_hub: Node, letter: str, source: Node) -> Optional[int]:
    """Where a link's source answers: the NXS Hub's row for the link, else the source's `address` row,
    else the address its description straps."""
    for node, row in ((nxs_hub, f"link_{letter.lower()}_address"), (source, ADDRESS)):
        if row in (r.name for r in node.description.rows):
            return int(node.values.get(row, node.description.row(row).default))
    return source.description.identity.address


def _free(nxs_hub: Node, links: List[_Link], pods: List[_Link], at: str) -> None:
    """Refuse a pod whose door is its alias, or whose alias or door is the NXS Hub's address or a
    link source's."""
    address = nxs_hub.pins.get(ADDRESS, nxs_hub.description.identity.address)
    taken = {int(link.source): f"link {link.letter}'s source" for link in reversed(links) if link.source is not None}
    taken.update({int(address): "the NXS Hub's address"} if address is not None else {})
    for pod in (link.pod for link in pods):
        if pod.door == pod.alias:
            raise Refused(f"{at}.{pod.name}.parameters.door: {pod.door:#04x} is also {pod.name}'s alias, and the "
                          f"NXS Pod door and the camera door answer apart",
                          [_WRITES_POD_ADDRESSES, f"nodes.{pod.name}.parameters.door: {pod.alias + 1:#04x}"],
                          where=f"{at}.{pod.name}.parameters.door")
        clash = next(((key, held) for key, held in ((ALIAS, pod.alias), (DOOR, pod.door)) if held in taken), None)
        if clash is not None:
            place = f"{at}.{pod.name}.parameters.{clash[0]}"
            raise Refused(f"{place}: {clash[1]:#04x} is {taken[clash[1]]}, and two devices at one address merge",
                          [_WRITES_POD_ADDRESSES], where=place)


def _apart(link: _Link, pods: List[_Link], earlier: List[_Link], place: str) -> None:
    """Refuse a pod whose alias or camera door reaches a second pod: another pod's strapped pair,
    which answers on every link, or an earlier link's alias pair."""
    for what, held in (("alias", link.pod.alias), ("camera door", link.pod.door)):
        fact = _strapped(link, pods, what, held) or next(
            (_aliased(link, other, what, held, part) for other in earlier
             for part, at in (("alias", other.pod.alias), ("camera door", other.pod.door)) if at == held), None)
        if fact is not None:
            raise Refused(f"{place}: {fact}", [f"nodes.{p.pod.name}.parameters.address: the address {p.pod.name} "
                                               f"straps" for p in pods], where=place)


def _strapped(link: _Link, pods: List[_Link], what: str, held: int) -> Optional[str]:
    """Why the address `held` of the pod's `what` reaches another pod's strapped NXS Pod door or camera
    door; None where it reaches none."""
    for part, above in (("NXS Pod door", 0), ("camera door", 1)):
        others = [other.pod.name for other in pods if other is not link and other.pod.strap + above == held]
        if others:
            every = all(other.pod.strap + above == held for other in pods)
            return _strap_fact(link, len(pods), (what, held), (part, above), others[0] if not every else None)
    return None


def _strap_fact(link: _Link, pods: int, address: Tuple[str, int], strap: Tuple[str, int],
                other: Optional[str]) -> str:
    """The refusal's fact for a pod whose `address` (its part and where it answers) is the strapped
    `strap` (a part and its distance above the pod door) of the pod `other`, of every pod at None."""
    (what, held), (part, above) = address, strap
    if what == "alias" and (above, link.pod.alias) == (0, link.pod.strap):
        return (f"an NXS Pod at its strapped address {held:#04x} answers on every link, "
                f"and {pods} NXS Pods ride this NXS Hub")
    if what == "alias" and above and other is None:
        return (f"link {link.letter}'s alias {link.pod.alias:#04x} is every NXS Pod's camera door, strapped, "
                f"which answers on every link, and {pods} NXS Pods ride this NXS Hub")
    owner = f"{other}'s strapped {part}" if other is not None else f"every NXS Pod's strapped {part}"
    return (f"link {link.letter}'s alias {link.pod.alias:#04x} puts the NXS Pod's {what} at {held:#04x}, "
            f"{owner}, and two NXS Pods at one address merge")


def _aliased(link: _Link, other: _Link, what: str, held: int, part: str) -> str:
    """Why the address `held` of the pod's `what` is the earlier pod's `part`, its alias or its door."""
    if (what, part) == ("alias", "alias"):
        return (f"link {link.letter}'s alias {link.pod.alias:#04x} is also {other.pod.name}'s, and two NXS Pods "
                f"at one alias merge")
    return (f"link {link.letter}'s alias {link.pod.alias:#04x} puts the NXS Pod's {what} at {held:#04x}, "
            f"{other.pod.name}'s {part}, and two NXS Pods at one address merge")


def _cameras_apart(nxs_hub: Node, links: List[_Link], pods: List[_Link], at: str) -> None:
    """Refuse an NXS Camera on a link with no pod whose camera door alias a pod holds: its strapped
    pair, which answers on every link, or its alias pair."""
    aliases = link_aliases(nxs_hub.type) if pods else {}
    for link in (link for link in links if link.pod is None and link.letter in aliases and _nxs_camera(link.camera)):
        door = int(aliases[link.letter].door)
        for pod in (other.pod for other in pods):
            held = dict(reversed(((pod.strap, "strapped NXS Pod door"), (pod.strap + 1, "strapped camera door"),
                                  (pod.alias, "alias"), (pod.door, "camera door"))))
            if door in held:
                place = f"{at}.{link.camera.name}"
                raise Refused(f"{place}: link {link.letter}'s camera door answers at {door:#04x}, {pod.name}'s "
                              f"{held[door]}, and two devices at one address merge",
                              [f"nodes.{pod.name}.parameters.address: the address {pod.name} straps"], where=place)


def _nxs_camera(camera: Optional[Node]) -> bool:
    """Whether a camera is an NXS Camera, a head that serves its own camera door: the law family its held
    personality's facts name says so (`laws.serves_camera_door`). False for a camera no personality this
    host holds describes, or whose facts do not read."""
    from nxs.camera import personalities
    from nxs.camera.laws import family_for, serves_camera_door
    from nxs.description import DescriptionError

    try:
        facts = personalities.facts_of(camera.type) if camera is not None else None
    except DescriptionError:
        return False

    return facts is not None and serves_camera_door(family_for(facts))
