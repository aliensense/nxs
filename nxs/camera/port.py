# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""One root as the camera family's laws read it: its owner, the NXS Hub its
connector takes (none on a lone head), its links in the NXS Hub's port order
with the peers along each, the output the owner takes, each link's mode and
each camera's laws.

The view reads the declared graph through the root's `RootView`, so a link
the composition leaves out keeps its blocks and says it is left out. A
multiplexed CSI-2 stream into the owner's connector comes from an NXS Hub,
whose GMSL inputs are the links, each named for its letter. One sensor's
stream comes from a head, or an NXS Pod that carries one, as the one link
`A`. A block that carries a head takes one sensor's stream in."""

from __future__ import annotations

import contextvars
import dataclasses
import functools
import itertools
import re
from dataclasses import dataclass
from typing import (Any, Dict, FrozenSet, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Sequence,
                    Tuple, Union)

from nxs import blocks, roots
from nxs._generated_constants import NxsMap
from nxs.blocks import Peer
from nxs.camera.described import sent_at
from nxs.camera.laws import CameraLaws
from nxs.camera.timing import connector_lanes, gap_row
from nxs.description import DescriptionError, display, parse, present
from nxs.laws import derive
from nxs.records.fields import MODE_PARAM
from nxs.roots import Composition, RootView, Solved, planned_in
from nxs.suite import release_key, write
from nxs.suite.nodes import Graph, end_text, parse_graph
from nxs.suite.schema_base import DeclarationError

PortDirection, PortType = NxsMap.PortDirection, NxsMap.PortType
#: The name of the one link of a connector that takes a head with no NXS Hub.
LONE_LINK = "A"
#: What parts a refusal's place at a node's row: `nodes.<node>` before it, the row after it.
ROWS_AT = ".parameters."


@dataclass(frozen=True)
class Link:
    """One link of a port: its name, the port of the NXS Hub it rides, the
    peers along it, and whether the composition leaves it out."""

    name: str
    port: str
    source: Optional[Peer]
    pod: Optional[Peer]
    camera: Optional[Peer]
    left_out: bool


@dataclass(frozen=True)
class Lanes:
    """The owner's lanes row of a root's connector (`<connector>_lanes`): the count the composition
    or the declaration states there (None for none), the counts the row offers, its default, and
    the counts each other connector of the owner offers, by connector."""

    row: str
    stated: Optional[int]
    offered: Tuple[int, ...]
    default: int
    others: Mapping[str, Tuple[int, ...]]


@dataclass(frozen=True)
class Feed:
    """What feeds an input of the NXS Hub: the block at the line's other end, and whether a cable of two
    connectors carries the line."""

    source: Peer
    cabled: bool


