# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs describe --graph <suite.yaml> [--images <dir>]`: the declared graph
as a D2 drawing. One shape per node with its ports and its parameters as written,
an input that takes many sources said so, one edge per connection from the port that feeds with the attributes the
solver settles on it (`description.solve`), a value's edge in a class of its own,
one edge per cable with the member pairs it carries (`Graph.cables`), and
the chain behind each host connector in a group of its own, and each
subsystem line's inner nodes in a container of their own. With the
composed graph images of the host's ports, each connection of an image's
GRAPH_CONNECTIONS record is an edge too, between the nodes its blocks are, a
copied value dotted blue and a law thin grey (`connections_of`), and the NXS Hub's
output to the host carries the virtual channel the solver settled for
each link's stream (`connection_notes`). The drawing holds what the declaration
and the images hold and nothing else."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from nxs._generated_constants import NxsMap
from nxs.description import direction_word, display, port_type_word, unit_of, physical_ports
from nxs.personality.pins import is_camera
from nxs.description_connectors import connector_of
from nxs.records import connections as rr
from nxs.suite.nodes import Edge, Graph, Node

PortDirection = NxsMap.PortDirection
PortType = NxsMap.PortType

#: The drawing's head: the layout and the classes the locked rig drawing uses.
HEAD = """vars: {
  d2-config: {
    layout-engine: elk
    theme-id: 0
  }
}

direction: down

classes: {
  owner: {style: {fill: "#d9efd9"; stroke: "#2f7d3a"; stroke-width: 2; font-size: 14}}
  block: {style: {fill: "#e3ecf7"; stroke: "#3b5f8a"; stroke-width: 2; font-size: 14}}
  source: {style: {fill: "#fff0c2"; stroke: "#b07a00"; stroke-width: 2; font-size: 14}}
  group: {style: {fill: "#fafafa"; stroke: "#999999"; font-size: 18}}
  video: {style: {stroke: "#3b5f8a"; stroke-width: 2}}
  control: {style: {stroke: "#2f7d3a"; stroke-width: 2; stroke-dash: 4}}
  records: {style: {stroke: "#b07a00"; stroke-width: 2}}
  value: {style: {stroke: "#1f6fd1"; stroke-width: 2; stroke-dash: 2}}
  law: {style: {stroke: "#999999"; stroke-width: 1}}
}
"""
#: The legend, with the declaration's name in it.
LEGEND = ("The declared graph of {name}: every node with its ports and its parameters as written, "
          "every connection one line, from the port that feeds\\n"
          "green: the host, the owner of its buses · blue: a block · amber: a source, a block whose every "
          "connection feeds\\n"
          "solid blue: video over csi and gmsl · dashed green: a control bus · amber: records over "
          "a mikroBUS socket · dotted blue: a value one block copies into another")
#: The legend of a drawing that carries the images' value connections.
CONNECTIONS_LEGEND = ("The declared graph of {name} and the value connections its graph images stage: every "
                      "node with its ports and its parameters as written, every declared connection and every "
                      "staged value connection one line, from the port that feeds\\n"
                      "green: the host, the owner of its buses and the executor · blue: a block · amber: a "
                      "source, a block whose every connection feeds\\n"
                      "solid blue: video over csi and gmsl · dashed green: a control bus · amber: records "
                      "over a mikroBUS socket\\n"
                      "dotted blue: a value the executor copies · thin grey: a law a block's code read while "
                      "the image composed · vc: the virtual channel the solver settled for each link's stream")
#: The legend's line of a drawing with a cable, a connection of two connectors.
CABLE_LEGEND = ("\\na cable: one line between the blocks of its two connectors, each member pair it carries "
                "on it from the member that feeds, an arrowhead at each block a pair feeds")
#: A connection's edge class by its kind.
CONNECTION_CLASSES = {rr.ConnectionKind.VALUE: "value", rr.ConnectionKind.LAW: "law"}
#: One drawn connection: the producing node and port, the consuming node and port, the class.
Drawn = Tuple[str, str, str, str, str]
#: What the composed images solved on a connection, as the drawing writes it on its edge, by
#: the connection's ends: (producing node, port, consuming node, port).
Notes = Mapping[Tuple[str, str, str, str], str]
#: What a port's label adds to an input that takes many sources (`Description.collects`).
MANY = " of many sources"
#: Edge classes by the type of the port that feeds.
EDGE_CLASSES = {PortType.CSI: "video", PortType.GMSL: "video", PortType.CSI_SENSOR: "video",
                PortType.CLICK: "records", PortType.VALUE: "value"}


