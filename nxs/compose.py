# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A root's graph image from its blocks' plans (ADR 0047). A block plans itself in plain shapes: its plan, its
programs, each step of a program's order, the named slot that joins an order to the blocks behind a port, the
value a program watches and the resources its block holds. Each is frozen data, and a field a block leaves out
holds nothing.

`nxs.roots` asks each block of a root's tree for its plan and hands the members to `solve`, which numbers them in
the order it is handed them and turns every name into an index of the image. `write` is the one writer of a graph
image's records, and `unsliced` (`nxs.slices`) the one judge of a value past its block's slice."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

from nxs import blocks
from nxs._generated_constants import NxsMap
from nxs.image import compose_graph
from nxs.records import blocks as rb
from nxs.records import connections as rr
from nxs.records import context as rc
from nxs.records import graph as rg
from nxs.records import graph_ports as rgp
from nxs.records import programs as rp
from nxs.records import resources as rres
from nxs.records import schedules as rsch
from nxs.slices import unsliced


@dataclasses.dataclass(frozen=True)
class Step:
    """One run of an entry of the block's runner: the value it takes, and whether its failure lets the order go on
    (`soft`). A step takes at most one of three: `stage`, the row its value is staged into for this run (a name or an
    index, as a plan's staging takes it), `at`, the address it runs at in the value's place, and `kind`, the kind a
    runner's commit runs as. `resource` is the one of its block's own resources it acts for, over its program's, or
    the end `(node, port)` of a resource another block of the root holds there."""

    entry: int
    value: int = 0
    soft: bool = False
    stage: Optional[Union[str, int]] = None
    at: Optional[int] = None
    kind: int = 0
    resource: Optional[Union[str, Tuple[str, str]]] = None


@dataclasses.dataclass(frozen=True)
class Slot:
    """The place in an order where the blocks behind `port` put their fills of the slot `name`, each of their steps
    soft where the slot is."""

    name: str
    port: str
    soft: bool = False


@dataclasses.dataclass(frozen=True)
class Watch:
    """The value a program watches: its edge, how long the edge holds before the program runs, and how many runs it
    takes. `escalate` names the program of the same block, one that acts for no resource, that a second edge inside the
    debounce makes due. `fails` is the failed runs in a row after which the executor parks the program's resource, 0
    for none."""

    value: str
    edge: int
    debounce_ms: int
    limit: int
    escalate: Optional[str] = None
    fails: int = 0


@dataclasses.dataclass(frozen=True)
class Resource:
    """A port of the block programs hold, ready while `ready` is set, `required` as its holder states, named `named`."""

    name: str
    ready: Optional[str] = None
    required: bool = False
    named: Optional[str] = None


@dataclasses.dataclass(frozen=True)
class Program:
    """A program of the block by name, run on `event`: one `entry` of its runner, or an `order` of steps
    and slots. A watched program names its `watch`. A program that acts for one of its block's
    resources names it (`resource`). Its row and its block's own steps in its order run for that
    resource, else for the one its block belongs to. A program that states no order may name the
    `schedule` it runs, one another program's order states, and it runs on a watch or on a call.
    `touches` is what its run holds, the record's bits as they are. An `optional` program whose order
    fills to no step is left out, and one that `runs` in "tool" is no row of the image."""

    name: str
    event: int
    order: Tuple[Union[Step, Slot], ...] = ()
    entry: Optional[int] = None
    watch: Optional[Watch] = None
    resource: Optional[str] = None
    schedule: Optional[str] = None
    touches: int = 0
    optional: bool = False
    runs: str = "root"


