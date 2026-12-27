# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""How a node's type finds its block (ADR 0047): the type's own entry point
in the group `nxs.nodes` first, a block or a block's class that describes
itself, then every resolver the families register, of which one may claim
the type with a description or a block. Of the installed blocks that own a
root, the one whose `here` holds claims this machine (`claiming`). The
shipped families load before a vendor's module runs
(`packages.load_families`), and every family on the first type no entry point
names. A description states
the identity pins its block takes, and the family that registers a pin says
how its value reads; `required` is the kernel's own. A hook reads the block
at one of its ports as a `Peer`, its options hook and its compose hook alike."""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import itertools
from typing import Any, Callable, ContextManager, Dict, Iterator, Mapping, Optional, Sequence, Tuple

from nxs import packages
from nxs.packages import Clash

#: A resolver: the description of a type, the second argument what the node declares (its
#: parameters as written, an empty mapping where no node declares the type), None for a type it
#: does not describe.
Resolver = Callable[[str, Mapping[str, Any]], Any]
#: How a pin reads: the declaration's value, where it is written and the block's description, to the
#: value as the graph holds it.
PinReader = Callable[[Any, str, Any], Any]
#: The kernel's own pin: the block must come up, else its root's bring-up refuses. Without it a block
#: that does not come up leaves its root degraded.
REQUIRED = "required"
#: The resolvers, each with the family that registered it (`packages.registrant`) and whether its
#: descriptions are kept.
_RESOLVERS: Dict[Resolver, Tuple[str, bool]] = {}
#: How each pin a description states reads, by the pin's name, with the family that registered it.
_PINS: Dict[str, Tuple[str, PinReader]] = {}


class Deferred(Exception):
    """A resolver's "I cannot tell": its refusal stands unless another resolver claims the type."""


class Busy(Exception):
    """The hold of a root that did not come within its wait, by the system's word for it. A block's `converge` lets it
    through to the caller whose hold it is."""


class Refused(ValueError):
    """What the kernel or a family refuses of a declaration: the whole first line as printed, the
    lines that would make it lawful, each as it prints, and the place that heads the line. A hook
    that judges several places in one pass raises once and carries each further refusal in `also`,
    which the kernel renders in order. ValueError where `where` does not head `text`."""

    def __init__(self, text: str, alternatives=(), where: str = ""):
        if where and not text.startswith(f"{where}: "):
            raise ValueError(f"the place {where} does not head the refusal {text!r}")
        super().__init__(text)
        self.alternatives = list(alternatives)
        self.where = where
        self.also: Tuple[Refused, ...] = ()

    @property
    def fact(self) -> str:
        """The line less the place that heads it: the whole line for a refusal with no place."""
        text = str(self)
        return text[len(self.where) + 2:] if self.where else text


class Undecided(Refused):
    """A refusal where nothing decides the place a seeded node takes: every place holds what the declaration
    names, or no free place takes what the node states. A new declaration ends on it, and a run on a kept
    declaration says it in a line and goes on."""


@dataclasses.dataclass(frozen=True)
class Asked:
    """A set a dry compose or a refusal judges: its node, the values it asks of the node's rows, the values of
    the root as the port runs it, which the set lays them over, and the set's whole judgement on a declaration's
    graph, as its own path takes it with no live value, which raises `Refused` where that path refuses the set
    (None for a set of no value)."""

    node: str
    values: Mapping[str, int]
    running: Mapping[str, Mapping[str, int]]
    judge: Optional[Callable[[Any], None]] = None


#: The set whose dry compose or refusal runs, None outside one (`asking`).
_ASKED: contextvars.ContextVar = contextvars.ContextVar("asked", default=None)


@contextlib.contextmanager
def within(variable: contextvars.ContextVar, value: Any) -> Iterator[None]:
    """Within it the context variable `variable` reads `value`, and after it what it read before."""
    token = variable.set(value)
    try:
        yield
    finally:
        variable.reset(token)


def asking(asked: Asked) -> ContextManager[None]:
    """Within it the composes and the refusals run judge the set `asked`, which a refusal's ways out read
    (`set_asked`). It ends with the set's own judgement, so no composed root carries it."""
    return within(_ASKED, asked)


def set_asked() -> Optional[Asked]:
    """The set the composes and the refusals run judge (`asking`), None outside one."""
    return _ASKED.get()


