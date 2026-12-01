# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The rig's views: each node of a loaded declaration as its block's options
see it, its description read once, its rows, the peers connected to each of
its ports, the other nodes through the rig, and the root its chain lies
in. A composition lays its rows and types over the declared ones and
leaves nodes out. `check`, `nxs describe` and the declaration writer judge a
row through these views and nothing else, and `compose` and
`generate --freeze` compare a pod's declared values and rows with the ones
it serves here."""

from __future__ import annotations

import dataclasses
import functools
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from nxs import blocks, roots
from nxs import description as desc
from nxs.finding import Finding, parse_refusal
from nxs.roots import Composition
from nxs.suite.options import BlockUnfound, BlockView, Peer, judge, nearest, options_for

#: The row of a pod's Cyphal node id, which a Cyphal/CAN route commissions and the row step leaves alone.
CAN_NODE_ID = "can_node_id"


def views(rig) -> Dict[str, BlockView]:
    """Every node of the loaded declaration `rig` by name, as a view: its
    peers by its own port, the rig's other views by name, and the root its
    chain lies in where it lies in one."""
    return _views(rig.graph, Composition())


def findings(rig) -> List[Finding]:
    """A finding for every declared value a node's options refuse here,
    each at its node path with the values nearest it, and one at the type
    of a node whose block cannot be found because the claim of its type
    raised."""
    return [Finding(where, refusal, alternatives)
            for name, view in views(rig).items()
            for where, refusal, alternatives in _refused(name, view)]


def resolved(rig, composition) -> Dict[str, Dict[str, int]]:
    """Each node of the loaded declaration `rig` with its rows at `composition` as its block's options admit them.

    The composition's rows lie over the declared ones and its types over the declared types. A
    node it leaves out has no rows, and the blocks beside it read it as left out (`Peer.left_out`).
    Refused at the first row of a node in the declaration's order that its block's options
    refuse there, with the values nearest it, or at the type of a node whose block cannot be
    found because the claim of its type raised."""
    out: Dict[str, Dict[str, int]] = {}
    for name, view in _views(rig.graph, composition).items():
        for where, refusal, alternatives in _refused(name, view):
            raise blocks.Refused(f"{where}: {refusal}", alternatives)
        out[name] = dict(view.declared)
    return out


def draft(doc: dict, where: str) -> Tuple[Optional[object], Dict[str, BlockView]]:
    """`(graph, views)` of a draft the laws refuse, read leniently
    (`parse_graph(lenient=True)`): each node with the values that parse and
    its peers by every connection, and the root its chain lies in where the
    draft's roots still read. `(None, {})` where nothing reads."""
    from nxs.suite.nodes import parse_graph
    from nxs.suite.schema_base import DeclarationError

    try:
        graph = parse_graph(doc, where, lenient=True)
    except DeclarationError:
        return None, {}
    return graph, _views(graph, Composition())


def _refused(name: str, view: BlockView) -> Iterator[Tuple[str, str, List[str]]]:
    """`(where, refusal, alternatives)` for each row of the node `name` its
    options refuse here, in the declaration's order. A row a pod's block does
    not describe is the pod's own, judged where the pod answers
    (`Description.live` false); on any other block it is refused with the
    block's rows. A node whose block cannot be found because the claim of
    its type raised is refused once, at its type, with the raised text."""
    if not view.declared:
        return
    try:
        options = options_for(view)
    except BlockUnfound as unfound:
        fact, alternatives = parse_refusal(str(unfound))
        yield f"nodes.{name}.type", fact, list(getattr(unfound.problem, "alternatives", None) or alternatives)
        return
    rows = {row.name: row for row in view.description.rows}
    for row_name, raw in view.declared.items():
        if row_name not in rows and not view.description.live:
            continue
        refusal = judge(view, options, row_name, raw)
        if refusal is not None:
            row = rows.get(row_name)
            yield (f"nodes.{name}.parameters.{row_name}", refusal,
                   nearest(row, options.get(row_name), raw) if row is not None else ["drop the key"])


def _views(graph, composition: Composition) -> Dict[str, BlockView]:
    """The view of each node of `graph` that `composition` keeps, as composed."""
    out: Dict[str, BlockView] = {}
    if graph is None:
        return out
    composed = _composed(graph, composition)
    port_of = _camera_ports(composed)
    for name, node in composed.nodes.items():
        if name in composition.without:
            continue
        out[name] = BlockView(description=node.description, declared=dict(node.values),
                              peers=_peers(composed, name, composition.without), node=name,
                              rig=out.get, declaration=functools.partial(port_of, name))
    return out