class PortView:
    """A root of the camera family, read through its `RootView`."""

    def __init__(self, view: RootView, nxs_hub: Optional[Peer], through: Optional[str],
                 links: Tuple[Link, ...]) -> None:
        self._view = view
        self._nxs_hub = nxs_hub
        self._through = through
        self._links = links

    @classmethod
    def of(cls, view: RootView) -> PortView:
        """The camera family's view of the root `view` reads: no NXS Hub and no link where the
        owner's connector takes no camera stream."""
        top = _feeding(view)
        if top is None:
            return cls(view, None, None, ())
        if _type(top) == PortType.CSI:
            links = tuple(_link(view, top.node, port.name) for port in top.description.ports
                          if _is_link(view, top.node, port))
            return cls(view, top, _connector(top), links)
        member = next(port for _node, port in _members(view) if view.peer(view.root.owner, port) == top)
        return cls(view, None, None, (Link(LONE_LINK, member, None, *_carried(view, top), top.left_out),))

    @property
    def view(self) -> RootView:
        """The root as the kernel reads it, which a refusal's ways out are judged on (`composing`)."""
        return self._view

    @property
    def owner(self) -> str:
        """The root's owner node."""
        return self._view.root.owner

    @property
    def connector(self) -> str:
        """The owner's connector the root takes, as a refusal heads a link of it (`cam0/A`)."""
        return self._view.root.port

    @property
    def nxs_hub(self) -> Optional[Peer]:
        """The NXS Hub the owner's connector takes, None on a lone head."""
        return self._nxs_hub

    @property
    def links(self) -> Tuple[Link, ...]:
        """The port's links, in the NXS Hub's port order."""
        return self._links

    @property
    def through(self) -> Optional[str]:
        """The NXS Hub's output the owner takes."""
        return self._through

    def mode(self, link: str) -> str:
        """The mode link `link`'s camera runs: its declared one, else the one the port laws give it."""
        declared = _declared_mode(self._link(link).camera)
        return declared if declared is not None else self.laws().modes(self)[link]

    def camera_laws(self, link: str) -> Optional[CameraLaws]:
        """The laws of link `link`'s camera, None for a link with no camera. The read is the NXS
        Hub's, a LAW row of the image; on a lone head it writes none."""
        camera = self._link(link).camera
        if camera is None:
            return None
        return self._view.laws(self._nxs_hub.node if self._nxs_hub is not None else None, camera)

    def settled(self, port: str) -> Mapping[str, Any]:
        """What the solve settled on the connection at the NXS Hub's own `port`, by attribute (`lanes`
        and `rate_mbps` on a CSI output): {} where nothing is connected there or the root takes no
        NXS Hub. It is the typed solve's answer, which a settle law reads while it settles
        (`RootView.settled`), and a host can settle a rate below the NXS Hub's row."""
        if self._nxs_hub is None:
            return {}
        end = (self._nxs_hub.node, port)
        return next((dict(edge.solved) for edge in self._view.graph.edges if end in (edge.source, edge.target)), {})

    def feed(self, port: str) -> Optional[Feed]:
        """What feeds the NXS Hub's input `port`: None where nothing does or the root takes no NXS Hub."""
        if self._nxs_hub is None:
            return None
        end = (self._nxs_hub.node, port)
        edge = next((edge for edge in self._view.graph.edges if edge.target == end), None)
        return None if edge is None else Feed(self._view.peer(*end), edge.cable is not None)

    def frame_gap(self) -> Tuple[str, Optional[int]]:
        """The owner's frame gap row of the root's connector, as a declaration names it, and its value
        in microseconds; None where the owner states no such row (`timing.gap_row`)."""
        return gap_row(self._view)

    def lanes(self) -> Optional[Lanes]:
        """The owner's lanes row of the root's connector, with the counts each other connector of the
        owner offers; None where the owner states no such row."""
        owner = self._view.node(self.owner)
        name = f"{self._view.root.port}_lanes"
        row = next((row for row in owner.description.rows if row.name == name), None)
        if row is None:
            return None
        stated = owner.values.get(name)
        others = {connector: offered for connector, offered in connector_lanes(owner.description).items()
                  if connector != self._view.root.port}
        return Lanes(row=name, stated=None if stated is None else int(stated),
                     offered=tuple(int(v) for v in row.values), default=int(row.default), others=others)

    def laws(self) -> Any:
        """The port laws (`PortLaws`): the NXS Hub's, else a lone head's."""
        from nxs.camera.lone import LoneHead

        return self._nxs_hub.laws if self._nxs_hub is not None else LoneHead()

    def _link(self, name: str) -> Link:
        """The link named `name`."""
        return next(link for link in self._links if link.name == name)


def running_mode(solved: Solved, camera: str, declared: Mapping[str, int], row: Any) -> str:
    """The mode the camera node `camera` runs, staged by the block `solved` reads: what `PortView.mode`
    answers for the link it rides. Where no compose plans `solved` or no link carries the camera, no
    law answers: its `mode` row `row`'s value in `declared` by name, else `row`'s default."""
    view = planned_in(solved)
    if view is not None:
        port = PortView.of(view)
        link = next((link.name for link in port.links if link.camera is not None and link.camera.node == camera),
                    None)
        if link is not None:
            return port.mode(link)
    return display(row, int(declared.get(MODE_PARAM, row.default)))