@dataclasses.dataclass(frozen=True)
class Plan:
    """What a block puts into its root's image: its runner, its address, the rows it stages (`(row, value)` each, a
    row by its name in its description or by the runner's index), the resources it holds, its programs, and what it
    fills into each named slot, its own steps and the slots the blocks behind its ports fill. `image` is the image
    its runner runs, by name and CRC-32, `entry_row` the row a step's entry is staged into, None for a runner that
    reads the entry. `files` holds each file it names by name and CRC-32, `entries` its entry names, `consumers`,
    `needs` and `lines` (which compose says) what the kernel collects in tree order and never reads. `parts` are
    blocks beside its own, `(name, runner, address)` each, which the solver lays right after it and plans no more.
    `offers` holds by output port what each consumer of it is handed, the kernel reading its resource key alone."""

    runner: str
    address: int = 0
    staging: Tuple[Tuple[Union[str, int], int], ...] = ()
    resources: Tuple[Resource, ...] = ()
    programs: Tuple[Program, ...] = ()
    fills: Mapping[str, Tuple[Union[Step, Slot], ...]] = dataclasses.field(default_factory=dict, hash=False)
    image: Optional[Tuple[str, int]] = None
    entry_row: Optional[Union[str, int]] = None
    files: Mapping[Tuple[str, int], bytes] = dataclasses.field(default_factory=dict, hash=False)
    entries: Mapping[int, str] = dataclasses.field(default_factory=dict, hash=False)
    consumers: Tuple[Any, ...] = ()
    needs: Tuple[Any, ...] = ()
    parts: Tuple[Tuple[str, str, int], ...] = ()
    offers: Mapping[str, Mapping[str, Any]] = dataclasses.field(default_factory=dict, hash=False)
    lines: Tuple[str, ...] = ()


def passes(plan: Plan, slot: Slot) -> bool:
    """Whether `plan` names `slot` for the blocks behind its port: the one test of `Solved.asked` and the solver's. A
    slot is named by its name and its port, in the order of a program the image holds or in a fill."""
    orders = [program.order for program in _rowed(plan)] + list(plan.fills.values())
    return any(isinstance(item, Slot) and (item.name, item.port) == (slot.name, slot.port)
               for order in orders for item in order)


@dataclasses.dataclass(frozen=True)
class Rows:
    """The rows of a graph image, each block by its index in `blocks`, the CSI outputs of its blocks in `ports`."""

    blocks: Tuple[rb.GraphBlock, ...] = ()
    resources: Tuple[rres.Resource, ...] = ()
    schedules: Tuple[rsch.Schedule, ...] = ()
    programs: Tuple[rp.GraphProgram, ...] = ()
    connections: Tuple[rr.Connection, ...] = ()
    ports: Tuple[rgp.GraphPort, ...] = ()


def write(name: str, source: str, rows: Rows, image_of: Optional[rg.ImageOf] = None) -> bytes:
    """The graph image named `name` that holds `rows`: the digest of `source`, the declaration it compiles, then its
    blocks, resources, schedules and programs, its connections where it has any, and its blocks' CSI outputs where
    they have any. `image_of` serves each image a block names, so a step's entry and a staged value are held to it.
    RecordError and CompileError name what a record or the image refuses, and reach the caller."""
    records = [(rg.GRAPH_SOURCE, rg.encode_source(rg.GraphSource(
                   digest=rg.declaration_digest(source.encode())), name)),
               (rb.GRAPH_BLOCKS, rb.encode_blocks(rows.blocks, name)),
               (rres.GRAPH_RESOURCES, rres.encode_resources(rows.resources, name)),
               (rsch.GRAPH_SCHEDULES, rsch.encode_schedules(rows.schedules, name)),
               (rp.GRAPH_PROGRAMS, rp.encode_programs(rows.programs, name))]
    if rows.connections:
        records.append((rr.GRAPH_CONNECTIONS, rr.encode_connections(rows.connections, name)))
    if rows.ports:
        records.append((rgp.GRAPH_PORTS, rgp.encode_ports(rows.ports, name)))
    return compose_graph(records, name, image_of)


