# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The NXS Pods of a declaration as its host node reaches them, each with its routes in the order
the tool tries them: the camera chain a root of the host carries it on, then the host's buses
connected into its I²C, Cyphal/CAN and Cyphal/serial ports. A route along a chain names the root
and the link (`<root>/<link>`, link `A` on a connector with no NXS Hub) and the address the link
presents the pod at: its `alias` behind an NXS Hub, else the address it straps. A route on a
connector's own bus names the connector. `of` binds each such route to the bus of its connector on
the host block that claims this machine. A pod another node reaches, or one on a rig with no host,
is none of the host's. Its declaration law (`law`), which the personality family registers, holds one
board on each route and one NXS Pod on each board."""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from nxs import roots
from nxs._generated_constants import NxsDevices
from nxs.description import PortDirection, PortType
from nxs.description_connectors import connector_of
from nxs.personality.description_pod import ADDRESS, FIRMWARE, NODE_ID, POD_TYPES, SERIAL, port_rows
from nxs.suite.nodes import ALIAS, Edge, Graph, Node
from nxs.suite.schema import (DeclarationError, DeviceSpec, LinkSpec, PodSpec, SensorSpec, parse_node_id,
                              parse_route)

#: The transport a host bus reaches a pod or a device by, by the type of the port of it the bus feeds.
ROUTE_TYPES = {PortType.I2C: "i2c", PortType.CYPHAL_CAN: "can", PortType.CYPHAL_SERIAL: "serial"}
#: The transports in the order their routes are tried, after the camera chain's.
TRANSPORTS = tuple(ROUTE_TYPES.values())
#: The pod's row that names its node on a Cyphal/CAN bus.
CAN_NODE_ID = "can_node_id"
#: Where an NXS Pod answers on a bus nothing translates, until its `address` pin names another.
STRAPPED = int(NxsDevices.RBDevice.NXS)
#: The link of a pod on a host's connector with no NXS Hub.
ONE_LINK = "A"
#: The prefix of an NXS Hub's link port, `gmsl.<letter>`.
LINK_PORT = "gmsl."


def of(rig: Any) -> List[PodSpec]:
    """Each NXS Pod of the loaded declaration `rig` that its host node reaches (`pods`), each route
    on a camera connector bound to the connector's bus (`bind`)."""
    found = pods(rig.graph, rig.roots, rig.path)
    bind(found)

    return found


def at(link: LinkSpec) -> Optional[str]:
    """The name of the NXS Pod the run's declaration places at `link`'s route, by
    `LinkSpec.identity()` (device aliases resolved, so a declaration that names /dev/i2c-cam1 matches
    /dev/i2c-9); None for no such NXS Pod, no declaration or one that does not load."""
    from nxs.suite import declared_pods, default_config_path

    try:
        path = default_config_path()
        found = declared_pods(path) if os.path.exists(path) else []
    except (DeclarationError, OSError):
        return None
    route = link.identity()

    return next((pod.name for pod in found if any(own.identity() == route for own in pod.links)), None)


def pods(graph: Graph, held: Any, where: str) -> List[PodSpec]:
    """Each pod node of `graph` that its host node reaches over the roots `held`, in the declaration's
    order, with its routes (`routes`); none on a rig with no host."""
    host = graph.host()
    if host is None:
        return []
    chains = _chains(graph, held, host)
    found = ((node, routes(graph, node, host, chains, where)) for node in graph.nodes.values() if node.is_pod())

    return [spec(graph, node, links) for node, links in found if links]


def devices(graph: Graph, held: Any, where: str) -> List[DeviceSpec]:
    """Each Cyphal device of `graph` that its host node reaches over the roots `held`, in the
    declaration's order, with its routes and its declared registers; none on a rig with no host."""
    host = graph.host()
    if host is None:
        return []
    chains = _chains(graph, held, host)
    found = ((node, routes(graph, node, host, chains, where)) for node in graph.nodes.values() if node.is_device())

    return [device_spec(node, links) for node, links in found if links]


def device_spec(node: Node, links: List[LinkSpec]) -> DeviceSpec:
    """The Cyphal device `node` on `links`: its type, its `serial` pin and its declared registers."""
    return DeviceSpec(name=node.name, type=node.type, links=links, serial=node.pins.get(SERIAL),
                      registers=dict(node.values))