def render(graph: Graph, connections: Optional[Sequence[Drawn]] = None, notes: Optional[Notes] = None) -> str:
    """The D2 source of `graph`, with each of `connections` an edge
    (`connections_of`) and what the images solved on a connection in `notes` on
    its edge (`connection_notes`); without them the declaration alone."""
    host = graph.host()
    groups = _groups(graph, host)
    grouped: Set[str] = {name for members in groups.values() for name in members}
    boxed = {name: box for box in graph.boxes for name in box.nodes if name not in grouped}
    path = _paths(groups, boxed)
    cables = graph.cables()
    out = [HEAD, f'legend: "{_legend(graph, connections, cables)}" {{',
           '  near: top-center', '  style: {fill: "#ffffff"; stroke: "#3b5f8a"; stroke-width: 2; font-size: 16}',
           '}', '']
    out += _shapes(graph, host, groups, grouped, boxed)
    out += _edges(graph, path, cables, connections, notes)
    return "\n".join(out) + "\n"


def _paths(groups: Mapping[str, List[str]], boxed: Mapping[str, Any]) -> Dict[str, str]:
    """The D2 path of each node a group or a subsystem's container holds, by its name."""
    path = {name: f"{_group_key(group)}.{_ident(name)}" for group, members in groups.items() for name in members}
    path.update({name: f"{_box_key(box.name)}.{_ident(name)}" for name, box in boxed.items()})

    return path


def _legend(graph: Graph, connections: Optional[Sequence[Drawn]], cables: Mapping[Any, Any]) -> str:
    """The legend's text: the one of a drawing with the images' connections where it has them, the cable's
    line after it where the graph has a cable."""
    legend = (CONNECTIONS_LEGEND if connections is not None else LEGEND).format(name=graph.name or "the declaration")

    return legend + CABLE_LEGEND if cables else legend


def _shapes(graph: Graph, host: Optional[Node], groups: Mapping[str, List[str]], grouped: Set[str],
            boxed: Mapping[str, Any]) -> List[str]:
    """The lines of every node's shape: each node no group or container holds, each subsystem's container,
    then each host connector's group."""
    out = []
    for node in graph.nodes.values():
        if node.name not in grouped and node.name not in boxed:
            out.append(f'{_ident(node.name)}: "{_label(node, host)}" {{class: {_node_class(node, host)}}}')
    for box in graph.boxes:
        out += _box(graph, host, box, [name for name in box.nodes if name in boxed])
    for group, members in groups.items():
        out += _group_lines(graph, host, group, members)
    out.append('')

    return out


def _group_lines(graph: Graph, host: Optional[Node], group: str, members: List[str]) -> List[str]:
    """The lines of the group of the chain behind the host connector `group`."""
    out = ['', f'{_group_key(group)}: "Port {group} · {_group_caption(graph, members)}" {{', '  class: group',
           '  direction: right']
    for name in members:
        node = graph.nodes[name]
        out.append(f'  {_ident(name)}: "{_label(node, host)}" {{class: {_node_class(node, host)}}}')
    out.append('}')

    return out


def _edges(graph: Graph, path: Mapping[str, str], cables: Mapping[Any, Sequence[Edge]],
           connections: Optional[Sequence[Drawn]], notes: Optional[Notes]) -> List[str]:
    """The lines of every edge: each declaration's connection an image's connection does not draw, each cable
    once, then each of `connections`."""
    drawn = {(r[0], r[1], r[2], r[3]) for r in connections or ()}
    out = _declared_edges(graph, path, cables, drawn, notes or {})
    out += [_edge(path, (producer, out_port), (consumer, in_port), cls)
            for producer, out_port, consumer, in_port, cls in connections or ()]

    return out