def with_csi_outputs(view: Any, rows: Rows) -> Rows:
    """`rows` with the GRAPH_PORTS rows of their image, which the root `view` (`nxs.roots.RootView`) composes: one for
    each output port of type `CSI` of each block of its tree, connected or not, in the blocks' order, then each
    block's port order. Its lanes and its lane rate are the ones the typed solve settled on the output's
    connection, the source `nxs_hubs.pixelmate.csi` reads, else the ones the block's rows state (`_stated`), 0
    for neither."""
    out: List[rgp.GraphPort] = []
    for block in (b for b in rows.blocks if b.name in view.tree):
        node = view.node(block.name)
        for port in node.description.ports:
            if port.type != NxsMap.PortType.CSI or port.direction != NxsMap.PortDirection.OUTPUT:
                continue
            end = (block.name, port.name)
            settled = next((dict(e.solved) for e in view.graph.edges if end in (e.source, e.target)), {})
            rows_of = node.description.attributes(port.name)
            out.append(rgp.GraphPort(block.block, port.name, _stated(node, settled, rows_of, "lanes"),
                                     _stated(node, settled, rows_of, "rate_mbps")))
    return dataclasses.replace(rows, ports=tuple(out))


def _stated(node: Any, settled: Mapping[str, Any], rows_of: Mapping[str, Any], attribute: str) -> int:
    """`attribute` of an output as `with_csi_outputs` takes it: settled on its connection, else its block's row at the
    declared value or the row's default, else 0."""
    if attribute in settled:
        return int(settled[attribute])
    row = rows_of.get(attribute)
    return int(node.values.get(row.name, row.default)) if row is not None else 0


#: One end of a connection: a node's name and its port's.
End = Tuple[str, str]


@dataclasses.dataclass(frozen=True)
class Composed:
    """A root's graph image under the root's name, and what the image does not say of each block, by its node's name:
    its slice with the values a status read packs there, and its rows by name in their order."""

    name: str
    image: bytes
    slices: Mapping[str, rc.Block] = dataclasses.field(default_factory=dict, hash=False)
    rows: Mapping[str, Tuple[str, ...]] = dataclasses.field(default_factory=dict, hash=False)


#: A law a block's hook read: its own port, the node whose laws it read and that node's port.
Law = Tuple[str, str, str]
#: A value connection: the end that feeds and the end it feeds.
Copy = Tuple[End, End]


@dataclasses.dataclass(frozen=True)
class Member:
    """One block of a root that plans something, as `solve` takes it: its node (a name, a type, its pins and a
    description of ports, values and rows), the member it hangs from and that member's port, None for the owner, its
    plan, and each law its hook read."""

    node: Any
    above: Optional[str]
    through: Optional[str]
    plan: Plan
    laws: Tuple[Law, ...] = ()


@dataclasses.dataclass(frozen=True)
class _Member:
    """A `Member` at its index in the image."""

    node: Any
    index: int
    above: Optional[str]
    through: Optional[str]
    plan: Plan
    laws: Tuple[Law, ...]


def _at(names: Sequence[str], name: str, what: str, m: _Member) -> int:
    """The index of `name` among `names`. LookupError names the block whose plan states a word its description does not
    hold: its package's defect, not the declaration's."""
    if name not in names:
        raise LookupError(f"{m.node.name}: its plan names the {what} {name}, and {m.node.type} has "
                          f"{', '.join(names) or 'none'}")
    return list(names).index(name)


def _held(members: Mapping[str, _Member]) -> Tuple[List[rres.Resource], Dict[End, int]]:
    """The image's resources in tree order, each by its stated name else its port, and its row by block and port."""
    rows: List[rres.Resource] = []
    row_of: Dict[End, int] = {}
    for name, m in members.items():
        values = [v.name for v in m.node.description.values]
        for held in m.plan.resources:
            _at([p.name for p in m.node.description.ports], held.name, "port", m)
            row_of[(name, held.name)] = len(rows)
            rows.append(rres.Resource(block=m.index, name=held.named or held.name, required=held.required,
                                      ready=_at(values, held.ready, "value", m) if held.ready is not None else None))
    return rows, row_of