def _members(view: RootView) -> Tuple[Tuple[str, str], ...]:
    """Each `(owner, port)` of the root's connector: its members, else the port itself."""
    owner = view.root.owner
    return tuple((owner, port.name) for port in view.graph.nodes[owner].description.ports
                 if port.name == view.root.port or port.name.startswith(f"{view.root.port}."))


def _feeding(view: RootView) -> Optional[Peer]:
    """The block whose camera stream feeds the owner's connector, as declared; None for none."""
    for owner, port in _members(view):
        peer = view.peer(owner, port)
        if peer is not None and _type(peer) in (PortType.CSI, PortType.CSI_SENSOR):
            return peer
    return None


def _type(peer: Peer) -> int:
    """The type of the peer's own port."""
    return int(peer.description.port(peer.port).type)


def _connector(peer: Peer) -> str:
    """The connector the peer's own port is a member of, the port itself for one of no connector."""
    head = peer.port.rpartition(".")[0]
    port = peer.description.port(head) if head else None
    return head if port is not None and port.type == PortType.CONNECTOR else peer.port


def _is_link(view: RootView, nxs_hub: str, port: Any) -> bool:
    """Whether the NXS Hub's `port` is a GMSL input a source feeds."""
    return (port.type == PortType.GMSL and port.direction == PortDirection.INPUT
            and view.peer(nxs_hub, port.name) is not None)


def _link(view: RootView, nxs_hub: str, port: str) -> Link:
    """The link behind the NXS Hub's `port`: its source, and what the source carries. A source that
    carries no head (a GMSL camera) is the link's camera."""
    source = view.peer(nxs_hub, port)
    pod, camera = _carried(view, _head_peer(view, source)) if head_input(source) else (None, source)
    return Link(port.rpartition(".")[2], port, source, pod, camera, source.left_out)


def _carried(view: RootView, peer: Optional[Peer]) -> Tuple[Optional[Peer], Optional[Peer]]:
    """The NXS Pod and the camera at a head's place: a block that carries a head is the pod, with
    the camera it carries; any other block is the camera."""
    if peer is None or head_input(peer) is None:
        return None, peer
    return peer, _head_peer(view, peer)


def head_input(peer: Peer) -> Optional[str]:
    """The block's input of one sensor's stream, None for a block that carries no head."""
    return next((port.name for port in peer.description.ports
                 if port.type == PortType.CSI_SENSOR and port.direction == PortDirection.INPUT), None)


def _head_peer(view: RootView, peer: Peer) -> Optional[Peer]:
    """The block connected to the head input of `peer`, None for none."""
    return view.peer(peer.node, head_input(peer))


def _declared_mode(camera: Optional[Peer]) -> Optional[str]:
    """The name of the mode the camera declares, None for a camera that declares none."""
    if camera is None or MODE_PARAM not in camera.declared:
        return None
    row = camera.description.row(MODE_PARAM)
    return present(row).labels[list(row.values).index(int(camera.declared[MODE_PARAM]))]


# ── the ways out of a refusal ────────────────────────────────────────────

#: A way out, or the lines one way out takes in order of preference: a set before the declaration that keeps it.
Way = Union[str, Sequence[str]]
#: What a way out says past what it declares or sets: the step after it, or what it locks.
_TAIL = re.compile(r", (?:then .*|which locks? both cameras)$")
#: What joins two parts of one declared way out.
_PARTS = re.compile(r", with | and ")
#: A row a declared way out writes, with its value, none where the reader picks it.
_DECLARED = re.compile(r"nodes\.([\w-]+)\.parameters\.(\w+)(?:: (.+))?")
#: A link a declared way out keeps alone on the port.
_ALONE = re.compile(r"link (\w+) alone")
#: A line a declared way out drops: the end it feeds, then the end that feeds it.
_LINE = re.compile(r"drop ([\w-]+\.[\w.]+) from connections\.([\w-]+\.[\w.]+)")
#: A set a way out runs: its node, then its values.
_SET = re.compile(r"nxs ([\w-]+) set (\w+=\S+(?: \w+=\S+)*)")
#: The describing device's own compose a way out names: the device, then each of its NXS Hub's rows at its value.
_OWN = re.compile(r"compose ([\w-]+) from its own declaration with its NXS Hub's (\w+: \d+(?: and \w+: \d+)*)")
#: A row a declared way out names with no value: its node, then the row.
_Row = Tuple[str, str]
#: The declared way out that drops the row the refusal is placed at.
DROP = "drop the key"
#: The command that reads a port's state, which a refusal left with no way out offers.
DESCRIBE = "nxs describe"
#: Where a judged declaration reads, in a line its refusal heads.
DOCUMENT = "suite.yaml"
#: Set while ways out are judged: a refusal a judged way meets offers its ways as it lists them.
_JUDGING: contextvars.ContextVar = contextvars.ContextVar("judging", default=False)