def _declared_edges(graph: Graph, path: Mapping[str, str], cables: Mapping[Any, Sequence[Edge]],
                    drawn: Set[Tuple[str, str, str, str]], notes: Notes) -> List[str]:
    """The lines of the declaration's connections: a cable's edge at its first member, a connection
    `drawn` draws left out."""
    out = []
    for edge in graph.edges:
        if edge.cable is not None:
            if edge is cables[edge.cable][0]:
                out.append(_cable(path, graph, cables[edge.cable], notes))
            continue
        if (*edge.source, *edge.target) in drawn:
            continue
        out.append(_edge(path, edge.source, edge.target, _edge_class(graph, edge), _settled(graph, edge, notes)))

    return out


def _edge(path: Mapping[str, str], source, target, cls: str, solved: str = "") -> str:
    """One edge line, from the port that feeds to the port it feeds, with
    the attributes the solver settled on it after the ports."""
    head = path.get(source[0], _ident(source[0]))
    tail = path.get(target[0], _ident(target[0]))
    return f'{head} -> {tail}: "{source[1]} → {target[1]}{solved}" {{class: {cls}}}'


def _cable(path: Mapping[str, str], graph: Graph, edges: Sequence[Edge], notes: Notes) -> str:
    """One edge line for a cable, between the nodes of its two connectors,
    its member connections (`edges`) on its label, one line each from the
    member that feeds with what was settled on it. It runs the way its
    first member connection runs, its class that connection's, with an
    arrowhead back where another member feeds the other way."""
    first = edges[0]
    head = path.get(first.source[0], _ident(first.source[0]))
    tail = path.get(first.target[0], _ident(first.target[0]))
    arrow = "<->" if any(edge.source[0] != first.source[0] for edge in edges) else "->"
    pairs = "\\n".join(f"{edge.source[1]} → {edge.target[1]}{_settled(graph, edge, notes)}" for edge in edges)
    return f'{head} {arrow} {tail}: "{pairs}" {{class: {_edge_class(graph, first)}}}'


def _settled(graph: Graph, edge: Edge, notes: Notes) -> str:
    """What a connection's label carries after its ports: the attributes
    the solver settles on it, then what the images solved on it (`notes`)."""
    note = notes.get((*edge.source, *edge.target))
    return _solved(graph, edge) + (f" · {note}" if note else "")


def _solved(graph: Graph, edge: Edge) -> str:
    """The attributes the solver settles on a connection (`description.solve`), as
    the label shows them after the ports: ` · lanes 2 · rate 1200 Mbps`."""
    a = graph.nodes.get(edge.source[0])
    if a is None:
        return ""
    solved = edge.solved
    params = a.description.attributes(edge.source[1])
    prefix = a.description.attribute_prefix(edge.source[1])
    shown = []
    for attribute, raw in solved.items():
        param = params[attribute]
        unit = unit_of(param)
        # The label names the attribute as the parameter does, its unit after the value.
        shown.append(f" · {param.name[len(prefix):]} {display(param, raw)}{' ' + unit if unit else ''}")
    return "".join(shown)


def connections_of(rig, images: Mapping[str, bytes]) -> List[Drawn]:
    """Each connection of the graph image in `images` of each root the host
    owns (`_host_roots`), in the roots' order then the record's, between the
    nodes its blocks are: the host, the root's NXS Hub, and each link row's
    source, pod and camera nodes. A connection of a block the declaration
    names no node for is left out."""
    from nxs.image_program import load
    from nxs.records.graph import read_records

    out: List[Drawn] = []
    for root in _host_roots(rig):
        if root.name not in images:
            continue
        records = read_records({int(t): bytes(p) for t, p in load(images[root.name]).trailer})
        # Each block is named by its node in the declaration.
        nodes = {b.block: b.name for b in records.blocks}
        for connection in records.connections:
            producer, consumer = nodes.get(connection.producer), nodes.get(connection.consumer)
            if producer and consumer:
                out.append((producer, connection.producer_port, consumer, connection.consumer_port,
                            CONNECTION_CLASSES[connection.kind]))
    return out