def _belongs(members: Mapping[str, _Member], row_of: Mapping[End, int], name: str) -> Optional[int]:
    """The resource `name` belongs to: the nearest port above it that a plan holds, None for none. Refused for a block
    that holds a resource and belongs to one, since the executor runs resources one level deep."""
    m = members[name]
    while m.above is not None:
        if (m.above, m.through) in row_of:
            _alone(members[name], m.above, m.through)
            return row_of[(m.above, m.through)]
        m = members[m.above]
    return None


def _alone(m: _Member, holder: str, port: str) -> None:
    """Refused where `m`, which belongs to the resource `holder` holds at `port`, holds one of its own."""
    if m.plan.resources:
        raise blocks.Refused(f"nodes.{m.node.name}: {m.node.type} holds the resource {m.plan.resources[0].name}, "
                             f"and it belongs to the resource {holder} holds at {holder}.{port}: a resource holds "
                             f"no resource", [f"drop nodes.{m.node.name}"])


@dataclasses.dataclass(frozen=True)
class _Indices:
    """What the rows name by index: the members, each resource's row by its block and name, and the resource each
    member belongs to."""

    members: Mapping[str, _Member]
    row_of: Mapping[End, int]
    belongs: Mapping[str, Optional[int]]


def solve(planned: Sequence[Member], copies: Sequence[Copy] = (), rides: Optional[Mapping[str, str]] = None) -> Rows:
    """The image's rows from the blocks' plans, each block numbered by its place in `planned`, the owner first: the
    resources, each one required where its holder states it or a block that belongs to it pins `required`, the blocks
    with their staging by row, the connections (`copies`, then each law a member read), the schedules and the programs,
    judged in that order. `rides` names the root each node of the tree rides, members or not. Each part a plan states
    is a member of its own right after it (`_laid`). The members are one tree in tree order (`_rooted`)."""
    planned = _laid(planned)
    _rooted(planned)
    members = {m.node.name: _Member(m.node, index, m.above, m.through, m.plan, m.laws)
               for index, m in enumerate(planned)}
    rides = rides or {}
    resources, row_of = _held(members)
    at = _Indices(members, row_of, {name: _belongs(members, row_of, name) for name in members})
    for name, m in members.items():
        if m.node.pins.get(blocks.REQUIRED) and at.belongs[name] is not None:
            resources[at.belongs[name]] = dataclasses.replace(resources[at.belongs[name]], required=True)
    table = tuple(_block(m, at.belongs[name]) for name, m in members.items())
    connections = tuple(_connections(copies, members, rides))
    schedules, kept = _schedules(at)
    index = {name: i for i, name in enumerate(schedules)}
    programs = [_program(copies, at, index, name, program) for name, program in kept]
    return Rows(table, tuple(resources), tuple(rsch.Schedule(name, tuple(steps)) for name, steps in schedules.items()),
                tuple(_escalated(at, kept, programs)), connections)


#: A part's description as `solve` reads one: no ports, values or rows.
_BARE = SimpleNamespace(ports=(), values=(), rows=())


def _laid(planned: Sequence[Member]) -> List[Member]:
    """`planned` with each part of a member's plan as a member right after it, in the plan's order: a node of its name
    with its runner as its type, no pins and `_BARE`, hanging from its member at no port, so it belongs to the
    resource its member belongs to, and planning its runner at its address."""
    out: List[Member] = []
    for m in planned:
        out.append(m)
        out += [Member(SimpleNamespace(name=name, type=runner, pins={}, description=_BARE), m.node.name, None,
                       Plan(runner=runner, address=int(address))) for name, runner, address in m.plan.parts]
    return out