def converged(graph: Graph, held: Any, where: str) -> List[str]:
    """The names of the nodes of `graph` the converge reaches over the host's routes, the roots `held`
    read: each NXS Pod and Cyphal device its host node reaches and each click on such a pod's socket.
    None on a rig with no host."""
    host = graph.host()
    if host is None:
        return []
    chains = _chains(graph, held, host)
    names = []
    for node in graph.nodes.values():
        if (node.is_pod() or node.is_device()) and routes(graph, node, host, chains, where):
            names.append(node.name)
            if node.socket() is not None:
                names += [click for click, _port in graph.sources(node.name, node.socket())]

    return names


def law(graph: Graph, where: str) -> None:
    """The declaration law of the NXS Pods and the Cyphal devices the host node reaches. Refused: one
    that no route of the host and no other node reaches, a panel that names a personality twice
    (`one_panel`) or declares a value its personality's `.nxs` was not built with (`as_built`), a route two
    boards declare or one board declares twice (`one_board_per_route`) and a serial two NXS Pods pin
    (`one_pod_per_board`). None on a rig with no host, and where the roots do
    not read, which the loader's own read of them names."""
    from nxs import blocks

    host = graph.host()
    if host is None:
        return None
    try:
        chains = _chains(graph, roots.roots(graph), host)
    except blocks.Refused:
        return None
    found = [spec(graph, node, links) for node, links in _reached(graph, host, chains, where, Node.is_pod)]
    as_built(graph, found, where)
    reached = [device_spec(node, links) for node, links in _reached(graph, host, chains, where, Node.is_device)]
    one_board_per_route([*found, *reached], where)
    one_pod_per_board(found, where)

    return None


def one_board_per_route(boards: List[Any], where: str) -> None:
    """One route reaches one board, so an edge belongs to exactly one pod
    or device, and a board declares each of its routes once."""
    edge_owner: dict = {}
    for u in boards:
        identities = [l.identity() for l in u.links]
        if len(set(identities)) != len(identities):
            raise DeclarationError(f"{where}.nodes.{u.name}: the same route is declared twice")
        for link in u.links:
            ident = link.identity()
            if ident in edge_owner:
                raise DeclarationError(
                    f"{where}.nodes.{u.name}: {edge_owner[ident]} and {u.name} both "
                    f"declare {link.describe()}; one route reaches one board",
                    [f"merge {edge_owner[ident]} and {u.name} into one NXS Pod node with "
                     f"several routes"])
            edge_owner[ident] = u.name


def one_pod_per_board(found: List[PodSpec], where: str) -> None:
    """One board is one pod: two pods pinning the same silicon would fight
    on every apply. A multi-homed board is one pod with several routes."""
    pinned: dict = {}
    for u in found:
        if u.serial:
            if u.serial in pinned:
                raise DeclarationError(
                    f"{where}.nodes.{u.name}.parameters.serial: {pinned[u.serial]} and "
                    f"{u.name} pin the same serial {u.serial}; one board is one NXS Pod",
                    [f"merge {pinned[u.serial]} and {u.name} into one NXS Pod node"])
            pinned[u.serial] = u.name


def bind(found: List[PodSpec]) -> None:
    """The bus of each route of `found` on a camera connector, by the connector's name on the host
    block that claims this machine (`hosts.claiming`). A connector it names no bus for leaves none."""
    unbound = [link for pod in found for link in pod.links if link.bus is None and (link.link_ref or link.connector)]
    if not unbound:
        return
    from nxs.discovery import hosts

    claimed = hosts.claiming()
    buses = {connector.name: connector.bus for connector in claimed.connectors()} if claimed is not None else {}
    for link in unbound:
        link.bus = buses.get(link.link_ref.split("/", 1)[0] if link.link_ref else link.connector)


def routes(graph: Graph, node: Node, host: Node, chains: Dict[str, Optional[LinkSpec]], where: str) -> List[LinkSpec]:
    """The routes from `host` to the pod or the device `node`, in the order the tool tries them: its
    camera chain's (`chains`), then each of the host's buses connected into one of its ports."""
    chain = chains.get(node.name)

    return [*([chain] if chain is not None else []), *_buses(graph, node, host, where)]