def connection_notes(rig, images: Mapping[str, bytes]) -> Dict[Tuple[str, str, str, str], str]:
    """The virtual channel each camera link's stream rides on the NXS Hub's
    output into the host, as the root composed (`roots.compose`) settles it at
    the host's connector, written on each connection from that NXS Hub into
    the connector: `vc A 1, B 0`. A root with no image in `images` or with
    no NXS Hub, or a link whose stream the connector does not take, has none.
    `blocks.Refused` names a root that does not compose."""
    out: Dict[Tuple[str, str, str, str], str] = {}
    for root in _host_roots(rig):
        if root.name not in images:
            continue
        nxs_hub, note = _vc_note(rig, root)
        if not note:
            continue
        for edge in rig.graph.edges:
            if (edge.source[0], edge.target[0]) == (nxs_hub, root.owner) and root.name in (
                    edge.target[1], connector_of(rig.graph.nodes[root.owner].description, edge.target[1])):
                out[(*edge.source, *edge.target)] = note
    return out


def _vc_note(rig, root) -> Tuple[Optional[str], str]:
    """`(the root's NXS Hub, its note)`: the virtual channel the composed root
    settles at the owner's connector member the NXS Hub feeds, for each
    composed camera link by its letter; `(None, "")` on a root with no NXS Hub."""
    from nxs import roots
    from nxs.camera import settled
    from nxs.camera.port import PortView

    composed = roots.compose(rig.graph, root)
    port = PortView.of(composed.view)
    if port.nxs_hub is None:
        return None, ""
    nxs_hub = port.nxs_hub.node
    _owner, member = composed.tree[nxs_hub]
    at = composed.attributes.get(root.owner, {}).get(member, {})
    cameras = [link.name for link in port.links if not link.left_out and link.camera is not None]
    shown = [f"{letter} {at[f'{settled.STREAM_VC}{k}']}" for k, letter in enumerate(cameras)
             if f"{settled.STREAM_VC}{k}" in at]
    return nxs_hub, ("vc " + ", ".join(shown) if shown else "")


def _host_roots(rig) -> List[Any]:
    """The roots of `rig` the declaration's host owns, in the declaration's order; none without a host."""
    host = rig.graph.host()
    return [root for root in rig.roots if host is not None and root.owner == host.name]


def images_in(rig, directory: str) -> Dict[str, bytes]:
    """The graph image of each root the host owns in `directory`,
    `<root>.nxs`, by the root's name; a root without one is left out."""
    import os

    out = {}
    for root in _host_roots(rig):
        path = os.path.join(directory, f"{root.name}.nxs")
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                out[root.name] = fh.read()
    return out


def _groups(graph: Graph, host: Optional[Node]) -> Dict[str, List[str]]:
    """{host connector: the nodes of the chain that feeds it}, each chain
    gathered upstream from the connector's inputs through the connections,
    the host itself left out. A connector is a port of type `CONNECTOR`,
    whose inputs are its members, or an input of the host's own. Nodes in
    no chain stay at the top level."""
    groups: Dict[str, List[str]] = {}
    if host is None:
        return groups
    for port in physical_ports(host.description.ports):
        if port.direction != PortDirection.INPUT:
            continue
        connector = connector_of(host.description, port.name) or port.name
        members: List[str] = groups.get(connector, [])
        pending = [end[0] for end in graph.sources(host.name, port.name)]
        while pending:
            name = pending.pop(0)
            if name == host.name or name in members or name not in graph.nodes:
                continue
            members.append(name)
            node = graph.nodes[name]
            for p in physical_ports(node.description.ports):
                pending += [end[0] for end in graph.sources(name, p.name)]
        if members:
            groups[connector] = members
    return groups


def _group_caption(graph: Graph, members: List[str]) -> str:
    """How many cameras and Clicks the chain carries, and its blocks."""
    cameras = sum(1 for name in members if is_camera(graph.nodes[name].description.ports))
    clicks = sum(1 for name in members if _feeds_only(graph.nodes[name], PortType.CLICK))
    parts = [f"{cameras} camera{'s' if cameras != 1 else ''}"]
    if clicks:
        parts.append(f"{clicks} click{'s' if clicks != 1 else ''}")
    parts.append(f"{len(members)} blocks")
    return " · ".join(parts)