class InPlace(str):
    """A declared way out that takes a refused set's place: its law states that the row it names owns what the
    set asks (the NXS Hub's `gain` under a camera's `gain`), so the set stays refused once it is declared."""


class _At(NamedTuple):
    """What a refusal's ways out are judged against: the root `view` reads, the place the refusal is at, and
    the places refused beside it in one pass, which their own ways leave to fix."""

    view: RootView
    where: str
    beside: FrozenSet[str]


def composing(view: RootView, ways: Sequence[Way], where: str = "", beside: Iterable[str] = ()) -> List[str]:
    """The ways out of a refusal at `where` of the root `view` reads that pass as the kind they are, in order,
    each of `ways` the first of its lines that passes (`_composes`).

    The describing device's own compose, `compose <device> from its own declaration with its NXS Hub's
    <row>: <value>`, composes the root with the rows the device hands in sent at those values. A declared way
    writes `nodes.<node>.parameters.<row>: <value>`, keeps `link <L> alone`, drops a line,
    `drop <end> from connections.<end>`, or drops the row at `where` (`DROP`), its parts joined by `, with `
    or ` and `. First the root composes on the declaration so written on its own, as `nxs compose` composes it,
    with no live value of any set, since a compose ends every live set. A row it names with no value is judged
    at the value its laws take (`_composed`). Under a refused set (`blocks.set_asked`) the way is one of two
    kinds, which its law states. One that takes the set's place (`InPlace`) names the row that owns what the
    set asks, so the set stays refused, and it takes the first step alone. Any other keeps the set: the same
    set then passes its whole judgement on that declaration, the path the set itself takes (`blocks.Asked`). A
    way that writes a row the set asks at a value the set does not ask is neither kind and is no way out
    (`_unasked`), but under a refusal placed at that row. There the law refuses the asked value itself, and a
    way at another value takes the set's place, but the value the set leaves. A set, `nxs <node> set
    <row>=<value>`, composes with its values laid over the root the port runs, its live values included
    (`_laid`), and a word the node's block takes beside its rows is judged by the block on that root
    (`_set_way`). The owner's block judges each compose, so each way is judged on the owner's rows too. A line of
    neither form stands as it is. Where the pass that refused at `where` refused the places `beside` too, a way
    stands that leaves only those refused.

    A refusal left with no way offers the first declared way that passes beside a way of the refusal it meets
    (`_beside`), else the command that reads the port's state, `nxs describe <port>`. While ways are judged, a
    refusal they meet offers its lines unjudged, and so does a view no compose made, a law read on its own,
    which has no root to compose."""
    lines = [_lines(way) for way in ways]
    every = list(itertools.chain.from_iterable(lines))
    if _JUDGING.get() or not isinstance(view, RootView):
        return every
    token, at = _JUDGING.set(True), _At(view, where, frozenset(beside))
    try:
        kept = [kept for kept in (_first(at, forms) for forms in lines) if kept is not None]
        return kept or _beside(at, every) or [f"{DESCRIBE} {view.root.name}"]
    finally:
        _JUDGING.reset(token)