@dataclasses.dataclass(frozen=True)
class ResourceSeen:
    """A resource as a root last reported it: its name, its state (`up`, `down` or `parked`), since
    when in microseconds, how many times it ran and when it runs next, None for no next run."""

    name: str
    state: str
    since_us: int
    runs: int
    next_ms: Optional[int]


@dataclasses.dataclass(frozen=True)
class StepEnded:
    """The step a root's last report ended at: its name as the executor's line names it after its
    schedule and index (`B.ser remap`), its errno, the refusal it printed (empty for none), the name
    the image gives its schedule and its index in that schedule."""

    step: str
    errno: int
    refusal: str
    schedule: str
    index: int


@dataclasses.dataclass(frozen=True)
class Seen:
    """What a root saw of one node, as a block's report reads it: the node, its rows as declared, its
    slice's state (`read`, `silent` or `none`), its values by name and their age, its resource, the
    step a report ended at here, its consumers' states by row, the node seen at each of its ports, a
    file of the generation by name and CRC-32 (a file a family's law wrote by its name alone, the CRC
    None), whether a resident holds the root, what the root's compose settled at the node's own ports,
    by port (`Composed.attributes`), the name of the root the node was read in, and the reader of the
    bytes its block's runner keeps in the block's record this boot for the block's image
    (`store.block_record`), which answers None for none; None where the root reads no record.

    The node a command names alone (`nxs describe <node>`) is read further, each member None for every
    other node: `cells(rows, array)` reads one cell array (0 LIVE, 1 MIN, 2 MAX, 3 STEP) of the rows
    `rows`, the node's rows in their order from the first it names, as raw words by row name, None where
    the root does not answer it; `refusal` answers the line a set of a row prints now whatever its value,
    None where no such line stands; `loop` is the line of the process that holds the claim of the
    consumer row that serves the node's resource, None where no process holds one or where the node's block
    judges that no loop runs on that resource (`loops`); and `followed` names
    the values each row of the node the root follows takes in the generation's images, the ones a set
    takes, by row, empty where the root follows none of its rows."""

    node: str
    declared: Mapping[str, Any]
    state: str
    values: Mapping[str, int]
    age_ms: int
    resource: Optional[ResourceSeen]
    ended: Optional[StepEnded]
    consumers: Mapping[str, Any]
    peer: Callable[[str], Optional["Seen"]]
    file: Callable[[str, Optional[int]], Optional[bytes]]
    resident: bool
    settled: Mapping[str, Mapping[str, Any]] = dataclasses.field(default_factory=dict)
    root: str = ""
    record: Optional[Callable[[], Optional[bytes]]] = None
    cells: Optional[Callable[[Sequence[str], int], Optional[Mapping[str, int]]]] = None
    refusal: Optional[Callable[[str], Optional[str]]] = None
    loop: Optional[str] = None
    followed: Mapping[str, Tuple[int, ...]] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Report:
    """A block's report of what a root saw of its node: the lines it prints, its findings
    (`nxs.finding.Finding`, which the kernel passes on unread), its fields for a program, and the
    rows it serves at their raw values, by row name. A line that starts with `STEP` is the next
    step of the fact on the line before it."""

    lines: Tuple[str, ...] = ()
    findings: Tuple[Any, ...] = ()
    fields: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    rows: Mapping[str, int] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Frozen:
    """A block's freeze of a node (its optional member `freeze`): the lines it prints,
    whether the node froze, whether it refuses the whole freeze, which then writes nothing, and the rows
    it adopts into the declaration, by node and row name, each as the declaration writes it."""

    lines: Tuple[str, ...] = ()
    ok: bool = True
    refuses: bool = False
    rows: Mapping[str, Mapping[str, Any]] = dataclasses.field(default_factory=dict)


#: How a report's line states the next step of the fact before it, as a finding's text does.
STEP = "  - "
#: The field of a report that states its chip sections, each a title and its rows of a name and a text
#: (`section`), from the values the block's slice holds.
SECTIONS = "sections"
#: The entry of a line a block logs of its own, `<node>: ...`, which no step logged.
OWN = -1