def spec(graph: Graph, node: Node, links: List[LinkSpec]) -> PodSpec:
    """The pod node `node` as the pod step drives it over the routes `links`: a module (`module_spec`),
    else its panel of the clicks on its socket (`panel`), its pins, its rows and the type of the camera
    its head carries."""
    if node.socket() is None:
        return module_spec(node, links)
    return PodSpec(name=node.name, module=node.type, links=links, sensors=panel(graph, node),
                   serial=node.pins.get("serial"), firmware=node.pins.get("firmware"), rows=dict(node.values),
                   carries_head=node.head_input() is not None, head=head_type(graph, node))


def module_spec(node: Node, links: List[LinkSpec]) -> PodSpec:
    """A module as the pod step drives it, over the routes `links`: its panel is the module personality
    its type names, its parameters that personality's rows, and `nxs-module` runs none, its parameters its
    own rows. A port row (`description_pod.port_rows`) is the solver's and no parameter of the device or
    its personality, so neither carries one. Its firmware is no pin of it: this nxs leaves an NXS Module's
    firmware as it runs."""
    own = node.type not in POD_TYPES
    stated = {row.name for row in port_rows()}
    values = {name: v for name, v in node.values.items() if name not in stated}

    return PodSpec(name=node.name, module=node.type, links=links,
                   sensors=[SensorSpec(personality=node.type.replace("-", "_"), config=values, node=node.name)]
                   if own else [], serial=node.pins.get("serial"), rows={} if own else values, nxs_module=True)


def module_firmware_pin(graph: Graph) -> Optional[str]:
    """The one-line refusal of a declaration that pins an NXS Module's firmware, a pod node with no click
    socket, since this nxs leaves an NXS Module's firmware as it runs (`module_spec`); None where no NXS
    Module pins it."""
    for node in graph.nodes.values():
        if node.is_pod() and node.socket() is None and node.pins.get(FIRMWARE) is not None:
            return (f"nodes.{node.name}.parameters.firmware: {node.name} is an NXS Module, and this nxs pushes "
                    f"firmware to an NXS Pod alone")
    return None


def panel(graph: Graph, node: Node) -> List[SensorSpec]:
    """The clicks on the socket of the pod node `node`, in the declaration's order, each by its
    personality, its declared values and its node's name."""
    clicks = graph.sources(node.name, node.socket())

    return [SensorSpec(personality=graph.nodes[c[0]].type.replace("-", "_"), config=dict(graph.nodes[c[0]].values),
                       node=c[0]) for c in clicks]


def one_panel(graph: Graph, node: Node, where: str) -> None:
    """A panel names a personality once, since drift and freeze match the running personality by
    name: DeclarationError at the later click of a personality the pod's panel names twice."""
    clicks = graph.sources(node.name, node.socket())
    named: Dict[str, str] = {}
    for click, sensor in zip(clicks, panel(graph, node)):
        first = named.setdefault(sensor.personality, click[0])
        if first != click[0]:
            raise DeclarationError(f"{where}.nodes.{click[0]}.type: {sensor.personality} is also {first}'s, and "
                                   f"{node.name}'s panel names a personality once", [f"drop {click[0]}"])


def as_built(graph: Graph, found: List[PodSpec], where: str) -> None:
    """A personality handed over as its `.nxs` alone runs at the values it was built with: DeclarationError at
    the first personality of a panel the pod step drives (`found`), a Click's or a module's own, that declares
    a run row at another value than its image holds (`discovery.unbuilt`), naming both values and the install
    of the source a compile at that value needs, in the form a source's install takes everywhere
    (`discovery.SOURCE_INSTALL`). An apply row's or a gate row's value passes, and so does any value of a
    personality whose source stands. The one refusal of such a value: the staging of the image
    (`discovery.compiled_click`) takes the values this law passed."""
    from nxs import discovery
    from nxs.suite import write

    for sensor in (sensor for pod in found for sensor in pod.sensors):
        unbuilt = discovery.unbuilt(sensor.personality, sensor.config)
        if unbuilt is not None:
            row, declared, built = unbuilt
            shown = graph.nodes[sensor.node].description.row(row)
            raise DeclarationError(f"{where}.nodes.{sensor.node}.parameters.{row}: {write.token(shown, declared)} "
                                   f"needs the source of {sensor.personality}, whose .nxs runs at "
                                   f"{write.token(shown, built)}", [discovery.SOURCE_INSTALL])


def head_type(graph: Graph, node: Node) -> Optional[str]:
    """The type of the camera joined to a pod's head input; None where the pod carries no head or no
    camera joins it."""
    carried = node.head_input()
    fed = graph.source(node.name, carried) if carried is not None else None

    return graph.nodes[fed[0]].type if fed is not None else None


