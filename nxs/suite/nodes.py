# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The declaration as a graph: each node a block of a type, and the
connections keyed by the source port (ADR 0029). A node's type resolves to
its description (`nxs.description.of_type`), which fixes its ports and the
rows its parameters name. A parameter is a row of the block in the row's
display form, or an identity pin. A connection joins ports that exist,
from a port that feeds to one that takes, of types that meet
(`nxs.ports`), whose same-named attributes agree; an input takes one
source, and an output that is no bus feeds one port. A connection of two
connectors stands for one cable: it joins the connectors' members
(`description_connectors.pair`), each pair a connection of its own, and a
connector takes one cable. A role follows from the ports, the pins and the
connections: a host is a node that offers its buses by their device's name,
a pod a node whose block runs the pod firmware, and a pod a pod whose head
input a head feeds. The type of the port a connection feeds judges a
settled connection by its `join` and a source it does not take by its
`misjoin` (`ports.PortType`), where it has them. Of the host nodes, the one of the running host's package is the host the tool
acts as (`Graph.host`)."""

from __future__ import annotations

import re
import sys
import weakref
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks
from nxs import description as desc
from nxs import ports
from nxs.description import Description, PortDirection, PortType
from nxs.personality.description_pod import ADDRESS, FIRMWARE, NODE_ID
from nxs.description_connectors import members, pair
from nxs.suite.schema_base import DeclarationError, _parse_int, _require_keys
from nxs.suite.schema_types import host_ports, type_alternatives
from nxs.suite import release_key, subsystems
from nxs.suite.subsystems import Box

#: The rows the graph gives a pod behind an NXS Hub link, outside the pod's own:
#: the host address its pod door answers at and the one its camera door
#: answers at, which the link's source translates to the doors it straps.
ALIAS, DOOR = "alias", "door"
POD_GRAPH_ROWS = (ALIAS, DOOR)
_TOP_KEYS = {release_key.KEY, "suite", "nodes", "connections"}
_NODE_KEYS = {"type", "parameters"}
NODE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


@dataclass
class Node:
    """A declared node: its type, the description the type resolves to, its
    parameters as written, the served value of each row it declares by row
    name, and its identity pins (`address` an int, `serial` and `firmware`
    text, a camera's `required` a bool)."""

    name: str
    type: str
    description: Description
    parameters: dict = field(default_factory=dict)
    values: Dict[str, int] = field(default_factory=dict)
    pins: Dict[str, Any] = field(default_factory=dict)

    def port(self, name: str):
        """The node's port `name`, None for one its block does not offer."""
        return self.description.port(name)

    def is_pod(self) -> bool:
        """Whether the node is a pod the pod step converges: its block
        runs the pod firmware, whose build the `firmware` pin names. A
        pod's or a pod's node and a module's, whatever personality it is
        typed by; a click, a head, an NXS Hub and a host are none."""
        return FIRMWARE in self.description.pins

    def is_device(self) -> bool:
        """Whether the node is a Cyphal device the device step converges by
        its registers: its block takes a node-ID pin and runs no pod
        firmware. An ESC on the host's CAN bus is one."""
        return NODE_ID in self.description.pins and not self.is_pod()

    def socket(self) -> Optional[str]:
        """The node's click socket, its click bus: the click personalities
        connected into it run on the node, which the pod step converges. None
        for a block without one."""
        return self._typed(PortType.CLICK, PortDirection.BUS)

    def head_input(self) -> Optional[str]:
        """The node's head input, where a head it carries plugs in: a
        pod's, a pod's when a head feeds it. None for a block that carries
        no head, a head itself."""
        return self._typed(PortType.CSI_SENSOR, PortDirection.INPUT)

    def head_output(self) -> Optional[str]:
        """The node's head output, the camera chain a head or a pod feeds
        on: a camera's `csi.csi`, a pod's `ser.csi`. None for a block that feeds
        no head."""
        return self._typed(PortType.CSI_SENSOR, PortDirection.OUTPUT)

    def link_output(self) -> Optional[str]:
        """The node's gmsl output, the NXS Hub link it feeds as the link's
        source: a serializer's `gmsl`, a GMSL camera's. None for a block
        that feeds no link."""
        return self._typed(PortType.GMSL, PortDirection.OUTPUT)

    def _typed(self, port_type: int, direction: int) -> Optional[str]:
        return next((p.name for p in self.description.ports
                     if p.type == port_type and p.direction == direction), None)


#: One end of a connection: a node's name and its port's.
End = Tuple[str, str]
#: A connection of two connectors as the declaration writes it: the end it is keyed by, then the
#: end it lists.
Cable = Tuple[End, End]


@dataclass(frozen=True)
class Edge:
    """A connection from a source port to a port it feeds, with the
    attributes the solver settled on it (`description.solve`), by the attribute's
    name in its type's table. `cable` is the connection of two connectors it is
    a member connection of, None for a connection the declaration writes
    itself. An edge is the same edge whatever it solved and whichever line
    wrote it."""

    source: End
    target: End
    solved: Mapping[str, int] = field(default_factory=dict, compare=False, hash=False)
    cable: Optional[Cable] = field(default=None, compare=False, hash=False)

    @property
    def line(self) -> Tuple[End, End]:
        """The declaration's line that wrote the edge: its cable, else its own two ends."""
        return self.cable if self.cable is not None else (self.source, self.target)

    def in_cable_of(self, node: str) -> bool:
        """Whether a cable that joins one of `node`'s connectors wrote the edge."""
        return self.cable is not None and node in (self.cable[0][0], self.cable[1][0])


@dataclass
class Graph:
    """The declared nodes and their connections, in the file's order."""

    name: str = ""
    nodes: Dict[str, Node] = field(default_factory=dict)
    edges: List[Edge] = field(default_factory=list)
    #: Each subsystem line the loader expanded, in the declaration's order.
    boxes: Tuple[Box, ...] = ()

    @property
    def value_connections(self) -> List[Edge]:
        """The connections between value ports, in the declaration's order."""
        return [edge for edge in self.edges
                if (port := self.port_of(edge.source)) is not None and port.type == PortType.VALUE]

    def host(self) -> Optional[Node]:
        """The node the tool runs on, None for a rig another node owns, a
        hostless one. A host node offers its buses by their device's name, a
        host package's. Of the host nodes it is the one whose block answers
        that it runs here (`Description.here`). The first host node stands
        where none runs here, so a laptop reads another host's file.
        DeclarationError names two host nodes that both run here."""
        hosts = [n for n in self.nodes.values() if n.description.buses is not None]
        here = [n for n in hosts if n.description.here is not None and n.description.here(n)]
        if len(here) > 1:
            raise DeclarationError(
                f"nodes.{here[0].name} and nodes.{here[1].name}: both are this host, a "
                f"{here[0].type}, and the tool acts as one host node",
                [f"nodes.{here[1].name}.parameters.serial: <its own serial>",
                 f"drop nodes.{here[1].name}"])
        return here[0] if here else (hosts[0] if hosts else None)

    def port_of(self, end: Optional[End]):
        """The port an end names, None for no end, no node or no port."""
        node = self.nodes.get(end[0]) if end is not None else None
        return node.port(end[1]) if node is not None else None

    def source(self, node: str, port: str) -> Optional[End]:
        """The one source connected into an input, None when nothing feeds it."""
        return next((e.source for e in self.edges if e.target == (node, port)), None)

    def edge(self, source: End, target: End) -> Optional[Edge]:
        """The connection from `source` into `target`, None for none."""
        return next((e for e in self.edges if e.source == source and e.target == target), None)

    def sources(self, node: str, port: str) -> List[End]:
        """Every source connected into a port, in the declaration's order."""
        return [e.source for e in self.edges if e.target == (node, port)]

    def targets(self, node: str, port: str) -> List[End]:
        """The ports a source feeds, in the declaration's order."""
        return [e.target for e in self.edges if e.source == (node, port)]

    def cables(self) -> Dict[Cable, List[Edge]]:
        """Each connection of two connectors with its member connections, in
        the declaration's order."""
        out: Dict[Cable, List[Edge]] = {}
        for edge in self.edges:
            if edge.cable is not None:
                out.setdefault(edge.cable, []).append(edge)
        return out

    def pod_fed_by(self, node: str) -> Optional[str]:
        """The pod whose click socket `node` feeds, the one a click plugs
        into; None for a node that feeds no socket."""
        return next((e.target[0] for e in self.edges if e.source[0] == node
                     and e.target[0] in self.nodes and e.target[1] == self.nodes[e.target[0]].socket()),
                    None)


def acting_host(graph: Graph, where: str = "", acts: bool = False) -> Optional[Node]:
    """The host node an action on the rig runs as (`Graph.host`).
    DeclarationError, at `where`, for one typed as another host's package than
    the one running: a rig moves to this host by that one change. A host
    without a package reads a declaration of any host, since it compiles for
    the host it declares; it refuses an action that `acts` on the machine,
    which would run the declared host's entries on a host that has none. The host
    that runs is the host block that claims this machine (`blocks.claiming`), a
    fallback's being a host without a package."""
    node = graph.host()
    if node is None:
        return None
    running = blocks.claiming()
    if (running is None or getattr(running, "fallback", False)) and not acts:
        return node
    name = running.describe().identity.compatible if running is not None else None
    if node.type == name:
        return node
    place = f"{where}.nodes.{node.name}.type" if where else f"nodes.{node.name}.type"
    if name is None:
        raise DeclarationError(f"{place}: {node.type} is the package of another host, and no host package "
                               f"claims this machine", ["nxs install"])
    raise DeclarationError(f"{place}: {node.type} is the package of another host, and this host "
                           f"runs {name}", [f"nodes.{node.name}.type: {name}"])


def end_text(end: End) -> str:
    """An end as the declaration writes it, `<node>.<port>`."""
    return f"{end[0]}.{end[1]}"


def parse_end(text, where: str) -> End:
    """`node.port` as its two names; the node's name holds no dot."""
    if not isinstance(text, str) or "." not in text:
        raise DeclarationError(f"{where}: {text!r} names no port; a port is written <node>.<port>")
    node, port = text.split(".", 1)
    if not node or not port:
        raise DeclarationError(f"{where}: {text!r} names no port; a port is written <node>.<port>")
    return node, port


def parse_graph(raw: dict, where: str = "suite.yaml", lenient: bool = False) -> Graph:
    """The graph a declaration states, its shape and its laws held: every
    type resolves to a description, every parameter names a row or a pin
    and takes a value the row offers, every connection joins ports that
    meet, and an input takes one source unless its block says it takes many.
    `lenient` reads a draft the laws refuse, as the declaration model judges
    it while the writer steps toward a lawful one: a node or a value that does not
    parse is left out, and a connection keeps its edge where its ports
    disagree. Each subsystem line is replaced by its body first (`subsystems.expand`). The release key is
    read first (`release_key.read`), and a draft's read goes on past it."""
    if not lenient:
        release_key.read(raw, where)
    known = subsystems.named(raw)
    written, raw = raw, subsystems.expand(raw, known, where)
    _require_keys(raw, _TOP_KEYS, where)
    suite = raw.get("suite") or {}
    _require_keys(suite, {"name"}, f"{where}.suite")
    nodes_raw = raw.get("nodes")
    if not isinstance(nodes_raw, dict) or not nodes_raw:
        raise DeclarationError(f"{where}.nodes: a declaration names its nodes, at least one")
    connections = _connections_of(raw, where)
    connected = _connected_ports(connections)
    graph = Graph(name=str(suite.get("name", "")), boxes=subsystems.boxes(written, known))
    for name, spec in nodes_raw.items():
        _leniently(lenient, _add_node, graph, str(name), spec, connected.get(str(name), ()),
                   f"{where}.nodes.{name}", lenient)
    for key, targets in connections.items():
        _leniently(lenient, _parse_connection, graph, key, targets, f"{where}.connections.{key}", lenient)
    return graph


def _connections_of(raw: dict, where: str) -> dict:
    """The declaration's connections by source port, none where it writes none. DeclarationError
    where they are no mapping."""
    connections = raw.get("connections") or {}
    if not isinstance(connections, dict):
        raise DeclarationError(f"{where}.connections: expected a mapping of a source port to the "
                               f"ports it feeds")
    return connections


def _leniently(lenient: bool, parse, *args) -> None:
    """`parse(*args)`, its DeclarationError raised unless `lenient`, which leaves out what it refuses."""
    try:
        parse(*args)
    except DeclarationError:
        if not lenient:
            raise


def _add_node(graph: Graph, name: str, spec, connected, where: str, lenient: bool) -> None:
    """The declared node `name` into `graph` (`_parse_node`)."""
    graph.nodes[name] = _parse_node(name, spec, connected, where, lenient)


def _connected_ports(connections: Mapping) -> Dict[str, List[str]]:
    """The ports each node's connections name, by node: a block that offers
    ports by name (a host's buses) offers these."""
    out: Dict[str, List[str]] = {}
    for key, targets in connections.items():
        for text in [key, *(targets if isinstance(targets, list) else [])]:
            if isinstance(text, str) and "." in text:
                node, port = text.split(".", 1)
                out.setdefault(node, []).append(port)
    return out


def _parse_node(name: str, spec, connected, where: str, lenient: bool = False) -> Node:
    if not NODE_NAME.match(name):
        raise DeclarationError(f"{where}: {name!r} is no node name (letters, digits, '-' and '_', "
                               f"no dot)")
    _require_keys(spec, _NODE_KEYS, where)
    node_type = spec.get("type")
    if not isinstance(node_type, str) or not node_type.strip():
        raise DeclarationError(f"{where}.type: a node names its type: a host package, an NXS Hub's "
                               f"deserializer compatible, an NXS Pod or NXS Module, a cam or click personality",
                               ["nxs describe <type>"])
    node_type = node_type.strip()
    parameters = spec.get("parameters") or {}
    if not isinstance(parameters, dict):
        raise DeclarationError(f"{where}.parameters: expected a mapping of a parameter or a pin to its value")
    block = describe_type(node_type, f"{where}.type", parameters, connected).with_buses(connected)
    node = Node(name=name, type=node_type, description=block, parameters=dict(parameters))
    for key, value in parameters.items():
        try:
            _parse_parameter(node, str(key), value, f"{where}.parameters.{key}")
        except DeclarationError:
            if not lenient:
                raise
    return node


def describe_type(node_type: str, where: str, declared: Optional[Mapping] = None,
                  connected: Sequence[str] = ()) -> Description:
    """The description a node's type resolves to, its resolver asked with
    `declared`, the node's parameters as written. DeclarationError names the type
    where nothing installed is of it, with the ways on
    `schema_types.type_alternatives` names from the release kept here and
    the node's `connected` ports, or where its block does not build."""
    from nxs.install.release import kept_nodes

    try:
        return desc.of_type(node_type, declared)
    except desc.UnknownType:
        alternatives = type_alternatives(node_type, kept_nodes(), host_ports(connected))
        raise DeclarationError(f"{where}: {node_type!r} names no host package, NXS Hub, NXS Pod, NXS Module or "
                               f"personality installed here", alternatives) from None
    except desc.DescriptionError as exc:
        raise DeclarationError(f"{where}: {exc}", ["nxs personality check <directory>"]) from None


def _parse_parameter(node: Node, key: str, value, where: str) -> None:
    """One parameter: a pod's `alias` or `door`, an address the graph gives
    it and no row of its own, an identity pin the block takes, else a row
    of the block in its display form, a value the row offers."""
    from nxs.suite.options import BlockView, judge, nearest, static_options

    block = node.description
    if _parse_pin(node, key, value, where):
        return
    try:
        row = block.row(key)
    except KeyError:
        if not block.live:
            # The pod's parameters are its own, read from the pod: a declared one is
            # judged where the pod answers, and holds a number until then.
            node.values[key] = _parse_int(value, where)
            return
        # The alternatives are what a declaration sets: no read-only row, no run gate.
        settable = static_options(BlockView(block))
        names = [r.name for r in block.rows if settable[r.name].applicable] + list(block.pins)
        raise DeclarationError(f"{where}: {block.type} has no parameter or pin {key}",
                               [f"nodes.{node.name}.parameters.{name}" for name in names]
                               or ["drop the key"])
    view = BlockView(block)
    options = static_options(view)
    try:
        raw = desc.parse(row, value)
    except desc.DescriptionError as exc:
        raise DeclarationError(f"{where}: {exc}", nearest(row, options.get(key), row.default)) from None
    refusal = judge(view, options, key, raw)
    if refusal is not None:
        raise DeclarationError(f"{where}: {refusal}", nearest(row, options.get(key), raw))
    node.values[key] = raw


def _parse_pin(node: Node, key: str, value, where: str) -> bool:
    """A pod's `alias` or `door`, an address the graph gives it and no row of its own, or an
    identity pin the block takes, held among the node's pins; False for neither."""
    block = node.description
    if key in POD_GRAPH_ROWS and node.is_pod():
        node.pins[key] = _read_pin(ADDRESS, value, where, block)
        return True
    if key not in block.pins:
        return False
    node.pins[key] = _read_pin(key, value, where, block)
    return True


def _read_pin(key: str, value, where: str, block: Description) -> Any:
    """An identity pin as the graph holds it, read as the family that registers it reads it
    (`blocks.pin`). DeclarationError for a value it does not take, or a pin nobody registers."""
    reader = blocks.pin_reader(key)
    if reader is None:
        raise DeclarationError(f"{where}: {key} is no identity pin")
    try:
        return reader(value, where, block)
    except blocks.Refused as refused:
        raise DeclarationError(str(refused), refused.alternatives) from None


def _parse_connection(graph: Graph, key, targets, where: str, lenient: bool = False) -> None:
    source = parse_end(key, where)
    src_node, src_port = _port_of(graph, source, where)
    _check_source(source, src_port, targets, where)
    for i, text in enumerate(targets):
        target = parse_end(text, f"{where}[{i}]")
        if target == source:
            raise DeclarationError(f"{where}[{i}]: a port does not feed itself")
        dst_node, dst_port = _port_of(graph, target, f"{where}[{i}]")
        if PortType.CONNECTOR in (src_port.type, dst_port.type):
            _parse_cable(graph, (source, target), f"{where}[{i}]", lenient)
            continue
        edge = _edge(graph, source, target, f"{where}[{i}]", lenient)
        if edge is not None:
            graph.edges.append(edge)


def _check_source(source: End, src_port, targets, where: str) -> None:
    """Refuse a connection keyed by an input, listing no port, or listing several it cannot feed."""
    if src_port.direction == PortDirection.INPUT:
        raise DeclarationError(f"{where}: {end_text(source)} is an input, and a connection is keyed "
                               f"by the source port", [f"key the connection by the port that feeds "
                                                       f"{end_text(source)}"])
    if not isinstance(targets, list) or not targets:
        raise DeclarationError(f"{where}: expected a list of the ports {end_text(source)} feeds")
    if src_port.type == PortType.CONNECTOR and len(targets) > 1:
        raise DeclarationError(
            f"{where}: {end_text(source)} is a connector, which joins the one connector at its "
            f"cable's other end, and {len(targets)} are listed",
            [f"connections.{end_text(source)}: [{targets[0]}]"])
    if not _fans_out(src_port) and len(targets) > 1:
        raise DeclarationError(
            f"{where}: {end_text(source)} is a {desc.port_type_word(src_port.type)} output, which "
            f"feeds one port, and {len(targets)} are listed",
            [f"connections.{end_text(source)}: [{targets[0]}]"])


def _parse_cable(graph: Graph, line: Tuple[End, End], where: str, lenient: bool) -> None:
    """A connection with a connector at one end at least, keyed by either
    end: two connectors join by their members (`description_connectors.pair`), each
    pair a connection from the member that feeds, the output or the bus port,
    which the solver settles as any other. A connector takes one cable, and a connector and a port of
    another type do not join."""
    plain = next((end for end in line if graph.port_of(end).type != PortType.CONNECTOR), None)
    if plain is not None:
        _parse_plain_end(graph, line, plain, where, lenient)
        return
    for end in line:
        joined = next((cable for cable in graph.cables() if end in cable), None)
        if joined is not None:
            raise DeclarationError(
                f"{where}: {end_text(end)} is a connector, which takes one cable, and "
                f"connections.{end_text(joined[0])}: [{end_text(joined[1])}] joins it already",
                [drop_line(line), drop_line(joined)])
    a, b = graph.nodes[line[0][0]], graph.nodes[line[1][0]]
    pairs, findings = pair(a.description, line[0][1], b.description, line[1][1], a.name, b.name)
    if findings:
        raise DeclarationError(f"{where}: {end_text(line[0])} does not join {end_text(line[1])}: "
                               f"{'; '.join(findings)}",
                               list(dict.fromkeys((f"nxs describe {a.type}", f"nxs describe {b.type}"))))
    edges = []
    for a_member, b_member in pairs:
        one, other = (a.name, a_member), (b.name, b_member)
        source, target = (one, other) if a.port(a_member).direction != PortDirection.INPUT else (other, one)
        edges.append(_edge(graph, source, target, where, lenient, line))
    graph.edges.extend(edge for edge in edges if edge is not None)


def _parse_plain_end(graph: Graph, line: Tuple[End, End], plain: End, where: str, lenient: bool) -> None:
    """A connector joined to `plain`, a port of another type: refused unless `_member_joint` takes it. The refusal
    names the members it may join, or where none takes it the port of the same node that does."""
    connector = line[1] if plain == line[0] else line[0]
    node = graph.nodes[connector[0]]
    if _member_joint(graph, connector, plain, where, lenient):
        return
    joins = _member_lines(graph, connector, plain)
    other = graph.nodes[plain[0]]
    elsewhere = [] if joins else _alternatives(other, plain[1], node, connector[1])
    if elsewhere:
        word = desc.port_type_word(graph.port_of(plain).type)
        raise DeclarationError(f"{where}: {end_text(connector)} is a connector, and none of its members takes "
                               f"{end_text(plain)}, a {word}", elsewhere)
    carried = [end_text((node.name, m.name)) for m in members(node.description, connector[1])]
    raise DeclarationError(
        f"{where}: {end_text(connector)} is a connector and {end_text(plain)} is none: a "
        f"connector joins a connector, and {end_text(plain)} joins one of its members, "
        f"{', '.join(carried) or 'none'}", joins or carried)


def _member_joint(graph: Graph, connector: End, plain: End, where: str, lenient: bool) -> bool:
    """A connector's member joined to `plain` that `plain`'s type refuses by its `misjoin`:
    refused with the law's text, or, `lenient`, that member's edge into it. False for no such member."""
    node = graph.nodes[connector[0]]
    for member in members(node.description, connector[1]):
        refusal = _misjoin(graph, (node.name, member.name), plain, (connector, plain))
        if refusal is None:
            continue
        if not lenient:
            raise DeclarationError(f"{where}: {refusal[0]}", refusal[1])
        edge = _edge(graph, (node.name, member.name), plain, where, lenient)
        if edge is not None:
            graph.edges.append(edge)
        return True
    return False


def _misjoin(graph: Graph, source: End, target: End, line: Tuple[End, End]) -> Optional[Tuple[str, List[str]]]:
    """The refusal of `target`'s type's `misjoin` of a source of a type it does not take, None
    where the types meet."""
    if desc.feeds(graph.port_of(source).type, graph.port_of(target).type):
        return None
    return _refusal(graph, "misjoin", source, target, {}, line)


def _refusal(graph: Graph, law: str, source: End, target: End, solved: Mapping[str, int],
             line: Tuple[End, End]) -> Optional[Tuple[str, List[str]]]:
    """The refusal of the law `law` of `target`'s type (`ports.PortType.join`, `misjoin`), its
    text and its alternatives; None where the type has no such law or it holds."""
    ends = [ports.JointEnd(end[0], end[1], graph.port_of(end).type, graph.port_of(end).direction,
                           graph.nodes[end[0]].values) for end in (source, target)]
    judge = getattr(ports.find(ends[1].type), law, None)
    found = judge(ports.Joint(ends[0], ends[1], solved, line, graph)) if judge is not None else None
    if found is None or isinstance(found, str):
        return None if found is None else (found, [])
    return found[0], list(found[1])


def _edge(graph: Graph, source: End, target: End, where: str, lenient: bool,
          cable: Optional[Cable] = None) -> Optional[Edge]:
    """The connection from `source` into `target`, of the line `cable` where a cable writes it, with the solved
    attributes, refused by `_judge` unless `lenient` and by `_check_twice`, `_check_taken` and `_check_ends`.
    None for a cable's member whose input a line of its own already takes (`_drives`)."""
    src_node, dst_node = graph.nodes[source[0]], graph.nodes[target[0]]
    src_port, dst_port = src_node.port(source[1]), dst_node.port(target[1])
    solved, findings = desc.solve(src_node.description, source[1], dst_node.description, target[1],
                                  src_node.values, dst_node.values,
                                  a_name=src_node.name, b_name=dst_node.name)
    if not lenient:
        _judge(graph, (source, target), solved, findings, cable or (source, target), where)
    edge = Edge(source, target, solved, cable)
    _check_twice(graph, edge, where)
    if not _check_taken(graph, edge, src_port, dst_port, where):
        return None
    _check_ends(graph, edge, where)
    return edge


def _judge(graph: Graph, joint: Tuple[End, End], solved: Mapping[str, int], findings: List[str],
           line: Tuple[End, End], where: str) -> None:
    """Refuse the joint `joint`, a source and a target: by the target type's `misjoin`, then
    by the solver's findings, then by the type's `join` where the joint settled (`_settled`)."""
    source, target = joint
    refusal = _misjoin(graph, source, target, line)
    if refusal is None and findings:
        src_node, dst_node = graph.nodes[source[0]], graph.nodes[target[0]]
        raise DeclarationError(f"{where}: {end_text(source)} does not feed "
                               f"{end_text(target)}: {'; '.join(findings)}",
                               _alternatives(src_node, source[1], dst_node, target[1]))
    if refusal is None and _settled(graph, target, solved):
        refusal = _refusal(graph, "join", source, target, solved, line)
    if refusal is not None:
        raise DeclarationError(f"{where}: {refusal[0]}", refusal[1])


def _settled(graph: Graph, target: End, solved: Mapping[str, int]) -> bool:
    """Whether every attribute the type of `target`'s port declares is solved: an attribute
    one end does not state settles to nothing, and draws no finding unless it is a limit
    the source states (`description.unstated`)."""
    port_type = ports.find(graph.port_of(target).type)
    return port_type is not None and all(attribute.name in solved for attribute in port_type.attributes)


def _check_twice(graph: Graph, edge: Edge, where: str) -> None:
    """Refuse a line written twice, by one list or by a member line beside its cable."""
    source, target = edge.source, edge.target
    if edge in graph.edges:
        held = graph.edges[graph.edges.index(edge)]
        carried = held.cable or edge.cable
        if carried is None:
            raise DeclarationError(f"{where}: {end_text(target)} is listed twice")
        # A member line beside the cable that carries the same line.
        raise DeclarationError(
            f"{where}: connections.{end_text(carried[0])}: [{end_text(carried[1])}] carries "
            f"{end_text(source)} into {end_text(target)}, and connections.{end_text(source)}: "
            f"[{end_text(target)}] writes the same line", [drop_line((source, target))])


def _check_taken(graph: Graph, edge: Edge, src_port, dst_port, where: str) -> bool:
    """Refuse an input another source feeds, but one its block's description says takes many
    (`Description.collects`), and a second port an output that does not fan out feeds. A line of its
    own that `_drives` a cable's member input takes it from the member: False for the member, which
    then stands behind the line, and the member's edge leaves the graph where the line comes second."""
    target = edge.target
    collects = target[1] in graph.nodes[target[0]].description.collects
    if dst_port.direction == PortDirection.INPUT and not collects and not _input_taken(graph, edge, where):
        return False
    _check_fan_out(graph, edge, src_port, where)
    return True


def _input_taken(graph: Graph, edge: Edge, where: str) -> bool:
    """Whether `edge` takes the input it feeds: False for a cable's member that a line of its own already
    drives (`_drives`), which stands behind the line; a line that comes second takes the input from its
    member, whose edge leaves the graph. DeclarationError where another source feeds it."""
    taken = next((e for e in graph.edges if e.target == edge.target), None)
    if taken is not None and _drives(graph, taken, edge):
        return False
    if taken is not None and _drives(graph, edge, taken):
        graph.edges.remove(taken)
        taken = None
    if taken is not None:
        raise DeclarationError(
            f"{where}: {end_text(edge.target)} is an input and takes one source, and "
            f"{end_text(taken.source)} already feeds it",
            [drop_line(edge.line), drop_line(taken.line)])
    return True


def _check_fan_out(graph: Graph, edge: Edge, src_port, where: str) -> None:
    """Refuse a second port an output that does not fan out feeds."""
    fed = next((e for e in graph.edges if e.source == edge.source), None)
    if fed is not None and not _fans_out(src_port):
        raise DeclarationError(
            f"{where}: {end_text(edge.source)} is a {desc.port_type_word(src_port.type)} output, which "
            f"feeds one port, and it feeds {end_text(fed.target)} already",
            [drop_line(edge.line), drop_line(fed.line)])


def _drives(graph: Graph, line: Edge, member: Edge) -> bool:
    """Whether `line`, a line of its own, names what drives the gpio input a cable's `member` feeds: its
    source is a node the member's source runs (`OwnerBlock.runs`), which drives its own line of the
    cable with that node's pulse."""
    if line.cable is not None or member.cable is None or graph.port_of(member.target).type != PortType.GPIO:
        return False
    runs = getattr(blocks.find(graph.nodes[member.source[0]].type), "runs", None)
    return callable(runs) and bool(runs(graph.nodes[line.source[0]].type))


def _check_ends(graph: Graph, edge: Edge, where: str) -> None:
    """Refuse a bus port that is the target of one connection and the source of another, naming both."""
    both = [(a, b) for e in graph.edges for a, b in ((edge, e), (e, edge))
            if a.target == b.source and graph.port_of(a.target).direction == PortDirection.BUS]
    for into, out in both[:1]:
        named = [f"connections.{end_text(e.line[0])}: [{end_text(e.line[1])}]" for e in (into, out)]
        raise DeclarationError(f"{where}: {end_text(out.source)} is a bus port, which takes the role of one end of a "
                               f"connection, and {named[0]} connects it as a target and {named[1]} as a source",
                               [drop_line(into.line), drop_line(out.line)])


def _fans_out(port) -> bool:
    """Whether a source feeds several ports: a bus port, or an output of a type that fans out."""
    registered = ports.find(port.type)
    return port.direction == PortDirection.BUS or (registered is not None and registered.fans_out)


def drop_line(line: Tuple[End, End]) -> str:
    """The edit that drops a line of the declaration's connections."""
    return f"drop {end_text(line[1])} from connections.{end_text(line[0])}"


def _member_lines(graph: Graph, connector: End, plain: End) -> List[str]:
    """The connections that join a port of another type to a connector's
    members where it meets them, each keyed by the end that feeds."""
    node, other = graph.nodes[connector[0]], graph.nodes[plain[0]]
    out = []
    for member in members(node.description, connector[1]):
        end = (node.name, member.name)
        if not desc.connect(node.description, member.name, other.description, plain[1]):
            out.append(f"connections.{end_text(end)}: [{end_text(plain)}]")
        elif not desc.connect(other.description, plain[1], node.description, member.name):
            out.append(f"connections.{end_text(plain)}: [{end_text(end)}]")
    return out


def _alternatives(a: Node, a_port: str, b: Node, b_port: str) -> List[str]:
    """What makes a refused connection lawful: for a value source, the
    target's value inputs of its unit (`_value_alternatives`), else
    `_connection_alternatives`."""
    source = a.port(a_port)
    if source is not None and source.type == PortType.VALUE:
        return _value_alternatives(a, a_port, b)
    return _connection_alternatives(a, a_port, b, b_port)


def _value_alternatives(a: Node, a_port: str, b: Node) -> List[str]:
    """The value inputs of `b` whose unit text is the one `a_port` of `a` states."""
    unit = desc.value_unit(a.description, a_port)
    return [f"connections.{a.name}.{a_port}: [{b.name}.{p.name}]" for p in b.description.ports
            if p.type == PortType.VALUE and p.direction == PortDirection.INPUT
            and desc.value_unit(b.description, p.name) == unit]


def _connection_alternatives(a: Node, a_port: str, b: Node, b_port: str) -> List[str]:
    """What makes a refused connection lawful: for a target that states no
    row for a limit the source states (`description.unstated`), the command
    that prints the target's rows; else its attributes' pins moved
    (`_pin_moves`), else, for a port of another type, the ports of the
    target that take the source (`_fed_inputs`)."""
    source, target = a.port(a_port), b.port(b_port)
    if source is None or target is None:
        return []
    if desc.unstated(a.description, a_port, b.description, b_port):
        return [f"nxs describe {b.type}"]
    return _pin_moves(a, a_port, b, b_port) or _fed_inputs(a, a_port, b, source.type)


def _pin_moves(a: Node, a_port: str, b: Node, b_port: str) -> List[str]:
    """The moves of the pins of each attribute both ports state (`_attribute_moves`)."""
    b_rows = b.description.attributes(b_port)
    out: List[str] = []
    for attribute, row_a in a.description.attributes(a_port).items():
        row_b = b_rows.get(attribute)
        if row_b is not None:
            out.extend(_attribute_moves(a, row_a, b, row_b))
    return out


def _attribute_moves(a: Node, row_a, b: Node, row_b) -> List[str]:
    """For an attribute the solver does not settle (`description.solve`):
    each of two disagreeing pins moved to the other's, else a pin the other
    end does not take moved to the largest value both take."""
    pin_a, pin_b = a.values.get(row_a.name), b.values.get(row_b.name)
    if pin_a is not None and pin_b is not None and int(pin_a) != int(pin_b):
        return [f"nodes.{node.name}.parameters.{row.name}: {desc.display(row, pin)}"
                for node, row, pin in ((a, row_a, pin_b), (b, row_b, pin_a)) if desc.takes(row, pin)]
    common = desc.largest_common(row_a, row_b)
    ends = ((a, row_a, pin_a, row_b), (b, row_b, pin_b, row_a)) if common is not None else ()
    return [f"nodes.{node.name}.parameters.{row.name}: {desc.display(row, common)}"
            for node, row, pin, other in ends if pin is not None and not desc.takes(other, pin)]


def _fed_inputs(a: Node, a_port: str, b: Node, source_type: int) -> List[str]:
    """The inputs of `b` whose type an output of `source_type` feeds (`ports.fed`)."""
    fed = ports.fed(source_type)
    return [f"connections.{a.name}.{a_port}: [{b.name}.{p.name}]" for p in b.description.ports
            if p.type in fed and p.direction != PortDirection.OUTPUT]


def _port_of(graph: Graph, end: End, where: str):
    node = graph.nodes.get(end[0])
    if node is None:
        raise DeclarationError(f"{where}: no node named {end[0]!r}",
                               [f"{name}" for name in sorted(graph.nodes)])
    port = node.port(end[1])
    if port is None and ports.settled_by_solver(end[1]):
        raise DeclarationError(f"{where}: {end_text(end)} is a value the solver settles, and no connection takes it")
    if port is None:
        buses = [f"{node.name}.<bus>: a bus by its device's name (i2c-<N>, can<N>, tty<name>)"]
        raise DeclarationError(f"{where}: {node.type} has no port {end[1]}", [f"{node.name}.{p.name}" for p in
                               node.description.ports] + (buses if node.description.buses is not None else []))
    return node, port


#: The clients a named change's note was printed for: one note per command, whatever it sets.
_NOTED: "weakref.WeakSet" = weakref.WeakSet()


def note_named_change(args, client) -> None:
    """The note once on standard error where a hand change over `client`
    names a declared pod (`args.pod`, which `personality.flagged_pod.with_pod` sets);
    a flag-addressed change has its note from `warn_if_suite_managed`."""
    if getattr(args, "pod", None) and client not in _NOTED:
        _NOTED.add(client)
        print(suite_managed_note(args.pod), file=sys.stderr)


def suite_managed_note(name: str) -> str:
    """The note a change on a declared pod gets: `compose` undoes it."""
    return (f"note: NXS Pod '{name}' is suite-managed — this change reverts on `nxs compose`; "
            f"keep it with `nxs generate --freeze`")


__all__ = ["ALIAS", "Cable", "DOOR", "Edge", "End", "Graph", "Node", "POD_GRAPH_ROWS", "describe_type", "drop_line",
           "end_text", "note_named_change", "parse_end", "parse_graph", "suite_managed_note"]