@dataclasses.dataclass(frozen=True)
class Said:
    """One line of a run as the kernel parsed it, as a block's `said` reads it: the node whose block
    took the step, the executor's line, the entry the step ran on that block and its value (`OWN`
    and 0 for a line the block logged of its own), the resource the step serves by the name the
    image gives it (None for none), whether it is a soft step that failed, what was settled at the
    node's own ports by port, the image the block runs by its name (None for none), the root's name,
    and the last line of the node its block kept to the bench before this one (None for none).
    `said` answers the line's words, or None for a line the bench alone reads, and the kernel adds a
    soft step's failure to the words."""

    node: str
    line: str
    program: int
    value: int
    resource: Optional[str]
    soft: bool
    attributes: Mapping[str, Mapping[str, Any]]
    image: Optional[str]
    root: str = ""
    before: Optional[str] = None


@dataclasses.dataclass(frozen=True)
class Beside:
    """A set of a word a node's block takes beside its rows (`beside`), as its `set_beside` reads it: the node,
    the word and the value as typed, the root as the port runs it, the holder's live image else the
    declaration's (`roots.Composed`), the holder's live image alone, None where the port runs its
    generation's (`Holder.live`), the resource the node stands behind as a line names it
    (`<root>/<member>`), the line of the process that holds the claim of the consumer row serving that resource
    (None where none does), and the reader of one cell array of the node's rows by name, which answers None
    where the root does not answer."""

    node: str
    word: str
    value: str
    composed: Any
    live: Any
    where: str
    loop: Optional[str]
    cells: Callable[[Sequence[str], int], Optional[Mapping[str, int]]]


@dataclasses.dataclass(frozen=True)
class Peer:
    """A block connected to one of this block's ports, as the hook sees it: its
    node name, the port of its own, its description, its declared values by
    row name, its pins, whether the composition leaves it out, its laws and
    its values, and nothing of the rig beyond it."""

    node: str
    port: str
    description: Any
    declared: Mapping[str, int] = dataclasses.field(default_factory=dict)
    pins: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    left_out: bool = False

    @property
    def laws(self):
        """The laws the block publishes for compile time (`Description.laws`), None for none."""
        return self.description.laws

    @property
    def values(self):
        """The output values the block names (`Description.values`)."""
        return self.description.values

    def value(self, row: str) -> int:
        """The served value declared for a row, else the row's default."""
        return int(self.declared.get(row, self.description.row(row).default))


def resolver(fn: Resolver, kept: bool = True) -> Resolver:
    """Register `fn` beside the other resolvers, for the family that
    registers (`packages.registrant`). A resolver is its function: the same
    function registered again is one resolver, its first holder's
    (`packages.held_elsewhere`), and two functions are two, whatever their
    names. `kept` False for a resolver whose answer reads `declared` or
    changes while the process runs, which the kernel asks afresh each time."""
    family = packages.registrant()
    if not packages.held_elsewhere(_RESOLVERS, fn, family):
        _RESOLVERS[fn] = (family, kept)
    return fn


def resolve(node_type: str, declared: Optional[Mapping[str, Any]] = None) -> Optional[Tuple[Any, bool]]:
    """The description of `node_type` and whether it is kept: its own entry
    point's block's, else the one claim of every resolver asked with what
    the node declares (`Resolver`), a description, a block's description or
    a refusal it raises. A resolver returns None for a type that is not its
    own. Clash where two claim it. None where none does, and the first
    Deferred where one deferred its refusal. An entry point whose module
    does not import on its own is the families' to load: it is named on
    stderr only where none claims the type (`packages.name_unloaded`)."""
    ep, named, why = _entry(node_type)
    own = _block(named)
    if own is not None:
        return own.describe(), True
    claimed, deferred = _claimed(node_type, declared)
    if claimed is not None:
        found, kept = claimed
        return (found.describe() if _is_block(found) else found), kept
    if why is not None:
        packages.name_unloaded(ep, why)
    if deferred is not None:
        raise deferred
    return None


def _claimed(node_type: str, declared: Optional[Mapping[str, Any]]) -> Tuple[Optional[Tuple[Any, bool]],
                                                                              Optional[Deferred]]:
    """The one resolver claim of `node_type` with whether it is kept, None
    where none claims it, and the first deferral, every family imported
    first. Clash where two claim it, and a claimed refusal raised."""
    packages.load_families()
    claims, deferred = _claims(node_type, declared if declared is not None else {})
    if len(claims) > 1:
        first, second = sorted(_label(fn) for fn in claims)[:2]
        raise Clash(f"{node_type}: two resolvers describe this type, {first} and {second}; a type has one "
                    f"block, so remove or rename one of the two")
    for found, kept in claims.values():
        if isinstance(found, Exception):
            raise found
        return (found, kept), deferred
    return None, deferred