def transport(node: Node, port: str) -> Optional[str]:
    """The transport a host bus connected into the node's `port` reaches it by, None for a port no host
    bus reaches a node on (`ROUTE_TYPES`). A Cyphal/CAN port is a bus attachment where it is a bus; an
    input of that type is a subject the node takes."""
    found = node.port(port)
    if found is None or (found.type == PortType.CYPHAL_CAN and found.direction != PortDirection.BUS):
        return None
    return ROUTE_TYPES.get(found.type)


def bus_route(node: Node, by: str, host: Node, port: str, where: str) -> LinkSpec:
    """A route over one of the host's buses by the transport `by`: a connector's I²C, an I²C adapter, a
    Cyphal/CAN bus or a Cyphal/serial port, each named for its device (`nxs.personality.buses`)."""
    from nxs.personality import buses

    pwhere = f"{where}.nodes.{node.name}"
    if by == "i2c":
        address = node.pins.get(ADDRESS, STRAPPED)
        connector = connector_of(host.description, port)
        if connector is not None:
            link = parse_route({"transport": "i2c", "bus": "", "address": address}, pwhere)
            link.bus, link.connector = None, connector
            return link
        return parse_route({**buses.route(port), "address": address}, pwhere)
    if by == "can":
        return parse_route({**buses.route(port), "node_id": can_node_id(node, pwhere)}, pwhere)
    route = buses.route(port, host.values)
    if NODE_ID in node.pins:
        route["node_id"] = node.pins[NODE_ID]
    return parse_route(route, pwhere)


def can_node_id(node: Node, pwhere: str) -> int:
    """The node-ID a node answers at on a Cyphal/CAN bus: a device's `node_id` pin, a pod's `can_node_id`
    row. DeclarationError where the node names none."""
    if NODE_ID in node.description.pins:
        if NODE_ID not in node.pins:
            raise DeclarationError(f"{pwhere}.parameters: a device on a Cyphal/CAN bus names its node id",
                                   [f"{pwhere}.parameters.{NODE_ID}: <0..125>"])
        return node.pins[NODE_ID]
    if CAN_NODE_ID not in node.values:
        raise DeclarationError(f"{pwhere}.parameters: an NXS Pod on a Cyphal/CAN bus names its node id",
                               [f"{pwhere}.parameters.{CAN_NODE_ID}: <0..125>"])
    return parse_node_id(node.values[CAN_NODE_ID], f"{pwhere}.parameters.{CAN_NODE_ID}")


def _reached(graph: Graph, host: Node, chains: Dict[str, Optional[LinkSpec]], where: str,
             kind: Callable[[Node], bool]) -> Iterator[Tuple[Node, List[LinkSpec]]]:
    """Each node of `kind` that the host reaches, in the declaration's order, with its routes. A node
    another node reaches (`_elsewhere`), and a module that runs on its own, is none of the host's.
    DeclarationError for any other node no route of the host reaches and for a panel that names a
    personality twice (`one_panel`)."""
    for node in (node for node in graph.nodes.values() if kind(node)):
        links = routes(graph, node, host, chains, where)
        _refuse_unreached(graph, node, host, chains, where, links)
        if links and node.socket() is not None:
            one_panel(graph, node, where)
        if links:
            yield node, links


def _refuse_unreached(graph: Graph, node: Node, host: Node, chains: Dict[str, Optional[LinkSpec]], where: str,
                      links: List[LinkSpec]) -> None:
    """DeclarationError for a node no route `links` of the host reaches, unless another node reaches it
    (`_elsewhere`) or it is a module that runs on its own."""
    alone = node.is_pod() and node.socket() is None
    if not links and not alone and not _elsewhere(graph, node, host, chains):
        raise DeclarationError(f"{where}.nodes.{node.name}: nothing on {host.name} reaches the "
                               f"{'NXS Pod' if node.is_pod() else 'device'}", _reach_lines(node, host))


def _reach_lines(node: Node, host: Node) -> List[str]:
    """The connections that would reach the NXS Pod or the device `node` from `host`."""
    if node.is_pod():
        return [f"connections.{node.name}.ser: [<serializer>.csi]",
                f"connections.{host.name}.<bus>: [{node.name}.ser.i2c]",
                f"connections.{host.name}.<can bus>: [{node.name}.can]"]
    return [f"connections.{host.name}.<can bus>: [{node.name}.can]",
            f"connections.{host.name}.<serial port>: [{node.name}.serial]"]