def _rooted(planned: Sequence[Member]) -> None:
    """Hold `planned` to one tree in tree order: one member of each name, the first, the owner, hanging from none, and
    every other from a member before it. LookupError names the member that breaks it: its family's defect."""
    names = {m.node.name for m in planned}
    seen: Dict[str, int] = {}
    for place, m in enumerate(planned):
        name = m.node.name
        if name in seen:
            raise LookupError(f"{name}: the root states two members of this name, at places {seen[name]} and {place}")
        if place == 0 and m.above is not None:
            raise LookupError(f"{name}: it is the owner, the first member, and hangs from {m.above}")
        if place > 0 and m.above is None:
            raise LookupError(f"{name}: it hangs from no member, and only the owner, {planned[0].node.name}, does")
        if place > 0 and m.above not in seen:
            where = "is not a member before it" if m.above in names else "is no member of the root"
            raise LookupError(f"{name}: it hangs from {m.above}, which {where}")
        seen[name] = place


def _block(m: _Member, resource: Optional[int]) -> rb.GraphBlock:
    """One block's row, a member's or a part's (`_laid`): its runner, its address, the resource it belongs to, its
    image, its staging and its entry row."""
    image, crc = m.plan.image if m.plan.image is not None else ("", 0)
    return rb.GraphBlock(
        block=m.index, name=m.node.name, runner=m.plan.runner, addr=int(m.plan.address), resource=resource,
        image=image, image_crc=int(crc), staging=tuple((_staged(m, row), int(value)) for row, value in m.plan.staging),
        entry_param=_staged(m, m.plan.entry_row) if m.plan.entry_row is not None else None)


def _escalated(at: _Indices, kept: Sequence[Tuple[str, Program]],
               programs: Sequence[rp.GraphProgram]) -> List[rp.GraphProgram]:
    """`programs`, the rows of the programs `kept`, with each escalating watch's row: the first row of the same block
    that carries the name and acts for no resource. LookupError for a name no such row carries: its package's
    defect."""
    out = list(programs)
    for i, (name, program) in enumerate(kept):
        word = program.watch.escalate if program.watch is not None else None
        if word is None:
            continue
        m = at.members[name]
        found = [j for j, row in enumerate(programs)
                 if row.block == m.index and row.name == word and row.resource is None]
        if not found:
            raise LookupError(f"{name}: its plan escalates {program.name} to the program {word}, and {m.node.type} "
                              f"states none of that name for no resource")
        out[i] = dataclasses.replace(out[i], escalate=found[0])
    return out


def _staged(m: _Member, row: Union[str, int]) -> int:
    """The index a staged row names: an int is the runner's index itself, a name that row's in the description."""
    if isinstance(row, int):
        return row
    return _at([r.name for r in m.node.description.rows], row, "row", m)


def _resource(at: _Indices, name: str, program: Optional[Program], step: Optional[Step] = None) -> Optional[int]:
    """The row of the resource a row of `name` runs for, a program's row or a step alike: the one `step` names, else
    the one `program` acts for, each one of its block's own, else the one its block belongs to; None for neither. A
    step that names an end `(node, port)` runs for the root's row of the resource held there (`_held_at`)."""
    word = step.resource if step is not None and step.resource is not None else (
        program.resource if program is not None else None)
    if word is None:
        return at.belongs[name]
    if isinstance(word, tuple):
        return _held_at(at, name, word)
    m = at.members[name]
    _at([held.name for held in m.plan.resources], word, "resource", m)
    return at.row_of[(name, word)]


def _held_at(at: _Indices, name: str, end: End) -> int:
    """The root's row of the resource held at `end`, a step of `name` names. LookupError names `name`'s plan where the
    end's node is no node of the root, or holds no resource at that port: its package's defect."""
    node, port = end
    if end in at.row_of:
        return at.row_of[end]
    if node not in at.members:
        raise LookupError(f"{name}: its plan names the resource at {node}.{port}, and {node} is no node of the root")
    raise LookupError(f"{name}: its plan names the resource at {node}.{port}, and {node} holds none at {port}")


def _rowed(plan: Plan) -> Tuple[Program, ...]:
    """The programs of `plan` the image holds: each but one the tool runs."""
    return tuple(program for program in plan.programs if program.runs != "tool")