#: Each resolver's claim of a type by the resolver, with whether its descriptions are kept.
Claims = Dict[Resolver, Tuple[Any, bool]]


def _claims(node_type: str, declared: Mapping[str, Any]) -> Tuple[Claims, Optional[Deferred]]:
    """Every resolver's claim of `node_type`, with whether its descriptions
    are kept, and the first deferral."""
    claims, deferred = {}, None
    for fn, (_family, kept) in tuple(_RESOLVERS.items()):
        try:
            found = fn(node_type, declared)
        except Deferred as exc:
            deferred = deferred or exc
            continue
        except Exception as exc:        # noqa: BLE001 (a refusal is the resolver's claim, raised as it is)
            found = exc
        if found is not None:
            claims[fn] = (found, kept)
    return claims, deferred


def _label(fn: Resolver) -> str:
    """A resolver as a refusal names it: its family, then its name."""
    return f"{_RESOLVERS[fn][0]}.{getattr(fn, '__qualname__', repr(fn))}"


def pin(name: str, read: PinReader) -> None:
    """Register how the identity pin `name` reads, for every block whose
    description states it, for the family that registers
    (`packages.registrant`). `read` raises the loader's refusal, or
    Refused. ValueError naming both families where another reader holds
    the pin; the same reader registered again stays its first holder's
    (`packages.held_elsewhere`)."""
    family = packages.registrant()
    held = _PINS.get(name)
    if held is not None and held[1] is not read:
        raise ValueError(f"pin {name}: {family} registers it, and {held[0]} holds it")
    if not packages.held_elsewhere(_PINS, name, family):
        _PINS[name] = (family, read)


def forget(family: str) -> None:
    """Drop every resolver and every pin reader `family` registered (`packages.drop`)."""
    packages.drop(family, _RESOLVERS, _PINS)


def pin_reader(name: str) -> Optional[PinReader]:
    """How the pin `name` reads, the families imported on the first pin
    nobody registered; None for a pin no family registers."""
    if name not in _PINS:
        packages.load_families()
    held = _PINS.get(name)
    return held[1] if held is not None else None


def _true_or_false(value: Any, where: str, block: Any) -> bool:
    if not isinstance(value, bool):
        raise Refused(f"{where}: {REQUIRED} is true or false, got {value!r}", [f"{where}: true"])
    return value


#: The methods a block's class offers (ADR 0047): its description, its choices and its plan.
CONTRACT = ("describe", "options", "compose")


def find(node_type: str, declared: Optional[Mapping[str, Any]] = None) -> Optional[Any]:
    """The block of `node_type`: its own entry point's block (`_block`),
    else the block the one resolver that claims it answers for what the
    node declares (`declared`). None for a type no resolver claims, one a
    resolver defers or describes with a description alone, and an entry
    point that names another object or does not import on its own. Clash
    where two resolvers claim it, and a claimed refusal raised."""
    own = _block(_entry(node_type)[1])
    if own is not None:
        return own
    claimed, _deferred = _claimed(node_type, declared)
    return claimed[0] if claimed is not None and _is_block(claimed[0]) else None


def unanswered(node_type: str) -> Optional[Tuple[str, str]]:
    """What the block of `node_type` says where it does not answer (its optional member `silent`): the fact and the
    one step that finds the cause. None for a block that states neither, whose silence keeps the kernel's words."""
    said = getattr(find(node_type), "silent", None)

    return said() if callable(said) else None


def claiming() -> Optional[Any]:
    """The installed block that owns a root (`roots.OWNS`) and claims this
    machine: the first, in the entry points' order, whose `here` holds for a
    node of the type its entry point names that pins nothing, every block
    that is no fallback (its `fallback` true) before a fallback. None where
    none holds. An entry point that does not import on its own claims
    nothing."""
    named = ((ep.name, _block(packages.imported(ep)[0])) for ep in packages.entry_points())
    owners = [(node_type, block) for node_type, block in named if block is not None and _owns(block)]
    for node_type, block in sorted(owners, key=lambda owner: bool(getattr(owner[1], "fallback", False))):
        if block.here(_bare(node_type, block)):
            return block
    return None