def _elsewhere(graph: Graph, node: Node, host: Node, chains: Dict[str, Optional[LinkSpec]]) -> bool:
    """Whether a node other than `host` reaches `node`: its camera chain feeds no root of the host
    (`chains`), or another node's bus feeds one of its bus ports. A line of its own cable is its chain."""
    if _chained(graph, node) and node.name not in chains:
        return True
    return any(edge.target[0] == node.name and transport(node, edge.target[1]) is not None
               and edge.source[0] != host.name and not edge.in_cable_of(node.name) for edge in graph.edges)


def _chains(graph: Graph, held: Any, host: Node) -> Dict[str, Optional[LinkSpec]]:
    """The route along its camera chain of each pod whose head output feeds a root of `host` in `held`,
    by the pod's name (`_chain`)."""
    out: Dict[str, Optional[LinkSpec]] = {}
    for root in (root for root in held if root.owner == host.name):
        tree = roots.tree(graph, root, roots.Composition())
        for name in (name for name in tree if _chained(graph, graph.nodes[name])):
            out.setdefault(name, _chain(graph.nodes[name], tree, root))
    return out


def _chained(graph: Graph, node: Node) -> bool:
    """Whether `node` is a pod whose head output feeds the chain."""
    head = node.head_output() if node.is_pod() else None

    return head is not None and bool(graph.targets(node.name, head))


def _chain(node: Node, tree: Dict[str, Tuple[Optional[str], Optional[str]]], root: Any) -> Optional[LinkSpec]:
    """The route along the camera chain of the pod `node` in the tree `tree` of the host's root `root`:
    the root and the NXS Hub link the chain rides at the pod's alias, else the connector's one link at
    the address the pod straps. None for a pod behind a link that declares no alias."""
    letter = _letter(tree, node.name)
    address = node.pins.get(ALIAS) if letter is not None else node.pins.get(ADDRESS, STRAPPED)
    if address is None:
        return None
    return LinkSpec(transport="i2c", address=int(address), link_ref=f"{root.name}/{letter or ONE_LINK}")


def _letter(tree: Dict[str, Tuple[Optional[str], Optional[str]]], name: str) -> Optional[str]:
    """The letter of the NXS Hub link the chain above `name` in `tree` rides, None for a chain that
    rides none."""
    above, port = tree[name]
    while above is not None and not port.startswith(LINK_PORT):
        above, port = tree[above]
    return port[len(LINK_PORT):] if above is not None else None


def _buses(graph: Graph, node: Node, host: Node, where: str) -> List[LinkSpec]:
    """The routes over the host's buses connected into the ports of `node` (`bus_route`), by transport
    in `TRANSPORTS`' order, each transport's in the declaration's order. A line of the node's own cable
    and its camera chain are no bus of the host."""
    found = []
    for edge in (edge for edge in graph.edges if _bus_edge(edge, node)):
        mine, other = _ends(edge, node.name, host.name)
        by = transport(node, mine[1]) if mine is not None and other is not None else None
        if by is not None:
            found.append((TRANSPORTS.index(by), bus_route(node, by, host, other[1], where)))
    return [route for _rank, route in sorted(found, key=lambda ranked: ranked[0])]


def _bus_edge(edge: Edge, node: Node) -> bool:
    """Whether `edge` may be a bus into `node`: no line of its own cable and not its camera chain."""
    return not edge.in_cable_of(node.name) and edge.source != (node.name, node.head_output())


def _ends(edge: Edge, mine: str, other: str) -> Tuple[Optional[Tuple[str, str]], Optional[Tuple[str, str]]]:
    """The end of `edge` at the node `mine` and the end at the node `other`, each None where the edge
    has none there."""
    ends = (edge.source, edge.target)

    return next((e for e in ends if e[0] == mine), None), next((e for e in ends if e[0] == other), None)


__all__ = ["CAN_NODE_ID", "ROUTE_TYPES", "STRAPPED", "TRANSPORTS", "as_built", "at", "bind", "bus_route",
           "can_node_id", "head_type", "law", "module_firmware_pin", "module_spec", "of", "one_board_per_route",
           "one_panel", "one_pod_per_board", "panel", "pods", "routes", "spec", "transport"]
