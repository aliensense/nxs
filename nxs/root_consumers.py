# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A root's consumers: the nodes a root asks for consumer rows beside its tree. A connection of a
port type with no reach puts no block in a tree, so a node that takes an output of the tree through
one stands in no root. Such a node, none of whose ports a tree is reached through, is a consumer of
each root it takes a source from, and of each root a consumer it takes a source from serves. A source
belongs to the root whose tree holds its origin's port: an owner's port is held by the root at it and
by none of its owner's other roots. The root hands it its sources (`Source`), each with what the
tree's block offers on that output (`offered`), once the root's rows are numbered, and adds its rows
to its own (`roots.compose`)."""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, List, Mapping, Optional, Tuple

from nxs import ports
from nxs._generated_constants import NxsMap

#: One end of a connection: a node's name and its port's.
End = Tuple[str, str]
#: The directions of a connection that draws a consumer's input: an output into an input.
_DRAWN = (NxsMap.PortDirection.OUTPUT, NxsMap.PortDirection.INPUT)
#: The one key of an offer the kernel reads: the resource of the root it names, as the holder's node and the
#: resource's name, the key of `roots.Composed.resources`.
RESOURCE = "resource"


@dataclasses.dataclass(frozen=True)
class Source:
    """One source of a consumer's input in a root: its end, what its connection settled, and the end of
    the root's tree it comes from, its own end where a block of the tree is the source. `offer` is what the
    origin's block offers on that output (`compose.Plan.offers`), and `row` the root's row of the resource
    the offer names under `RESOURCE`, None where it names none or the root holds none of that name."""

    end: End
    settled: Mapping[str, Any]
    origin: End
    offer: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    row: Optional[int] = None


def drawn(view: Any) -> Dict[str, End]:
    """The consumers of the root `view` reads (`roots.RootView`), each with the end of the root's tree its
    first source comes from, a consumer drawn from another taking that one's. It reads no settled value, so
    a settle law may ask it."""
    origin: Dict[str, End] = {}
    while (edge := next((e for e in view.graph.edges if e.target[0] not in origin and _feeds(view, e, origin)),
                        None)) is not None:
        origin[edge.target[0]] = edge.source if _holds(view, edge.source) else origin[edge.source[0]]

    return origin


def of(view: Any) -> Dict[str, Dict[str, Tuple[Source, ...]]]:
    """The consumers of the root `view` reads (`roots.RootView`), in the declaration's order, each with
    its sources in the root by input. What a connection settled is the typed solve's, then the settle
    laws' at its source, then at its input. A consumer drawn from another takes that one's origin."""
    origin = drawn(view)
    found: Dict[str, Dict[str, List[Source]]] = {name: {} for name in view.graph.nodes if name in origin}
    for edge in (e for e in view.graph.edges if e.target[0] in origin and _feeds(view, e, origin)):
        laid = view._settle.attributes
        settled = {**edge.solved, **laid.get(edge.source, {}), **laid.get(edge.target, {})}
        came = edge.source if _holds(view, edge.source) else origin[edge.source[0]]
        found[edge.target[0]].setdefault(edge.target[1], []).append(Source(edge.source, settled, came))

    return {name: {port: tuple(sources) for port, sources in inputs.items()} for name, inputs in found.items()}


def offered(inputs: Mapping[str, Tuple[Source, ...]], offers: Mapping[End, Mapping[str, Any]],
            resources: Mapping[End, int]) -> Dict[str, Tuple[Source, ...]]:
    """A consumer's sources by input (`of`), each handed the offer of its origin (`offers`, by the tree's
    end) and the row (`resources`) of the resource that offer names under `RESOURCE`."""
    def handed(source: Source) -> Source:
        offer = dict(offers.get(source.origin, {}))
        named = offer.get(RESOURCE)
        return dataclasses.replace(source, offer=offer, row=resources.get(tuple(named)) if named else None)

    return {port: tuple(handed(source) for source in sources) for port, sources in inputs.items()}


def reaching(port_type: int) -> bool:
    """Whether a tree is reached through a connection of `port_type`: it is registered with a reach."""
    found = ports.find(int(port_type))
    return found is not None and found.reach is not None


def _feeds(view: Any, edge: Any, origin: Mapping[str, End]) -> bool:
    """Whether `edge` draws an input of a node no tree can reach, and the composition keeps, from an
    output `view`'s tree holds (`_holds`) or an output of a consumer in `origin`."""
    graph = view.graph
    target = view.node(edge.target[0])
    return ((_holds(view, edge.source) or edge.source[0] in origin) and edge.target[0] not in view.tree
            and edge.target[0] not in view.composition.without
            and (graph.port_of(edge.source).direction, graph.port_of(edge.target).direction) == _DRAWN
            and not any(reaching(p.type) for p in target.description.ports))


def _holds(view: Any, end: End) -> bool:
    """Whether `view`'s tree holds the port at `end`: every port of a block of the tree but the owner, and
    of the owner the root's port and each member under it (`<port>.<member>`)."""
    port = view.root.port
    return end[0] in view.tree and (end[0] != view.root.owner or end[1] == port or end[1].startswith(f"{port}."))


__all__ = ["RESOURCE", "Source", "drawn", "of", "offered", "reaching"]