def _schedules(at: _Indices) -> Tuple[Dict[str, List[rsch.Step]], List[Tuple[str, Program]]]:
    """The schedule of each ordered program's name, the orders of that name in tree order with every slot filled, and
    the programs that are rows, each with its block's name: an optional order that fills to no step is left out.
    Refused for a second order of a name that would run its schedule twice (`_once`), and for a fill no order
    collects."""
    out: Dict[str, List[rsch.Step]] = {}
    stated: Dict[str, List[Tuple[str, Optional[int]]]] = {}
    collected: set = set()
    left: Dict[Tuple[str, int], str] = {}
    for name, m in at.members.items():
        for i, program in enumerate(_rowed(m.plan)):
            steps = _ordered(at, name, program, program.order, collected)
            if program.order and program.optional and not steps:
                left[(name, i)] = program.name
            elif program.order:
                _once(at, stated, m, program)
                out.setdefault(program.name, []).extend(steps)
    kept = _kept(at, out, left)
    _collected(at, collected)
    return out, kept


def _collected(at: _Indices, collected: Set[Tuple[str, str]]) -> None:
    """Refused for a fill of a member that no order collects."""
    for name, m in at.members.items():
        for slot in m.plan.fills:
            if (name, slot) not in collected:
                raise blocks.Refused(f"nodes.{name}: {m.node.type} fills the slot {slot}, and no program's order "
                                     f"names that slot above it")


def _kept(at: _Indices, schedules: Mapping[str, Any],
          left: Mapping[Tuple[str, int], str]) -> List[Tuple[str, Program]]:
    """The programs that are rows, in the members' order, each with its block's name: each the tool does not run, but
    an order `left` out and a row of a schedule that only such orders state (`_named`)."""
    gone = set(left.values()) - set(schedules)
    return [(name, program) for name, m in at.members.items() for i, program in enumerate(_rowed(m.plan))
            if (name, i) not in left and _named(schedules, gone, m, program)]


def _named(schedules: Mapping[str, Any], gone: Set[str], m: _Member, program: Program) -> bool:
    """Whether a program's row stays, held to the rule of a row that names the schedule it runs: it stays unless only
    orders left out state that schedule (`gone`). The executor runs a schedule once more for each row of the bring-up,
    the tick or the park that names it, and a watch's or a call's row on its own edge or call. LookupError for a row
    that states an order or an entry too, for a schedule no order of the root states, and for a row of any other
    event: its package's defect."""
    if program.schedule is None:
        return True
    head = f"{m.node.name}: its plan has the program {program.name} run the schedule {program.schedule}"
    if program.order or program.entry is not None:
        raise LookupError(f"{head} and states an order or an entry of its own")
    if program.schedule not in schedules and program.schedule not in gone:
        raise LookupError(f"{head}, and no program of its root states that order")
    if int(program.event) not in (rp.Event.FORCED, rp.Event.WITNESS):
        raise LookupError(f"{head} on {rp.Event._NAMES[int(program.event)].lower()}, where the schedule would run "
                          f"once more: such a row runs on a watch or on a call")
    return program.schedule not in gone


def _once(at: _Indices, stated: Dict[str, List[Tuple[str, Optional[int]]]], m: _Member, program: Program) -> None:
    """Enter `m`'s ordered `program` into `stated`, by its name, with the resource its row runs for (`_resource`). The
    executor runs a schedule whole once for each program row that names it, confined to the row's resource where it
    names one. So the programs of one name with an order are one for no resource, or each for a resource of its own.
    Refused naming the later block, its one alternative to drop it. LookupError where the earlier is the same block's:
    its package's defect."""
    row = _resource(at, m.node.name, program)
    named = {held: end[1] for end, held in at.row_of.items()}
    for earlier, before in stated.setdefault(program.name, []):
        if None in (before, row) or before == row:
            if earlier == m.node.name:
                raise _defect(m, program, named.get(before), named.get(row))
            raise blocks.Refused(_twice(m, program, earlier, named.get(before), named.get(row)),
                                 [f"drop nodes.{m.node.name}"])
    stated[program.name].append((m.node.name, row))