def _composed(graph, composition: Composition):
    """A copy of `graph` whose nodes carry the types and the rows `composition` gives them, over
    the declared ones. The declared graph is never rewritten."""
    return dataclasses.replace(graph, nodes={name: _node_at(node, composition) for name, node in graph.nodes.items()})


def _node_at(node, composition: Composition):
    """A copy of `node` at the type and the rows `composition` gives it."""
    node_type = composition.types.get(node.name, node.type)
    description = node.description if node_type == node.type else desc.of_type(node_type, node.parameters)
    return dataclasses.replace(node, type=node_type, description=description,
                               values={**node.values, **composition.values.get(node.name, {})})


def _peers(graph, name: str, without) -> Dict[str, Tuple[Peer, ...]]:
    """The blocks connected to each port of the node `name`, by its own port."""
    peers: Dict[str, List[Peer]] = {}
    for edge in graph.edges:
        for mine, other in ((edge.source, edge.target), (edge.target, edge.source)):
            if mine[0] != name:
                continue
            peer = graph.nodes[other[0]]
            peers.setdefault(mine[1], []).append(
                Peer(node=peer.name, port=other[1], description=peer.description, declared=dict(peer.values),
                     pins=dict(peer.pins), left_out=peer.name in without))
    return {port: tuple(found) for port, found in peers.items()}


def _camera_ports(graph) -> Callable[[str], Optional[object]]:
    """The view of the root each node's chain lies in (`roots.RootView`), by node name, which the camera
    laws read as their port (`camera.port.PortView.of`): the graph's roots read once on first use. None
    for a node in no root's tree, and on a graph whose roots do not read (a draft's)."""
    @functools.lru_cache(maxsize=1)
    def by_node() -> Dict[str, object]:
        try:
            found = roots.roots(graph)
        except Exception:        # noqa: BLE001 (a graph whose roots do not read is its compose's finding)
            return {}
        out: Dict[str, object] = {}
        for root in found:
            tree = roots.tree(graph, root, Composition())
            view = roots.RootView(graph, root, tree, Composition())
            out.update({name: view for name in tree if name not in out})
        return out

    return lambda name: by_node().get(name)


__all__ = ["draft", "findings", "resolved", "views"]


def declared_rows(pod) -> Dict[str, int]:
    """The pod's own declared parameters the row step commits: every one but the
    node id a Cyphal/CAN route commissions."""
    by_can = any(link.transport == "cyphal-can" for link in pod.links)
    return {k: v for k, v in pod.rows.items() if not (by_can and k == CAN_NODE_ID)}


def pod_door(transport):
    """The pod's map door at the address `transport` reaches it at, None
    for a route that reaches no door (a Cyphal link, a test's client)."""
    door = getattr(transport, "door", None)
    address = getattr(transport, "address", None)
    if door is None or address is None:
        return None
    try:
        at = address() if callable(address) else address
        return door(int(at)) if at is not None else None
    except (RuntimeError, OSError, TypeError):
        return None


def rows_drift(pod, transport) -> Optional[Dict[str, Tuple[int, Optional[int]]]]:
    """The declared parameters of the pod that it serves at another value, by
    name: (declared, live), live None for a row the pod serves none of. {}
    when every declared parameter holds or none is declared; None when rows are
    declared and the route reaches no pod door."""
    declared = declared_rows(pod)
    if not declared:
        return {}
    door = pod_door(transport)
    if door is None:
        return None
    with door:
        rows = door.rows()
        cells = door.cells(rows)
    by_name = {row.name: index for index, row in enumerate(rows)}
    out: Dict[str, Tuple[int, Optional[int]]] = {}
    for name, want in declared.items():
        index = by_name.get(name)
        live = cells[index]["live"] if index is not None else None
        if live != want:
            out[name] = (int(want), live)
    return out


def declared_values(compiled) -> Dict[str, object]:
    """The values a compiled click personality configures, by name: every
    parameter but its GATE row, which starts and parks the sampling."""
    return {p.name: p.current for p in compiled.params if p.kind != "gate"}


def live_values(params, compiled) -> Dict[str, object]:
    """The configuration among the parameters a transport reads, by name.
    The GATE row starts and parks the sampling, so it is no configuration.
    A transport that serves no kind names no row's kind, so the compiled
    personality's GATE rows are left out by name as well."""
    gates = {p.name for p in compiled.params if p.kind == "gate"}
    return {p["name"]: p["current"] for p in params
            if p.get("kind") != "gate" and p["name"] not in gates}