#: Within it a refusal offers its ways out as it lists them, unjudged: for a caller that reads the value a way
#: names, not whether it composes.
listed = functools.partial(blocks.within, _JUDGING, True)


def _lines(way: Way) -> List[str]:
    """The lines one way out takes, in order of preference."""
    return [way] if isinstance(way, str) else list(way)


def _first(at: _At, forms: Sequence[str]) -> Optional[str]:
    """The first of the lines `forms` of one way out that composes (`_composes`), None for none."""
    return next((line for line in forms if _composes(at, line)), None)


def _composes(at: _At, line: str) -> bool:
    """Whether the way `line` passes on the root `at` judges on (`_compose`), or leaves refused only the places
    refused beside its own. A way that writes a row the set refused asks at another value (`_unasked`) does not."""
    try:
        if _unasked(at, _TAIL.sub("", line)):
            return False
        _compose(at, line)
    except blocks.Refused as refused:
        return bool(at.beside) and {each.where for each in (refused, *refused.also)} <= at.beside
    except (DeclarationError, DescriptionError, KeyError):
        return False

    return True


def _compose(at: _At, line: str) -> None:
    """Compose the root `at` judges on as the way `line` leaves it: `blocks.Refused`, DeclarationError,
    DescriptionError or KeyError where it does not compose, nothing for a line of no form. The describing
    device's own compose with its NXS Hub's rows composes with the rows it hands in sent at their values
    (`described.sent_at`)."""
    core = _TAIL.sub("", line)
    found, own = _SET.fullmatch(core), _OWN.fullmatch(core)
    if found is not None:
        _set_way(at, found[1], found[2].split())
        return
    if own is not None:
        sent = {row: int(value) for row, _sep, value in (part.partition(": ") for part in own[2].split(" and "))}
        roots.compose(at.view.graph, at.view.root,
                      dataclasses.replace(at.view.composition, facts=sent_at(at.view.composition.facts, sent)))
        return
    edits = _edits(at, core)
    if edits is not None:
        _composed(at.view, *edits, keeps=not isinstance(line, InPlace) and not _rewritten(at.view, core))


def _set_way(at: _At, node: str, texts: Sequence[str]) -> None:
    """Compose the root `at` judges on as the set `nxs <node> set <texts>` leaves it: its rows laid over the root
    the port runs (`_laid`), then each word the node's block takes beside its rows (`beside`, the host's
    `auto_exposure` on a camera) judged by the block on that root (`beside_refused`). `blocks.Refused` where
    either refuses, KeyError for a row the node lacks."""
    block = blocks.find(at.view.graph.nodes[node].type)
    words = tuple(getattr(block, "beside", tuple)())
    beside = [text.partition("=") for text in texts if text.partition("=")[0] in words]
    rows = [text for text in texts if text.partition("=")[0] not in words]
    composed = roots.compose(at.view.graph, at.view.root, _laid(at.view, node, rows))
    for word, _sep, value in beside:
        if (refused := block.beside_refused(node, word, value, composed)) is not None:
            raise refused


def _laid(view: RootView, node: str, texts: Sequence[str]) -> Composition:
    """`view`'s composition at the values of the root the port runs, those a set judged lays its own over where
    one is judged (`blocks.set_asked`), with each `<row>=<value>` of `texts` laid over the node `node`'s rows,
    each value in its row's display form. KeyError for a row the node lacks."""
    rows, asked = view.graph.nodes[node].description, blocks.set_asked()
    running = asked.running if asked is not None else view.composition.values
    laid = {name: dict(values) for name, values in running.items()}
    for text in texts:
        name, _sep, value = text.partition("=")
        laid.setdefault(node, {})[name] = parse(rows.row(name), value)

    return dataclasses.replace(view.composition, values=laid)