def _owns(block: Any) -> bool:
    """Whether `block` states the members an owner's block states (`roots.OWNS`)."""
    # Imported here: roots imports this module at its top.
    from nxs.roots import OWNS

    return all(callable(getattr(block, member, None)) for member in OWNS)


def _bare(node_type: str, block: Any) -> Any:
    """A node of the type `node_type` and `block`'s description, named for its type, that declares and pins nothing."""
    return _Node(name=node_type, type=node_type, description=block.describe())


@dataclasses.dataclass(frozen=True)
class _Node:
    """A node as an owner's `here` reads one: the fields of a declared node (`suite.nodes.Node`)."""

    name: str
    type: str
    description: Any
    parameters: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    values: Mapping[str, int] = dataclasses.field(default_factory=dict)
    pins: Mapping[str, Any] = dataclasses.field(default_factory=dict)


def member(name: str) -> str:
    """A resource's member: the part of its name after the last dot, the whole name where it has none
    (`gmsl.A` is `A`)."""
    return name.rpartition(".")[2]


def reported(block: Any, seen: Seen, rows: Sequence[Any]) -> Report:
    """What `block` reports of `seen`: its own report (`report(seen)`), else a report that serves
    each row of `rows` (`records.parameters.Parameter`) that is not read-only and that a value of
    its name reads, at that value."""
    report = getattr(block, "report", None)
    if report is not None:
        return report(seen)
    return Report(rows=served(seen, rows))


def first_fact(lines: Sequence[str]) -> Optional[Tuple[str, Tuple[str, ...]]]:
    """The first fact of a report's `lines` and the next steps under it, each without its `STEP`; None
    for lines that state no fact."""
    at = next((i for i, line in enumerate(lines) if not line.startswith(STEP)), None)
    if at is None:
        return None
    steps = itertools.takewhile(lambda line: line.startswith(STEP), lines[at + 1:])

    return lines[at], tuple(step[len(STEP):] for step in steps)


def section(title: str, rows: Sequence[Tuple[str, Optional[str]]]) -> Optional[Dict[str, Any]]:
    """A chip section of a report's `SECTIONS`: its title and each row of `rows` whose text is not None,
    a row its slice holds; None for a section with no such row."""
    held = [[name, text] for name, text in rows if text is not None]

    return {"title": title, "rows": held} if held else None


def served(seen: Seen, rows: Sequence[Any]) -> Dict[str, int]:
    """Each row of `rows` that is not read-only and that a value of `seen` of its name reads, at that
    value: what a block with no report of its own serves."""
    return {row.name: seen.values[row.name] for row in rows if not row.is_read_only and row.name in seen.values}


def _entry(node_type: str) -> Tuple[Any, Optional[Any], Optional[Exception]]:
    """The entry point that names `node_type`, the object it names and why
    its module does not import on its own (`packages.imported`); three
    Nones for a type no entry point names."""
    ep = packages.entry(node_type)
    return (ep, *packages.imported(ep)) if ep is not None else (None, None, None)


def _block(named: Optional[Any]) -> Optional[Any]:
    """The block `named` is: a block itself (`_is_block`), or one of a class
    whose instances are; None for any other object."""
    if isinstance(named, type):
        return named() if all(callable(getattr(named, m, None)) for m in CONTRACT) else None
    return named if _is_block(named) else None


def _is_block(found: Any) -> bool:
    """Whether `found` is a block: no class, and it offers a block's contract (`CONTRACT`)."""
    return not isinstance(found, type) and all(callable(getattr(found, m, None)) for m in CONTRACT)


# The kernel's own pin, held as it imports, before any family can load.
_PINS[REQUIRED] = (__name__, _true_or_false)

__all__ = ["Clash", "Deferred", "Frozen", "OWN", "Peer", "PinReader", "REQUIRED", "Refused", "Report", "Resolver",
           "ResourceSeen", "SECTIONS", "STEP", "Said", "Seen", "StepEnded", "Undecided", "claiming", "find",
           "first_fact", "forget", "member", "pin", "pin_reader", "reported", "resolve", "resolver", "section",
           "served", "unanswered"]
