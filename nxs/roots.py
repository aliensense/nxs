# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A root (ADR 0047): one connected port of an owner node, and the one entry that composes it.

The tree of a root comes from the declared graph through the port types' `reach`. What one compose call states over
the declaration is a `Composition`: the nodes it leaves out, a node's rows and type as composed, and root facts; the
declared graph is never rewritten. Each block of the tree plans itself from what it reads of its node (`Solved`), a
law reads the root as a `RootView`, and the root composes to a `Composed`: its image and what the image does not say.
A node no tree can reach that an output of the tree feeds is a consumer of the root: it plans its consumer rows there
(`root_consumers`)."""

from __future__ import annotations

import dataclasses
import functools
import json
from typing import Any, Dict, FrozenSet, Iterator, List, Mapping, Optional, Tuple

from nxs import blocks, compose as plans, consumers, laws as family_laws, ports, root_consumers
from nxs._generated_constants import NxsMap
from nxs.compose import End
from nxs.image_model import CompileError
from nxs.records import context
from nxs.records.fields import RecordError
from nxs.root_consumers import Source
from nxs.slices import unsliced

#: The members of the owner's contract a block states to own a root: the programs its owner runs and its hold.
OWNS = ("programs", "hold")
#: The row an owner serves of the bytes of one image its store holds: a root's image is held to it.
STORE_MAX = "store_max"
#: Each node of a root's tree with the node above it and that node's port, None and None for the owner.
_Tree = Mapping[str, Tuple[Optional[str], Optional[str]]]
#: A connection a tree is reached through: the end above, then the end below.
_Way = Tuple[End, End]
#: A laws read that is a LAW row: the reader's own port, the node read and that node's port.
_Law = Tuple[str, str, str]
#: A settled value: a JSON value, a number, a string, or a list or a mapping of them.
_Json = Any
#: The parts of a plan that reach the image or its files, in the plan's order: a consumer's plan states none.
_IN_THE_IMAGE = ("staging", "resources", "programs", "fills", "image", "files", "entries", "parts")


@dataclasses.dataclass(frozen=True)
class Root:
    """One connected port of an owner node, the top of a tree of blocks: one graph image, named for the port."""

    owner: str
    port: str

    @property
    def name(self) -> str:
        """The image's name: the port's."""
        return self.port


@dataclasses.dataclass(frozen=True)
class Composition:
    """What one compose call states over the declaration: the nodes the image leaves out, with
    every node behind them, a node's rows and its type as composed, and the root facts the caller
    states, a fact of the machine that owns the root among them. A reader ignores a root fact it
    does not know."""

    without: FrozenSet[str] = frozenset()
    values: Mapping[str, Mapping[str, int]] = dataclasses.field(default_factory=dict)
    types: Mapping[str, str] = dataclasses.field(default_factory=dict)
    facts: Mapping[str, _Json] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Solved:
    """One block as its `compose` reads it: its node, its rows as composed, by its own port what the
    typed solve and then the settle laws settled there, the root facts (the caller's, then the
    settle laws'), its own port the root reaches it through, and the slots the blocks above name
    on that port (`compose.passes`). A consumer of the root reads its attributes as a member does, its
    pins and, by each input, its sources in the root. One a test writes by hand reads no peer."""

    node: str
    declared: Mapping[str, int]
    attributes: Mapping[str, Mapping[str, _Json]]
    facts: Mapping[str, int]
    through: Optional[str]
    asked: FrozenSet[str]
    pins: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    sources: Mapping[str, Tuple[Source, ...]] = dataclasses.field(default_factory=dict)

    def peer(self, port: str) -> Optional[blocks.Peer]:
        """The block at its own `port`, None where nothing is connected there."""
        return None

    def along(self, port: str, hops: int) -> Tuple[blocks.Peer, ...]:
        """The chain of up to `hops` blocks behind its own `port`, nearest first."""
        return ()

    def laws(self, peer: blocks.Peer) -> Any:
        """`peer`'s laws; the read is a LAW row of the image where the peer is a member."""
        return peer.description.laws


@dataclasses.dataclass(frozen=True)
class RootView:
    """One root as a law reads it: the declared graph, the root, its tree and the composition."""

    graph: Any
    root: Root
    tree: _Tree
    composition: Composition

    @classmethod
    def of(cls, graph: Any, root: Root, composition: Composition = Composition()) -> RootView:
        """The view a compose of `root` in the declared `graph` at `composition` starts from (`tree`)."""
        return cls(graph, root, tree(graph, root, composition), composition)

    def node(self, name: str) -> Any:
        """The node `name` as composed: its type, description, rows and pins."""
        declared = self.graph.nodes[name]
        values = {**declared.values, **self.composition.values.get(name, {})}
        stated = self.composition.types.get(name, declared.type)
        if stated == declared.type:
            return dataclasses.replace(declared, values=values)
        return dataclasses.replace(declared, type=stated, values=values,
                                   description=_described(name, stated, declared.parameters))

    def behind(self, name: str, port: str) -> Tuple[str, ...]:
        """The nodes of the tree behind `name`'s `port`."""
        return _under(self.tree, name, port)

    def peer(self, name: str, port: str) -> Optional[blocks.Peer]:
        """The block at `name`'s `port`, None where nothing is connected there."""
        other = next((theirs for mine, theirs in _ends(self.graph) if mine == (name, port)), None)
        return self._peer_at(other) if other is not None else None

    def settled(self, end: End) -> Mapping[str, _Json]:
        """What the typed solve and the settle laws settled at `end`, an end of a node of the tree. While
        a family's settle law runs, the settle laws' part is what the families before it settled there,
        on whichever root (`seeing`). ValueError for an end of a node outside the tree."""
        if end[0] not in self.tree:
            raise ValueError(f"{end[0]}.{end[1]}: the root {self.root.owner}.{self.root.port} reads it, and "
                             f"{end[0]} stands outside its tree")
        typed = next((dict(e.solved) for e in self.graph.edges if tuple(end) in (e.source, e.target)), {})
        return {**typed, **self._settle.attributes.get(tuple(end), {})}

    def laws(self, reader: Optional[str], peer: blocks.Peer) -> Any:
        """`peer`'s laws read on `reader`'s behalf, a LAW row of the image where both are members; a
        read with `reader` None writes no row."""
        if reader is not None:
            self._reads.append((reader, peer))
        return peer.description.laws

    def across(self) -> Tuple["RootView", ...]:
        """This view, then one of every other root of the declaration (`roots`) at its composition, in the roots'
        order: a root whose tree refuses is left out, and so is every other where the declaration's roots refuse."""
        try:
            others = [r for r in roots(self.graph) if r != self.root]
        except blocks.Refused:
            others = []
        out: List[RootView] = [self]
        for other in others:
            try:
                out.append(RootView.of(self.graph, other, self.composition))
            except blocks.Refused:
                continue
        return tuple(out)

    def seeing(self, earlier: List[Tuple[Any, family_laws.Settled]]) -> None:
        """Answer at each end of a node of the tree what `earlier` settled there, each view with its
        root's answer so far: this root's first, then the others in their order."""
        attributes: Dict[End, Dict[str, _Json]] = {}
        for _view, found in sorted(earlier, key=lambda pair: pair[0] is not self):
            for end, values in found.attributes.items():
                if end[0] in self.tree:
                    attributes[end] = {**values, **attributes.get(end, {})}
        self.__dict__["_settle"] = family_laws.Settled(attributes=attributes)

    @functools.cached_property
    def _settle(self) -> family_laws.Settled:
        """What the settle laws settle for this view, asked once (`laws.settled`). A settle law that
        reads the view while it settles reads what the typed solve settled, and what the families
        before it settled (`seeing`)."""
        self.__dict__["_settle"] = family_laws.Settled()
        return family_laws.settled(self)

    @functools.cached_property
    def _consumers(self) -> Dict[str, Dict[str, Tuple[Source, ...]]]:
        """The root's consumers, each with its sources in the root by input (`root_consumers.of`)."""
        return root_consumers.of(self)

    @functools.cached_property
    def _reads(self) -> List[Tuple[str, blocks.Peer]]:
        """Each laws read made through the view, with its reader."""
        return []

    @functools.cached_property
    def _whole(self) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
        """The root's tree as declared, the nodes the composition leaves out among it."""
        return _declared(self.graph, self.root)

    def _peer_at(self, end: End) -> blocks.Peer:
        """The block at `end` as a peer reads it, as composed, left out where the composition leaves it out."""
        node = self.node(end[0])
        return blocks.Peer(node=end[0], port=end[1], description=node.description, declared=dict(node.values),
                           pins=dict(node.pins), left_out=end[0] in self._whole and end[0] not in self.tree)

    def _attributes(self, name: str) -> Dict[str, Mapping[str, _Json]]:
        """By `name`'s own port: what the typed solve settled on its first connection there, then the settle laws'."""
        out: Dict[str, Mapping[str, _Json]] = {}
        for edge in self.graph.edges:
            for end in (edge.source, edge.target):
                if end[0] == name and end[1] not in out:
                    out[end[1]] = dict(edge.solved)
        for (node, port), settled in self._settle.attributes.items():
            if node == name:
                out[port] = {**out.get(port, {}), **settled}
        return out

    @functools.cached_property
    def _ports(self) -> Dict[str, str]:
        """Each node of the declared tree but the owner by its own port the tree reaches it through."""
        return {low[0]: low[1] for high, low in _reaches(self.graph) if self._whole.get(low[0]) == high}

    def _own(self, name: str) -> Optional[str]:
        """`name`'s own port the root reaches it through, None for the owner and a node outside the tree."""
        return self._ports.get(name)

    def _along(self, name: str, port: str, hops: int) -> Tuple[blocks.Peer, ...]:
        """Up to `hops` blocks behind `name`'s `port` as the declared tree reaches them, nearest first:
        down the tree where the first is behind `name`, up it where the first is above it, and the
        first alone where neither is."""
        first = self.peer(name, port) if hops > 0 else None
        if first is None:
            return ()
        if self._whole.get(first.node, (None,))[0] == name:
            step = self._below
        elif self._whole.get(name, (None,))[0] == first.node:
            step = self._above
        else:
            return (first,)
        chain, level = [first], [first.node]
        while len(chain) < hops and level:
            ends = [end for node in level for end in step(node)][:hops - len(chain)]
            level = [node for node, _port in ends]
            chain += [self._peer_at(end) for end in ends]
        return tuple(chain)

    def _below(self, name: str) -> List[End]:
        """The ends of the blocks the declared tree reaches straight from `name`, in tree order."""
        return [(node, self._ports[node]) for node, (above, _port) in self._whole.items() if above == name]

    def _above(self, name: str) -> List[End]:
        """The end of the block the declared tree reaches `name` from, none for the owner."""
        above, port = self._whole.get(name, (None, None))
        return [(above, port)] if above is not None else []

    def _toward(self, reader: str, node: str) -> Optional[str]:
        """`reader`'s own port toward `node`: the one that joins them, else the one the declared tree
        reaches `node` behind, else the one it reaches `reader` through where `node` is above it;
        None where none is."""
        joined = next((mine[1] for mine, theirs in _ends(self.graph) if mine[0] == reader and theirs[0] == node),
                      None)
        if joined is not None:
            return joined
        under = self._climb(node, reader)
        if under is not None:
            return self._whole[under][1]
        return self._own(reader) if self._climb(reader, node) is not None else None

    def _climb(self, low: str, high: str) -> Optional[str]:
        """The node just below `high` on the declared tree's way up from `low`, None where `high` is not above it."""
        step: Optional[str] = low
        while step in self._whole:
            above = self._whole[step][0]
            if above == high:
                return step
            step = above
        return None


@dataclasses.dataclass(frozen=True)
class _Planning(Solved):
    """A block as one compose hands it to its plan: it reads its peers through the root's view and
    keeps each laws read it makes."""

    view: Optional[RootView] = None
    read: List[blocks.Peer] = dataclasses.field(default_factory=list)

    def peer(self, port: str) -> Optional[blocks.Peer]:
        return self.view.peer(self.node, port)

    def along(self, port: str, hops: int) -> Tuple[blocks.Peer, ...]:
        return self.view._along(self.node, port, hops)

    def laws(self, peer: blocks.Peer) -> Any:
        self.read.append(peer)
        return peer.description.laws


@dataclasses.dataclass(frozen=True)
class Composed:
    """A root's graph image under the root's name, and what the image does not say, by node name: every file a plan
    names by its name and CRC-32, each member's slice and its rows in their order, the tree, each held port's resource
    row, each member's entry names, the plans' consumer rows and needs in tree order, then the root's consumers', each
    variant's values by its key, the value of each followed row the root's own image runs by node, what the solve
    settled at each member's own ports (`Solved.attributes`), the image each member's runner runs by its name and
    CRC-32 (`Plan.image`), for each whose image the root lays in `files`, the root's facts as its members read them
    (`Solved.facts`), the view it was composed from, which a generation's files law reads the root through, and the
    lines its plans state, which compose says (`Plan.lines`). The kernel never reads the attributes or the facts. A
    root read back from a generation holds no view and no line, and neither takes part in equality."""

    name: str
    image: bytes
    files: Mapping[Tuple[str, int], bytes]
    slices: Mapping[str, context.Block]
    rows: Mapping[str, Tuple[str, ...]]
    tree: _Tree
    resources: Mapping[End, int]
    entries: Mapping[str, Mapping[int, str]]
    consumers: Tuple[Any, ...] = ()
    needs: Tuple[Any, ...] = ()
    variants: Mapping[str, Mapping[str, Mapping[str, int]]] = dataclasses.field(default_factory=dict)
    own_values: Mapping[str, Mapping[str, int]] = dataclasses.field(default_factory=dict)
    attributes: Mapping[str, Mapping[str, Mapping[str, _Json]]] = dataclasses.field(default_factory=dict)
    images: Mapping[str, Tuple[str, int]] = dataclasses.field(default_factory=dict)
    facts: Mapping[str, _Json] = dataclasses.field(default_factory=dict)
    view: Optional[RootView] = dataclasses.field(default=None, compare=False, repr=False)
    lines: Tuple[str, ...] = dataclasses.field(default=(), compare=False)

    @property
    def follows(self) -> Tuple[Tuple[str, str], ...]:
        """The `(node, row)` pairs the variants move, in the order the variants first name them."""
        return tuple(dict.fromkeys((node, row) for values in self.variants.values()
                                   for node, rows in values.items() for row in rows))

    def behind(self, node: str, port: str) -> Tuple[str, ...]:
        """The nodes of the tree behind `node`'s `port`, in tree order. A port under the held port is behind
        it: a block at the member `<port>.<member>` stands behind the `<port>` its owner holds."""
        return _under(self.tree, node, port, members=True)

    def staged(self, node: str, entry: int) -> Tuple[int, ...]:
        """The value of each step the image's schedules take on `node`'s block at `entry`, in the
        schedules' order, none for a node the image names no block of."""
        from nxs.records import graph as rg

        records = rg.read_image(self.image, self.name)
        index = next((block.block for block in records.blocks if block.name == node), None)

        return tuple(step.value for schedule in records.schedules for step in schedule.steps
                     if index is not None and step.block == index and step.entry == int(entry))


@dataclasses.dataclass(frozen=True)
class _Planned:
    """A block of the tree that plans: its node as composed, the member it hangs from and that
    member's port, its plan and what it read."""

    node: Any
    above: Optional[str]
    through: Optional[str]
    plan: plans.Plan
    solved: _Planning


def resources(root: Composed) -> Dict[str, End]:
    """Each resource of `root` by the name its image's resource row states, with its held port."""
    from nxs.records import graph as rg

    rows = rg.read_image(root.image, root.name).resources
    return {rows[index].name: end for end, index in sorted(root.resources.items(), key=lambda held: held[1])}


def planned_in(solved: Solved) -> Optional[RootView]:
    """The root view a compose plans `solved` in, None for one a test writes by hand."""
    return solved.view if isinstance(solved, _Planning) else None


def roots(graph: Any) -> List[Root]:
    """The roots of the declared `graph`: every port a tree is reached through from an owner
    (`_owners`), a member port under its connector's name, where the connector's peer ports stand
    at the source end of a connection (`_source_end`). The owners come in the declaration's order
    and each owner's ports in its description's. Refused for two roots of one owner and one name."""
    tops = _tops(graph)
    return _named_apart([Root(name, port.name) for name, kept in _owners(graph) for port in kept
                         if (name, port.name) in tops and _source_end(graph, (name, port.name))])


def unconnected(graph: Any) -> List[Root]:
    """Each port of an owner (`_owners`) that no connection names and a tree is reached through (`_reached`), as a
    root: a connector whose members no connection names is one root under its own name, in the declaration's order of
    the owners and each owner's description's order of its ports. `nxs generate` asks it after `roots`."""
    named = {(end[0], _connector(graph, end)) for edge in graph.edges for end in (edge.source, edge.target)}
    return [Root(name, port.name) for name, kept in _owners(graph) for port in kept
            if _connector(graph, (name, port.name)) == port.name and _reached(graph, (name, port.name))
            and (name, port.name) not in named]


def _reached(graph: Any, end: End) -> bool:
    """Whether a root can sit at the port at `end`: its type, or the type of a member of it
    (`<port>.<member>`), has a reach (`ports.PortType.reach`)."""
    stated = graph.nodes[end[0]].description.ports
    return any(root_consumers.reaching(p.type) for p in stated if end[1] in (p.name, p.name.rpartition(".")[0]))


def tree(graph: Any, root: Root, composition: Composition) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    """The blocks of `root`'s tree in tree order, each with the block above it and that block's
    port, the owner first; a node `composition` leaves out takes every node behind it out too."""
    kept: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    for name, (above, port) in _declared(graph, root).items():
        if name not in composition.without and (above is None or above in kept):
            kept[name] = (above, port)
    return kept


def behind(graph: Any, root: Root, node: str, port: str) -> Tuple[str, ...]:
    """The nodes of `root`'s tree behind `node`'s `port`, in tree order."""
    return _under(_declared(graph, root), node, port)


def compose(graph: Any, root: Root, composition: Composition = Composition()) -> Composed:
    """`root`'s image in the declared `graph` at `composition`. `blocks.Refused` names what the tree,
    a plan, a law, a record or the owner's block, asked of the composed root (`refuse`), refuses."""
    where = f"{root.owner}.{root.port}"
    view = RootView.of(graph, root, composition)
    name = _image_name(view, where)
    planned = _planned(view, where)
    members =[plans.Member(p.node, p.above, p.through, _required(view, node, p.plan), _law_rows(view, node, p))
               for node, p in planned.items()]
    try:
        rows = plans.solve(members, _copies(view), {node: where for node in view.tree})
        index = {block.name: block.block for block in rows.blocks}
        slices = {m.node.name: context.Block(name, m.node.name, index[m.node.name], _slice_values(m.node))
                  for m in members}
        if (finding := unsliced(slices, rows.programs, rows.resources)) is not None:
            raise blocks.Refused(f"{where}: {finding}", where=where)
        image = plans.write(name, _text(view, planned), plans.with_csi_outputs(view, rows))
    except (RecordError, CompileError) as exc:
        raise blocks.Refused(f"{where}: {exc}", where=where) from None
    _held(graph, root, name, image)
    names = {block.block: block.name for block in rows.blocks}
    held = {(names[r.block], r.name): i for i, r in enumerate(rows.resources)}
    consumed = _consumed(view, where, {(node, port): offer for node, p in planned.items()
                                       for port, offer in p.plan.offers.items()}, held)
    composed = _composed(view, name, image, planned, slices, held, consumed)
    owner = _block(view.node(root.owner), where)
    if callable(refuse := getattr(owner, "refuse", None)):
        refuse(composed)
    if callable(remarks := getattr(owner, "remarks", None)):
        composed = dataclasses.replace(composed, lines=(*composed.lines, *remarks(composed)))
    return composed


def _held(graph: Any, root: Root, name: str, image: bytes) -> None:
    """Refuse `image` past the bytes of one image the store of `root`'s owner holds, the row
    `STORE_MAX` its description serves, in a line the owner heads with both numbers. An owner that
    serves no such row takes what the image format allows, a SCHEDULE image's
    `MAX_SCHEDULE_IMAGE_SIZE`, which the writer holds it to."""
    row = next((r for r in graph.nodes[root.owner].description.rows if r.name == STORE_MAX), None)
    if row is not None and len(image) > row.default:
        raise blocks.Refused(f"{root.owner}: {name}: a {len(image)} B graph image, past the {row.default} B "
                             f"{root.owner} serves in {STORE_MAX}", where=root.owner)


def source(view: RootView) -> str:
    """The text the image's digest is taken over: the root, each node of its tree with its type,
    rows and pins as composed, each connection with both ends in the tree with what is settled
    there, the composition's facts, and each member's program entries and files by name and CRC-32."""
    return _text(view, _planned(view, f"{view.root.owner}.{view.root.port}"))


def _reaches(graph: Any, rooting: bool = False) -> List[_Way]:
    """Each connection a tree is reached through, the end above first, in the declaration's order:
    the source is above where its type reaches down, the end it feeds where it reaches up. Where
    `rooting`, only those whose type roots at the end above (`ports.PortType.roots`)."""
    ways = []
    for edge in graph.edges:
        found = ports.find(int(graph.port_of(edge.source).type))
        reach = found.reach if found is not None and (found.roots or not rooting) else None
        if reach in (ports.DOWN, ports.UP):
            ways.append((edge.source, edge.target) if reach == ports.DOWN else (edge.target, edge.source))
    return ways


def _ends(graph: Any) -> Iterator[Tuple[End, End]]:
    """Each connection seen from each of its ends, in the declaration's order: that end, then the other."""
    for edge in graph.edges:
        yield edge.source, edge.target
        yield edge.target, edge.source


def _owners(graph: Any) -> List[Tuple[str, Tuple[Any, ...]]]:
    """The nodes that own roots, in the declaration's order, each with the ports it can root at:
    each node no tree reaches whose block states the members of `OWNS`, with all its ports. Where
    one of them offers buses, those keep all theirs, and each other keeps only its connected ports
    of a type that roots at the end above (`ports.PortType.roots`)."""
    reached = {low[0] for _high, low in _reaches(graph)}
    found = [(name, node) for name, node in graph.nodes.items()
             if name not in reached and _owns(blocks.find(node.type))]
    offering = any(node.description.buses is not None for _name, node in found)
    rooting = _tops(graph, rooting=True)
    return [(name, node.description.ports if not offering or node.description.buses is not None
             else tuple(port for port in node.description.ports if (name, port.name) in rooting))
            for name, node in found]


def _tops(graph: Any, rooting: bool = False) -> FrozenSet[End]:
    """Each port a tree is reached through, as its node and the port a root there is named for
    (`_connector`); where `rooting`, only those of a type that roots at the end above."""
    return frozenset((high[0], _connector(graph, high)) for high, _low in _reaches(graph, rooting))


def _connector(graph: Any, end: End) -> str:
    """The port a root at `end` is named for: the connector of which `end`'s port is a member
    (`<connector>.<member>`), else the port itself."""
    head = end[1].rpartition(".")[0]
    port = graph.nodes[end[0]].description.port(head) if head else None
    return head if port is not None and port.type == NxsMap.PortType.CONNECTOR else end[1]


def _source_end(graph: Any, top: End) -> bool:
    """Whether a root at `top`, a node and the port a root there is named for, stands by the end of a
    connection its peer ports take: a peer port is a member of a connector that is neither an input
    nor an output (`PortDirection`'s third direction), and it takes the role of the end it is
    connected at. A connector with a peer port is a root of its node only where one is the source of
    a connection and none is the target of one. A port with no peer member stands as its type reaches."""
    sides = (NxsMap.PortDirection.INPUT, NxsMap.PortDirection.OUTPUT)
    peers = {(top[0], p.name) for p in graph.nodes[top[0]].description.ports
             if p.name.rpartition(".")[0] == top[1] and p.direction not in sides}
    if not peers:
        return True
    return any(e.source in peers for e in graph.edges) and not any(e.target in peers for e in graph.edges)


def _owns(block: Optional[Any]) -> bool:
    """Whether `block` (`blocks.find`) states the members of `OWNS`, read from its class."""
    return block is not None and all(hasattr(type(block), member) for member in OWNS)


def _named_apart(found: List[Root]) -> List[Root]:
    """`found`, refused where two roots of one owner share a name: a root is its owner and its name,
    and the owner opens a root's Context under its name, so one root would overwrite the other's
    verdict, parks and policies. Two owners each name their own roots."""
    first: Dict[Tuple[str, str], Root] = {}
    for root in found:
        earlier = first.setdefault((root.owner, root.name), root)
        if earlier is not root:
            raise blocks.Refused(f"nodes.{root.owner}: {earlier.owner}.{earlier.port} and {root.owner}.{root.port} "
                                 f"are each a root named {root.name}, and a root's Context takes its port's name",
                                 [f"name the ports of {earlier.owner} and {root.owner} apart"],
                                 where=f"nodes.{root.owner}")
    return found


def _declared(graph: Any, root: Root) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    """`root`'s tree as declared: depth first from the owner's root port, or from each member of the
    connector it names, a block's ports in its description's order and a port's blocks in the
    declaration's, then each node the owner runs (`OwnerBlock.ran`). Refused for a block the descent
    meets a second time, the owner included, so a reordered declaration moves no block."""
    below: Dict[End, List[End]] = {}
    for high, low in _reaches(graph):
        below.setdefault(high, []).append(low)
    found: Dict[str, Tuple[Optional[str], Optional[str]]] = {root.owner: (None, None)}
    stack = [(root.owner, p.name, low) for p in reversed(graph.nodes[root.owner].description.ports)
             if _connector(graph, (root.owner, p.name)) == root.port
             for low in reversed(below.get((root.owner, p.name), []))]
    while stack:
        above, port, low = stack.pop()
        if low[0] in found:
            raise _twice(graph, below, found[low[0]], ((above, port), low))
        found[low[0]] = (above, port)
        stack += [(low[0], p.name, end) for p in reversed(graph.nodes[low[0]].description.ports)
                  for end in reversed(below.get((low[0], p.name), []))]
    ran = getattr(blocks.find(graph.nodes[root.owner].type), "ran", None)
    found.update(ran(graph, root, found) if callable(ran) else {})
    return found


def _twice(graph: Any, below: Mapping[End, List[End]], first: Tuple[Optional[str], Optional[str]],
           second: _Way) -> blocks.Refused:
    """The refusal of a block the descent meets through `second` after it met it below `first`, or as
    the owner where `first` names none: each alternative drops the line of one way in."""
    node = second[1][0]
    ways = [(first, low) for low in below.get(first, []) if low[0] == node][:1] + [second]
    lines = [next(e.line for e in graph.edges if {e.source, e.target} == set(way)) for way in ways]
    above = ".".join(first) if first[0] is not None else "its root"
    return blocks.Refused(f"nodes.{node}: {above} and {'.'.join(second[0])} both reach it, and a root reaches each "
                          f"of its blocks one way",
                          [f"drop {'.'.join(line[1])} from connections.{'.'.join(line[0])}" for line in lines],
                          where=f"nodes.{node}")


def _under(tree_: _Tree, node: str, port: str, members: bool = False) -> Tuple[str, ...]:
    """The nodes of `tree_` behind `node`'s `port`: those it reaches there, with `members` those it reaches
    at a port under it (`<port>.<member>`), then each one behind them."""
    out: List[str] = []
    for name, (above, through) in tree_.items():
        at = through == port or (members and str(through).startswith(f"{port}."))
        if (above == node and at) or above in out:
            out.append(name)
    return tuple(out)


def _described(name: str, node_type: str, parameters: Mapping[str, Any]) -> Any:
    """The description of the type `node_type` that the composition gives `name`. Refused where nothing
    installed describes it."""
    found = blocks.resolve(node_type, parameters)
    if found is None:
        raise blocks.Refused(f"nodes.{name}: the composition types it {node_type}, and nothing installed here "
                             f"describes {node_type}", where=f"nodes.{name}")
    return found[0]


def image_name(view: RootView) -> Optional[str]:
    """The root's image name: what its owner's block answers for the port, else the port's, where the
    block states no `name`. None where the block answers that it owns no root at the port."""
    named = getattr(blocks.find(view.node(view.root.owner).type), "name", None)
    return named(view.root.port, view) if callable(named) else view.root.name


def _image_name(view: RootView, where: str) -> str:
    """The root's image name (`image_name`). Refused where the owner is left out, and where its block
    answers that it owns no root at the port."""
    if view.root.owner not in view.tree:
        raise blocks.Refused(f"{where}: the composition leaves out the root's owner {view.root.owner}", where=where)
    name = image_name(view)
    if name is None:
        raise blocks.Refused(f"{where}: {view.node(view.root.owner).type} owns no root at {view.root.port}",
                             where=where)
    return name


def _planned(view: RootView, where: str) -> Dict[str, _Planned]:
    """Each block of `view`'s tree that plans, in tree order. A block behind one that plans nothing
    hangs from the nearest member above it, at that member's port, and is asked what it is asked.
    Refused for a node whose type has no block of its own, and for an owner that answers no plan."""
    out: Dict[str, _Planned] = {}
    hung: Dict[str, Tuple[Optional[str], Optional[str], FrozenSet[str]]] = {}
    facts = {**view.composition.facts, **view._settle.facts}
    for name, (above, port) in view.tree.items():
        hung[name] = hang = _hang(out, hung, above, port)
        node = view.node(name)
        through = view._own(name) if name != view.root.owner else view.root.port
        solved = _Planning(name, dict(node.values), view._attributes(name), facts, through, hang[2], view=view,
                           pins=dict(node.pins))
        plan = _block(node, where).compose(solved)
        if plan is not None:
            out[name] = _Planned(node, hang[0], hang[1], plan, solved)
    if view.root.owner not in out:
        raise blocks.Refused(f"{where}: {view.node(view.root.owner).type} answers no plan for the root it owns",
                             where=where)
    return out


def _hang(out: Mapping[str, _Planned], hung: Mapping[str, Tuple[Optional[str], Optional[str], FrozenSet[str]]],
          above: Optional[str], port: Optional[str]) -> Tuple[Optional[str], Optional[str], FrozenSet[str]]:
    """The member a block below `above`'s `port` hangs from, that member's port and the slots it is asked."""
    if above is None:
        return None, None, frozenset()
    if above not in out:
        return hung[above]
    return above, port, _asked(out[above], port)


def _asked(upper: _Planned, port: str) -> FrozenSet[str]:
    """The slots `upper` names for the blocks behind its `port` (`compose.passes`), and each slot it
    is asked and fills not, which it passes behind every port."""
    named = {slot.name for slot in _slots(upper.plan) if slot.port == port and plans.passes(upper.plan, slot)}
    return frozenset(named | {name for name in upper.solved.asked if name not in upper.plan.fills})


def _slots(plan: plans.Plan) -> Iterator[plans.Slot]:
    """Every slot `plan` names, in its programs' orders and in its fills."""
    for order in [p.order for p in plan.programs] + list(plan.fills.values()):
        yield from (item for item in order if isinstance(item, plans.Slot))


def _slice_values(node: Any) -> Tuple[context.Value, ...]:
    """The values `node`'s slice packs, in order, as its runner packs them: what its block states for the
    node's description (`slice_values`), else each value the description names."""
    stated = getattr(blocks.find(node.type), "slice_values", None)
    if callable(stated):
        return tuple(stated(node.description))

    return tuple(context.Value(v.name, int(v.width)) for v in node.description.values)


def _block(node: Any, where: str) -> Any:
    """`node`'s block. Refused for a node whose type has none of its own, naming the root it rides."""
    block = blocks.find(node.type)
    if block is None:
        raise blocks.Refused(f"nodes.{node.name}: {node.type} describes itself and plans nothing, and it rides "
                             f"{where}", [f"drop nodes.{node.name}"], where=f"nodes.{node.name}")
    return block


def _required(view: RootView, name: str, plan: plans.Plan) -> plans.Plan:
    """`plan` with each resource it holds required where a node of the tree behind that port pins
    `required`, whether or not that node plans: the solver sees the members alone."""
    held = tuple(dataclasses.replace(r, required=True)
                 if any(view.node(n).pins.get(blocks.REQUIRED) for n in view.behind(name, r.name)) else r
                 for r in plan.resources)
    return dataclasses.replace(plan, resources=held) if held != plan.resources else plan


def _law_rows(view: RootView, name: str, planned: _Planned) -> Tuple[_Law, ...]:
    """The LAW rows of `name`'s reads, its plan's and the settle laws' for it, and each line into it of a node
    the owner runs (`OwnerBlock.ran`), each once, by the place of the block read in the tree. A peer that
    publishes no laws is no row."""
    read = planned.solved.read + [peer for reader, peer in view._reads if reader == name]
    found = {(view._toward(name, peer.node), peer.node, peer.port) for peer in read
             if peer.description.laws is not None}
    found |= {(e.target[1], *e.source) for e in view.graph.edges if e.target[0] == name
              and view.tree.get(e.source[0]) == (name, e.target[1]) and view._own(e.source[0]) is None}
    place = {node: i for i, node in enumerate(view.tree)}
    return tuple(sorted((law for law in found if law[0] is not None),
                        key=lambda law: (place.get(law[1], len(place)), law)))


def _copies(view: RootView) -> List[Tuple[End, End]]:
    """The image's value connections: the settle laws' copies, then each declared value connection
    with an end in the tree and none at a node the composition leaves out."""
    left = set(view._whole) - set(view.tree)
    declared = [(e.source, e.target) for e in view.graph.value_connections
                if {e.source[0], e.target[0]} & set(view.tree) and not {e.source[0], e.target[0]} & left]
    return [*view._settle.copies, *declared]


def _consumed(view: RootView, where: str, offers: Mapping[End, Mapping[str, _Json]],
              held: Mapping[End, int]) -> Tuple[plans.Plan, ...]:
    """The plan of each consumer of the root (`RootView._consumers`) whose block answers one, in the
    declaration's order. A consumer is handed what a member is, the attributes settled at its own ports,
    and each source its origin's offer from `offers` and the row in `held` of the resource it names
    (`root_consumers.offered`). A consumer whose type has no block plans nothing.
    Refused for a plan that states more than consumer rows and needs, or a row past libnxs's bounds, by the node."""
    facts = {**view.composition.facts, **view._settle.facts}
    out = []
    for name, sources in view._consumers.items():
        node = view.node(name)
        block = blocks.find(node.type)
        handed = Solved(name, dict(node.values), view._attributes(name), facts, None, frozenset(), dict(node.pins),
                        root_consumers.offered(sources, offers, held))
        plan = block.compose(handed) if block is not None else None
        stated = [field for field in _IN_THE_IMAGE if plan is not None and getattr(plan, field)]
        if stated:
            raise blocks.Refused(f"nodes.{name}: a consumer of {where} plans consumer rows and needs alone, and "
                                 f"{node.type} plans {', '.join(stated)}", where=f"nodes.{name}")
        if plan is not None and (past := consumers.room_refusal(plan.consumers)) is not None:
            raise blocks.Refused(f"nodes.{name}: its consumer row {past}", where=f"nodes.{name}")
        out += [plan] if plan is not None else []
    return tuple(out)


def _composed(view: RootView, name: str, image: bytes, planned: Mapping[str, _Planned],
              slices: Mapping[str, context.Block], held: Mapping[End, int],
              consumed: Tuple[plans.Plan, ...]) -> Composed:
    """The composed root: its image and, by node name, what the image does not say, each held port's
    resource row (`held`) among it. The consumer rows, needs and lines of the root's consumers
    (`consumed`) follow the tree's."""
    files = {key: data for p in planned.values() for key, data in p.plan.files.items()}
    stated = [*(p.plan for p in planned.values()), *consumed]
    return Composed(
        name=name, image=image, files=files,
        slices=slices, rows={node: tuple(r.name for r in p.node.description.rows) for node, p in planned.items()},
        tree=dict(view.tree), resources=dict(held),
        entries={node: dict(p.plan.entries) for node, p in planned.items()},
        consumers=tuple(c for plan in stated for c in plan.consumers),
        needs=tuple(n for plan in stated for n in plan.needs), variants=dict(view._settle.variants),
        own_values=dict(view._settle.own_values),
        attributes={node: p.solved.attributes for node, p in planned.items()},
        images={node: p.plan.image for node, p in planned.items() if p.plan.image in files},
        facts=dict(planned[view.root.owner].solved.facts), view=view,
        lines=tuple(line for plan in stated for line in plan.lines))


def _text(view: RootView, planned: Mapping[str, _Planned]) -> str:
    """The digest's text, one canonical JSON document: the root, each node of the tree with its type, rows and pins as
    composed, each connection with both ends in the tree with what the typed solve settled, what the settle laws
    settled by end, the composition's facts, and each member's entry names and files by name and CRC-32. A connection
    with an end outside the tree is another root's, and so is what settles at either of its ends, but for the root's
    consumers: where it has any, the text holds each consumer's node and each source of it in the root."""
    edges = [e for e in view.graph.edges if e.source[0] in view.tree and e.target[0] in view.tree]
    leaving = {tuple(end) for e in view.graph.edges if (e.source[0] in view.tree) != (e.target[0] in view.tree)
               for end in (e.source, e.target)}
    nodes = {name: view.node(name) for name in view.tree}
    doc = {"root": [view.root.owner, view.root.port],
           "nodes": {name: [n.type, dict(n.values), dict(n.pins)] for name, n in nodes.items()},
           "connections": [[*e.source, *e.target, dict(e.solved)] for e in edges],
           "settled": {".".join(end): dict(found) for end, found in view._settle.attributes.items()
                       if tuple(end) not in leaving},
           "facts": dict(view.composition.facts),
           "members": {name: {"entries": sorted(p.plan.entries.items()), "files": sorted(p.plan.files)}
                       for name, p in planned.items()}}
    if view._consumers:
        consumers = {name: view.node(name) for name in view._consumers}
        doc["consumers"] = {name: [n.type, dict(n.values), dict(n.pins)] for name, n in consumers.items()}
        doc["sources"] = [[*s.end, name, port, dict(s.settled)] for name, inputs in view._consumers.items()
                          for port, found in inputs.items() for s in found]
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str)


__all__ = ["Composed", "Composition", "OWNS", "Root", "RootView", "STORE_MAX", "Solved", "behind", "compose",
           "image_name", "planned_in", "resources", "roots", "source", "tree", "unconnected"]