def _unasked(at: _At, core: str) -> bool:
    """Whether the declared way `core` writes a row the set judged asks (`blocks.set_asked`) at a value the set
    does not ask, which neither keeps the set nor takes its place. Under a refusal placed at that row the law
    refuses the asked value itself, so only the value the set leaves is such a value there (`_left`).
    DescriptionError for a value the row does not take."""
    asked = blocks.set_asked()
    rewritten = _rewritten(at.view, core)
    if asked is None or not rewritten:
        return False
    node = at.view.graph.nodes[asked.node]
    if at.where not in {f"nodes.{asked.node}{ROWS_AT}{row}" for row in asked.values}:
        return True

    return any(value == _left(asked, node, row) for row, value in rewritten.items())


def _rewritten(view: RootView, core: str) -> Dict[str, int]:
    """Each row the set judged asks (`blocks.set_asked`) that the declared way `core` writes at a value the set
    does not ask, with that value. DescriptionError for a value the row does not take."""
    asked = blocks.set_asked()
    if asked is None:
        return {}
    rows = view.graph.nodes[asked.node].description
    written = {row: parse(rows.row(row), text) for row, text in _writes(core, asked.node).items()
               if row in asked.values}

    return {row: value for row, value in written.items() if value != asked.values[row]}


def _writes(core: str, node: str) -> Dict[str, str]:
    """Each row of the node `node` the declared way `core` writes at a value, with the value as written."""
    found = (_DECLARED.fullmatch(part) for part in _PARTS.split(core))

    return {part[2]: part[3] for part in found if part is not None and part[1] == node and part[3] is not None}


def _left(asked: blocks.Asked, node: Any, row: str) -> int:
    """The value of the row `row` of `node` that the set `asked` leaves: the one the port runs, else its declared
    one, else the row's default."""
    running = asked.running.get(asked.node, {})

    return running[row] if row in running else node.values.get(row, node.description.row(row).default)


def _edits(at: _At, core: str) -> Optional[Tuple[Dict[str, Any], Dict[str, _Row]]]:
    """The declaration the declared way `core` writes, as a document (`_document`), and each row it names with no
    value at its place, by the place; None for a way of no declared form (`_edit`)."""
    doc, named = _document(at.view.graph), {}
    if not all(_edit(at, doc, part, named) for part in _PARTS.split(core)):
        return None

    return doc, named


def _edit(at: _At, doc: Dict[str, Any], part: str, named: Dict[str, _Row]) -> bool:
    """Write the part `part` of a declared way into `doc` and each row it names with no value into `named`
    (`_edits`); False for a part of no declared form. A row named with no value is written at its stand-in
    (`_stand_in`)."""
    alone, found, line = _ALONE.fullmatch(part), _DECLARED.fullmatch(part), _LINE.fullmatch(part)
    if alone is not None:
        for node in _others(at.view, alone[1]):
            write.drop(doc, node)
    elif line is not None:
        _unlined(doc, line[2], line[1])
    elif part == DROP and ROWS_AT in at.where:
        node, _sep, row = at.where[len("nodes."):].partition(ROWS_AT)
        doc["nodes"][node].get("parameters", {}).pop(row, None)
    elif found is not None and found[1] in doc["nodes"]:
        node, row, value = found[1], found[2], found[3]
        if value is None:
            named[f"nodes.{node}{ROWS_AT}{row}"] = (node, row)
            value = _stand_in(at.view.graph.nodes[node], row)
        write.add_node(doc, node, doc["nodes"][node]["type"], {row: value})
    else:
        return False

    return True


def _unlined(doc: Dict[str, Any], source: str, target: str) -> None:
    """`doc` without the line from the end `source` into the end `target`, and without `source`'s key where no
    line is left from it."""
    left = [end for end in doc["connections"].get(source, ()) if end != target]
    if left:
        doc["connections"][source] = left
    else:
        doc["connections"].pop(source, None)


def _document(graph: Graph) -> Dict[str, Any]:
    """The declaration `graph` reads, as the document a writer states (`suite.write`): each node's type and its
    parameters as written, and each line of its connections keyed by the end that feeds."""
    lines: Dict[str, List[str]] = {}
    for edge in graph.edges:
        source, target = edge.line
        listed = lines.setdefault(end_text(source), [])
        listed += [] if end_text(target) in listed else [end_text(target)]
    nodes = {name: {"type": node.type, "parameters": dict(node.parameters)} for name, node in graph.nodes.items()}

    return {release_key.KEY: release_key.stated(), "suite": {"name": graph.name}, "nodes": nodes, "connections": lines}