def _defect(m: _Member, program: Program, before: Optional[str], now: Optional[str]) -> LookupError:
    """The defect of `m`'s plan that states `program` with an order twice, for the resources `before` and `now`."""
    both = f"both for {_each(now)}" if before == now else f"one for {_each(before)} and one for {_each(now)}"
    return LookupError(f"{m.node.name}: its plan states the program {program.name} with two orders, {both}")


def _each(resource: Optional[str]) -> str:
    """A resource as a defect names it."""
    return f"the resource {resource}" if resource is not None else "no resource"


def _twice(m: _Member, program: Program, earlier: str, resource: Optional[str], now: Optional[str]) -> str:
    """The refusal of `m`'s ordered `program`, which runs for `now`, beside `earlier`'s of its name, which runs for
    `resource`."""
    head = f"nodes.{m.node.name}: {m.node.type} states the program {program.name} with an order"
    if now is None and resource is None:
        return (f"{head}, as nodes.{earlier} does, and neither acts for a resource: the schedule {program.name} "
                f"would run once for each")
    if now == resource:
        return (f"{head}, as nodes.{earlier} does, and both act for the resource {resource}: the schedule "
                f"{program.name} would run twice")
    return (f"{head} for {now or 'no resource'}, as nodes.{earlier} does for "
            f"{resource or 'no resource'}: {program.name} would run whole and again for {now or resource}")


def _ordered(at: _Indices, name: str, program: Optional[Program], order: Sequence[Union[Step, Slot]],
             collected: set, soft: bool = False) -> List[rsch.Step]:
    """`name`'s `order`, of `program` or of a fill where it is None, as steps: each of its own for the resource it runs
    for (`_resource`), and each slot as the fills behind its port. `soft` makes each step soft, as the slot that takes
    the fill states."""
    m = at.members[name]
    out: List[rsch.Step] = []
    for item in order:
        if isinstance(item, Slot):
            _at([p.name for p in m.node.description.ports], item.port, "port", m)
            out += _filled(at, name, item.name, item.port, collected, soft or item.soft)
            continue
        resource = _resource(at, name, program, item)
        out.append(_step(m, item, rsch.NONE if resource is None else resource, soft))
    return out


def _step(m: _Member, step: Step, resource: int, soft: bool) -> rsch.Step:
    """One step's row: its value staged into a row, or its run address in the value's place, or the kind its commit
    runs as (`_one_of`)."""
    _one_of(m, step)
    override = (_staged(m, step.stage), 0) if step.stage is not None else None
    flags = rsch.step_flags(override, soft=soft or step.soft, at=step.at is not None, kind=step.kind or None)
    return rsch.Step(block=m.index, entry=int(step.entry), resource=resource, flags=flags,
                     value=int(step.at) if step.at is not None else int(step.value))


def _one_of(m: _Member, step: Step) -> None:
    """LookupError for a step that states two of a staged row, an address and a kind, and for one that runs at an
    address and states a value, which the address takes the place of: its package's defect."""
    if sum((step.stage is not None, step.at is not None, bool(step.kind))) > 1:
        raise LookupError(f"{m.node.name}: its plan has the step {step.entry} stage a row, run at an address or "
                          f"commit as a kind, and a step takes one of them")
    if step.at is not None and step.value:
        raise LookupError(f"{m.node.name}: its plan has the step {step.entry} run at the address {step.at} with the "
                          f"value {step.value}, and the address takes the value's place")


def _filled(at: _Indices, above: str, slot: str, through: Optional[str], collected: set,
            soft: bool = False) -> List[rsch.Step]:
    """The fills of `slot` from the nearest blocks behind `above`, behind its port `through` alone where it names one:
    a block that fills the slot answers for the blocks behind it, and one that does not passes the slot to the blocks
    behind all its ports."""
    out: List[rsch.Step] = []
    for name, m in at.members.items():
        if m.above != above or (through is not None and m.through != through):
            continue
        if slot in m.plan.fills:
            collected.add((name, slot))
            out += _ordered(at, name, None, m.plan.fills[slot], collected, soft)
        else:
            out += _filled(at, name, slot, None, collected, soft)
    return out