def _feeds_only(node: Node, port_type: int) -> bool:
    """A source of one physical port: every line an output, one of them of `port_type`."""
    ports = _lines(node)
    return bool(ports) and all(p.direction == PortDirection.OUTPUT for p in ports) \
        and any(p.type == port_type for p in ports)


def _lines(node: Node) -> list:
    """A node's physical ports but its connectors, whose members are the lines they carry."""
    return [p for p in physical_ports(node.description.ports) if p.type != PortType.CONNECTOR]


def _label(node: Node, host: Optional[Node]) -> str:
    """The node's name and type, its ports with their type and their
    direction, an input that takes many sources said so (`MANY`), and its
    parameters as the declaration writes them."""
    lines = [f"{node.name} · {node.type}" + (" · the host" if host is not None and node is host else "")]
    ports = " · ".join(f"{p.name} ({port_type_word(p.type)}, {direction_word(p.direction)}"
                       f"{MANY if p.name in node.description.collects else ''})" for p in node.description.ports)
    if ports:
        lines.append(f"ports: {ports}")
    params = " · ".join(f"{key} = {_shown(key, value)}" for key, value in node.parameters.items()
                        if key not in ("serial",))
    if params:
        lines.append(f"parameters: {params}")
    return "\\n".join(_escape(line) for line in lines)


#: The parameters that hold an I²C address, which the drawing writes in hex as the file does.
_ADDRESSES = ("address", "alias", "door")


def _shown(key: str, value) -> str:
    """A parameter's value as the declaration writes it: an address in hex."""
    if key in _ADDRESSES and isinstance(value, int) and not isinstance(value, bool):
        return f"{value:#04x}"
    return str(value)


def _node_class(node: Node, host: Optional[Node]) -> str:
    if host is not None and node is host:
        return "owner"
    ports = _lines(node)
    if ports and all(p.direction == PortDirection.OUTPUT for p in ports):
        return "source"
    return "block"


def _edge_class(graph: Graph, edge: Edge) -> str:
    """An edge by the type of the port that feeds: a physical connection's by its port type, a value's dotted."""
    port = graph.port_of(edge.source)
    if port is None:
        return "control"
    return EDGE_CLASSES.get(int(port.type), "control")


def _ident(name: str) -> str:
    """A D2 key, quoted: a quoted key is the name whole, a dot that would
    nest and a keyword such as `label` or `style` among it."""
    return f'"{_escape(name)}"'


def _box(graph: Graph, host: Optional[Node], box: Any, inner: Sequence[str]) -> List[str]:
    """The container of a subsystem line (`Graph.boxes`): its name and type, with each of its inner nodes
    `inner` that no host connector's group holds inside it."""
    out = ['', f'{_box_key(box.name)}: "Subsystem {_escape(box.name)} · {_escape(box.type)}" {{', '  class: group',
           '  direction: right']
    out += [f'  {_ident(name)}: "{_label(graph.nodes[name], host)}" {{class: {_node_class(graph.nodes[name], host)}}}'
            for name in inner]

    return out + ['}']


def _box_key(name: str) -> str:
    """The key of a subsystem line's container, apart from every node's and every group's."""
    return _ident(f"subsystem {name}")


def _group_key(port: str) -> str:
    """The key of a port's group, apart from every node's: a host node may
    take the name of a connector."""
    return _ident(f"port {port}")


def _escape(text: str) -> str:
    return text.replace('"', "'")


def load(path: str) -> Graph:
    """The declaration at `path` as a graph, judged by the loader's laws."""
    return load_config(path).graph


def load_config(path: str):
    """The declaration at `path` loaded (`suite.schema.load`) with its roots,
    its graph named for the file where the declaration names none."""
    import os

    from nxs.suite.schema import load as load_rig

    rig = load_rig(path)
    rig.graph.name = rig.graph.name or os.path.basename(path)
    return rig


def drawing(path: str, images: Optional[str] = None) -> str:
    """The D2 source of the declaration at `path`, with the connections of the
    graph images in the directory `images` where one is given."""
    rig = load_config(path)
    if images is None:
        return render(rig.graph)
    found = images_in(rig, images)
    return render(rig.graph, connections_of(rig, found), connection_notes(rig, found))