def _composed(view: RootView, doc: Dict[str, Any], named: Dict[str, _Row], keeps: bool) -> None:
    """Compose the root `view` reads on the declaration `doc`, its declaration laws first (`nxs.laws.derive`), in
    the two steps a declared way takes. First on its own, with no live value of any set, as `nxs compose`
    composes it. Then, under a refused set (`blocks.set_asked`) the way keeps (`keeps`), the set's whole
    judgement on that declaration (`blocks.Asked`). A refusal placed at a row the way names with no value, which
    names a value that row takes, writes that value and composes both steps again, each value once."""
    declared, tried, asked = dataclasses.replace(view.composition, values={}), set(), blocks.set_asked()
    judge = asked.judge if asked is not None and keeps else None
    while True:
        try:
            graph = parse_graph(doc, DOCUMENT)
            derive(graph, DOCUMENT)
            roots.compose(graph, view.root, declared)
            if judge is not None:
                judge(graph)
            return
        except blocks.Refused as refused:
            value = _named_value(refused)
            if refused.where not in named or (refused.where, value) in tried or value is None:
                raise
            tried.add((refused.where, value))
            node, row = named[refused.where]
            write.add_node(doc, node, doc["nodes"][node]["type"], {row: value})


def _named_value(refused: blocks.Refused) -> Optional[str]:
    """The value the first way out of `refused` written at its own place names, None for none."""
    head = f"{refused.where}: "

    return next((line[len(head):] for line in refused.alternatives if line.startswith(head)), None)


def _stand_in(node: Any, row: str) -> Any:
    """The value a declared way that names the row `row` of `node` with none is judged at first: the least
    value above 0 the row takes, in its display form."""
    described = node.description.row(row)
    if described.is_range:
        low, _high, step = described.values
        return write.token(described, low if low > 0 else step)

    return write.token(described, next((value for value in described.values if value > 0), described.values[0]))


def _others(view: RootView, link: str) -> Tuple[str, ...]:
    """The nodes on each link of the root `view` reads but `link`, none on a lone head."""
    port = PortView.of(view)
    if port.nxs_hub is None:
        return ()

    return tuple(node for other in port.links if other.name != link
                 for node in view.behind(port.nxs_hub.node, other.port))


def _beside(at: _At, lines: Sequence[str]) -> List[str]:
    """The first declared way of `lines` that passes as the refusal it meets leaves it (`_mended`), of the kind
    the line it mends is; none where no such way passes."""
    for line in lines:
        core = _TAIL.sub("", line)
        if not _declares(core):
            continue
        try:
            _compose(at, line)
        except blocks.Refused as refused:
            mended = (_like(line, text + line[len(core):]) for text in _mended(core, refused))
            if (found := next((text for text in mended if _composes(at, text)), None)) is not None:
                return [found]
        except (DeclarationError, DescriptionError, KeyError):
            continue

    return []


def _like(line: str, text: str) -> str:
    """`text` as the kind of way `line` is: in a set's place where `line` is (`InPlace`)."""
    return InPlace(text) if isinstance(line, InPlace) else text


def _mended(core: str, refused: blocks.Refused) -> Iterator[str]:
    """The declared way `core` with each declared way of the refusal `refused` it meets beside it, worded
    `<way>, with <its way>`."""
    for other in refused.alternatives:
        if _declares(_TAIL.sub("", other)):
            yield f"{core}, with {_TAIL.sub('', other)}"


def _declares(core: str) -> bool:
    """Whether every part of the way `core` is declared (`_edits`)."""
    return all(_ALONE.fullmatch(part) or _DECLARED.fullmatch(part) or _LINE.fullmatch(part) or part == DROP
               for part in _PARTS.split(core))