def _program(copies: Sequence[Copy], at: _Indices, index: Mapping[str, int], name: str,
             program: Program) -> rp.GraphProgram:
    """One program's row: the schedule of its order, the one it names or its entry, its resource, what it watches, the
    failed runs that park its resource and what it holds."""
    m = at.members[name]
    watch = program.watch
    block, value = _watched(copies, at.members, name, program) if watch is not None else (None, None)
    schedule = program.name if program.order else program.schedule
    return rp.GraphProgram(
        block=m.index, name=program.name, schedule=index[schedule] if schedule is not None else None,
        entry=program.entry, event=int(program.event), watch_block=block, watch_value=value,
        edge=int(watch.edge) if watch is not None else rp.Edge.FALL,
        debounce_ms=int(watch.debounce_ms) if watch is not None else 0,
        limit=int(watch.limit) if watch is not None else 0, touches=int(program.touches),
        resource=_resource(at, name, program), fails=int(watch.fails) if watch is not None else 0)


def _watched(copies: Sequence[Copy], members: Mapping[str, _Member], name: str, program: Program) -> Tuple[int, int]:
    """The block and the row of its values a program watches: the block's own value of that name, else the value that
    feeds its input of that name (`copies`). Refused for an input no value connection of the root feeds."""
    word = program.watch.value
    own = [v.name for v in members[name].node.description.values]
    if word in own:
        return members[name].index, own.index(word)
    source = next((feeds for feeds, fed in copies if tuple(fed) == (name, word)), None)
    if source is None or source[0] not in members:
        raise blocks.Refused(f"nodes.{name}: its program {program.name} watches {word}, and no value connection "
                             f"of its root feeds {name}.{word}")
    feeder = members[source[0]]
    return feeder.index, _at([v.name for v in feeder.node.description.values], source[1], "value", feeder)


def _connections(copies: Sequence[Copy], members: Mapping[str, _Member],
                 rides: Mapping[str, str]) -> List[rr.Connection]:
    """The image's connections: each value connection between two blocks of the tree in the order of `copies`, then
    each member's laws of a block of the tree, one row for each, by the place of the block it read."""
    out = [_copied(members, rides, feeds, fed) for feeds, fed in copies]
    for m in members.values():
        read = dict.fromkeys((members[node].index, theirs, port) for port, node, theirs in m.laws if node in members)
        out += [rr.Connection(peer, theirs, m.index, port, rr.ConnectionKind.LAW)
                for peer, theirs, port in sorted(read, key=lambda law: law[0])]
    return [row for row in out if row is not None]


def _copied(members: Mapping[str, _Member], rides: Mapping[str, str], feeds: End, fed: End) -> Optional[rr.Connection]:
    """The row of a value connection between two blocks of the tree, None for one that joins none of them. Refused for
    one with a single end at a block, naming the other end as a node that rides the root and plans nothing, or as one
    outside the root."""
    inside = [end[0] for end in (feeds, fed) if end[0] in members]
    if not inside:
        return None
    if len(inside) == 1:
        other = fed[0] if feeds[0] in members else feeds[0]
        fact = (f"{other} rides {rides[other]} and plans nothing" if other in rides
                else f"{other} is outside the root {inside[0]} rides: a value is copied inside one root")
        line = f"connections.{'.'.join(feeds)}"
        raise blocks.Refused(f"{line}: {'.'.join(feeds)} feeds {'.'.join(fed)}, and {fact}", [f"drop {line}"])
    return rr.Connection(members[feeds[0]].index, feeds[1], members[fed[0]].index, fed[1], rr.ConnectionKind.VALUE)


__all__ = ["Composed", "Member", "Plan", "Program", "Resource", "Rows", "Slot", "Step", "Watch", "solve", "unsliced",
           "with_csi_outputs", "write"]
