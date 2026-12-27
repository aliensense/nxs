# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The families' laws (ADR 0047): what a family holds of a whole
declaration, beyond what one connection states, and what it settles, keeps
and finds for one root or one open hold. A family's import registers each law (`declaration`,
`settle`, `files`, `scan`, `sweep`), one settle, files, scan and sweep law each. Once a declaration's own laws hold, the loader
asks every declaration law once with the graph and the place a refusal names
(`derive`), in the order `packages.families` lists the families, the
tree's first, whichever module imported a family first. A law reads
the graph and the running machine through its own family's code, and
changes neither. It refuses by raising the loader's refusal or
`blocks.Refused`, the place at the head of its text. A declaration law
returns None, which derives nothing, or the facts it registered by name.
The kernel asks the files, scan and sweep laws in the same order and lays their
answers together: a value two families state otherwise at one place, a
file two families lay, and a list two families sweep, is their defect, a ValueError naming both. It asks
each files law once per generation, with the graph and every root's
Composed, and answers each file with the family that lays it (`LawFile`).
It runs the settle laws family by family, a family after every family it
builds on, each over every root of the declaration before the next starts
(`settled`)."""

from __future__ import annotations

import contextvars
import dataclasses
from typing import (Any, Callable, Collection, ContextManager, Dict, List, Mapping, Optional, Protocol, Sequence,
                    Tuple, runtime_checkable)

from nxs import blocks, packages

#: A law: the graph (`nxs.suite.nodes.Graph`) and the place a refusal names, to None or the facts it derives.
Law = Callable[[Any, str], Optional[Mapping[str, Any]]]
#: The kinds of law, each registered by its own call: `declaration`, `settle`, `files`, `scan`, `sweep`.
_DECLARATION, _SETTLE, _FILES, _SCAN, _SWEEP = "declaration", "settle", "files", "scan", "sweep"
#: The laws by their kind and function, each with the family that registered it (`packages.registrant`),
#: the facts it derives and the families it builds on.
_LAWS: Dict[Tuple[str, Callable[..., Any]], Tuple[str, Tuple[str, ...], Tuple[str, ...]]] = {}
#: Whether a scan law asked now may change the rig, by a trial that uploads a personality or joins a resource:
#: a dry run's scan may not (`dry`).
_TRYING: contextvars.ContextVar[bool] = contextvars.ContextVar("nxs_laws_trying", default=True)
#: The read of the roots that run beside a scan, by name: a scan law changes nothing a running root's stream
#: needs (`beside`).
_RUNNING: contextvars.ContextVar[Callable[[], Collection[str]]] = contextvars.ContextVar("nxs_laws_running",
                                                                                         default=frozenset)
#: The family whose law derives each fact, by the fact's name.
_FACTS: Dict[str, Tuple[str]] = {}
#: A law as the kernel asks it: its family, its function and the facts it derives.
_Asked = Tuple[str, Callable[..., Any], Tuple[str, ...]]


def declaration(fn: Law, derives: Tuple[str, ...] = ()) -> Law:
    """Register `fn` as a law of every declaration, deriving the facts
    `derives` names, for the family that registers (`packages.registrant`).
    A law is its function: the same function registered again is one law,
    its first holder's with its facts (`packages.held_elsewhere`), and two
    functions are two, whatever their names. ValueError naming both
    families where another family's law holds one of the facts; the same
    family registering again replaces its own. The shipped families load
    first (`packages.load_families`), so a newcomer is the refused side."""
    family = packages.registrant()
    if packages.held_elsewhere(_LAWS, (_DECLARATION, fn), family):
        return fn
    for fact in derives:
        held = _FACTS.get(fact)
        if held is not None and held[0] != family:
            raise ValueError(f"fact {fact}: {family} registers it, and {held[0]} holds it")
    _FACTS.update({fact: (family,) for fact in derives})
    _LAWS[(_DECLARATION, fn)] = (family, tuple(derives), ())
    return fn


def forget(family: str) -> None:
    """Drop every law `family` registered and the facts they derive (`packages.drop`)."""
    packages.drop(family, _LAWS, _FACTS)


def holder(fact: str) -> Optional[str]:
    """The family whose law derives `fact`, None for a fact no law derives."""
    held = _FACTS.get(fact)
    return held[0] if held is not None else None


def derive(graph: Any, where: str) -> Dict[str, Any]:
    """Ask every law of `graph`, each once, the families imported first
    (`packages.load_families`) and their laws in the families' order
    (`_asked`): the facts the laws derive, each by the name its law
    registered, none of a law that returns None. A refusal, and any failure
    of a law, propagates as it is raised."""
    packages.load_families()
    facts: Dict[str, Any] = {}
    for _family, law, derives in _asked(_DECLARATION):
        answer = law(graph, where)
        facts.update({fact: answer[fact] for fact in derives} if answer is not None else {})
    return facts


#: One end of a connection: a node's name and its port's.
_End = Tuple[str, str]


@dataclasses.dataclass(frozen=True)
class Settled:
    """What a family's settle law settles for one composition: by a node's own port the attributes
    its port types settle there, the root facts it derives, the value connections its port types
    carry undeclared, each variant's values by its key, and the value of each row the variants move
    that the root's own image runs, by node."""

    attributes: Mapping[_End, Mapping[str, int]] = dataclasses.field(default_factory=dict)
    facts: Mapping[str, int] = dataclasses.field(default_factory=dict)
    copies: Tuple[Tuple[_End, _End], ...] = ()
    variants: Mapping[str, Mapping[str, Mapping[str, int]]] = dataclasses.field(default_factory=dict)
    own_values: Mapping[str, Mapping[str, int]] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Found:
    """One node a scan law found: its name, its type, its parameters, its connections as declared
    (each source end to its target ends) and the report's lines of it."""

    node: str
    type: str
    parameters: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    connections: Mapping[str, Tuple[str, ...]] = dataclasses.field(default_factory=dict)
    lines: Tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Unverified(Found):
    """A node a scan law found and cannot identify: its type a guess, or the declared one where nothing
    names it. A new declaration states it with a comment on its type line that says so."""


@dataclasses.dataclass(frozen=True)
class Mismatch(Found):
    """A declared node a scan law finds answering as another type. It keeps its declared `type`, and
    names the place it answers at, as a line names it (`cam0/A`), and the type that answers."""

    where: str = ""
    answers: str = ""


def settle(fn: Callable[[Any], Settled], builds_on: Tuple[str, ...] = ()) -> Callable[[Any], Settled]:
    """Register `fn` as the settle law of the family that registers (`packages.registrant`), in place
    of one it registered before: what its port types settle for one root as it reads it
    (`roots.RootView`). `builds_on` names the families whose settled values it reads, each by its
    public module as `packages.families` lists it: their laws run before it. A law another family
    holds stays its."""
    _hold(_SETTLE, fn, packages.registrant(), tuple(builds_on))
    return fn


@runtime_checkable
class Across(Protocol):
    """A root's view whose declaration holds other roots: `settled` runs each family over all of them,
    and each answers what the families before the running one settled."""

    def across(self) -> Sequence["Across"]:
        """The views of every root of the declaration, this one first."""

    def seeing(self, earlier: Sequence[Tuple["Across", Settled]]) -> None:
        """Answer from here on what the families before the running one settled: each view of
        `across` with its root's answer so far."""


def settled(view: Any) -> Settled:
    """What every family's settle law settles for the root `view` reads, each answer laid over the
    ones before it, a copy once. The families are imported first, and their laws run in the order
    they build on each other, else in the families' order (`_built`). Where two or more families
    settle and `view` is `Across`, each family runs over every root of the declaration before the
    next starts, each view first told what the families before settled. A refusal of another root
    stays that root's: its later families skip it. ValueError naming both families for a value two
    laws state otherwise at one place."""
    packages.load_families()
    asked = _built(_asked(_SETTLE))
    views = list(view.across()) if len(asked) > 1 and isinstance(view, Across) else [view]
    laid = [_Laying() for _ in views]
    for family, law, _derives in asked:
        for one in views:
            if isinstance(one, Across):
                one.seeing([(other, so_far.settled()) for other, so_far in zip(views, laid)])
        for one, laying in zip(views, laid):
            laying.ask(family, law, one, one is view)
    return laid[0].settled()


class _Laying:
    """One root's answers as the settle laws give them, laid family by family, and whether a refusal
    stopped them."""

    def __init__(self) -> None:
        self._laid: Dict[str, Dict[Any, Any]] = {"attributes": {}, "facts": {}, "variants": {}, "own_values": {}}
        self._held: Dict[Tuple[Any, ...], str] = {}
        self._copies: List[Tuple[_End, _End]] = []
        self._refused = False

    def ask(self, family: str, law: Callable[[Any], Settled], view: Any, asked: bool) -> None:
        """Lay `family`'s `law`'s answer for `view`; a refusal propagates where `view` is the one
        `settled` is `asked` for, else it stops this root's laying."""
        if self._refused:
            return
        try:
            answer = law(view)
        except blocks.Refused:
            if asked:
                raise
            self._refused = True
            return
        for name, into in self._laid.items():
            _lay(into, getattr(answer, name), self._held, family, (name,))
        self._copies.extend(copy for copy in answer.copies if copy not in self._copies)

    def settled(self) -> Settled:
        """What is laid so far."""
        return Settled(copies=tuple(self._copies), **self._laid)


@dataclasses.dataclass(frozen=True)
class Laid:
    """What a files law answers for a generation: the files it lays by their relative names, and
    the line of each file it lays none of, in the words the recorder prints. A law prints nothing."""

    files: Mapping[str, bytes] = dataclasses.field(default_factory=dict)
    refused: Tuple[str, ...] = ()


#: A files law: the rig's graph and every root's `roots.Composed` by its name, to what it lays.
_FilesLaw = Callable[[Any, Mapping[str, Any]], Laid]


def files(fn: _FilesLaw) -> _FilesLaw:
    """Register `fn` as the files law of the family that registers (`packages.registrant`), in place
    of one it registered before: the files a generation keeps beside its roots' images, by their
    relative names, asked once per generation with the rig's graph and every root's Composed."""
    _hold(_FILES, fn, packages.registrant())
    return fn


@dataclasses.dataclass(frozen=True)
class LawFile:
    """A file a files law lays: the family whose law lays it, and its bytes."""

    family: str
    data: bytes


@dataclasses.dataclass(frozen=True)
class LawLine:
    """A refused line a files law hands back: the family whose law hands it back, and the line."""

    family: str
    line: str


@dataclasses.dataclass(frozen=True)
class Gathered:
    """Every files law's answer for one generation: each file by its name with the family that lays
    it, and each refused line with its family, in the families' order."""

    files: Dict[str, LawFile]
    refused: Tuple[LawLine, ...]


def files_of(graph: Any, composed: Mapping[str, Any]) -> Gathered:
    """Every files law's answer for the generation of `graph` whose roots `composed` holds by name,
    each law asked once, the laws in the families' order. ValueError naming both families for a
    name a second law lays."""
    packages.load_families()
    out: Dict[str, LawFile] = {}
    refused: List[LawLine] = []
    for family, law, _derives in _asked(_FILES):
        laid = law(graph, composed)
        for name, data in laid.files.items():
            if name in out:
                raise ValueError(f"files.{name}: {family} lays it, and {out[name].family} lays it")
            out[name] = LawFile(family, data)
        refused += (LawLine(family, line) for line in laid.refused)
    return Gathered(files=out, refused=tuple(refused))


def scan(fn: Callable[[Any, Any, Any], List[Found]]) -> Callable[[Any, Any, Any], List[Found]]:
    """Register `fn` as the scan law of the family that registers (`packages.registrant`), in place of
    one it registered before: the nodes it finds in one root as it reads it (`roots.RootView`), behind
    that root's open owner (`nxs.owner.Owner`) through the owner's hold. A law answers [] for a root
    that is not its kind."""
    _hold(_SCAN, fn, packages.registrant())
    return fn


def found(view: Any, owner: Any, hold: Any) -> List[Found]:
    """Every node each scan law finds in the root `view` reads, behind `owner` through `hold`, the
    laws in the families' order."""
    packages.load_families()
    return [one for _family, law, _derives in _asked(_SCAN) for one in law(view, owner, hold)]


def dry() -> ContextManager[None]:
    """Ask the scan laws within as a dry run asks them: a law changes nothing on the rig, and names on
    its lines what a run would try (`trying`)."""
    return blocks.within(_TRYING, False)


def trying() -> bool:
    """Whether a scan law asked now may change the rig by a trial: False within `dry`."""
    return _TRYING.get()


def beside(running: Callable[[], Collection[str]]) -> ContextManager[None]:
    """Ask the scan laws within beside the roots `running` reads by name, each read when a law asks
    (`runs`)."""
    return blocks.within(_RUNNING, running)


def runs(root: str) -> bool:
    """Whether the root named `root` runs beside the scan asked now, so its streams hold the parts a scan
    law would change: False outside `beside`."""
    return root in _RUNNING.get()()


@dataclasses.dataclass(frozen=True)
class Swept:
    """What a family's sweep law finds through one open hold no declaration states: the lists of the
    scan document the family owns, each with its entries found there, and the printed rows of them."""

    document: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    lines: Tuple[str, ...] = ()


def sweep(fn: Callable[[Any], Swept]) -> Callable[[Any], Swept]:
    """Register `fn` as the sweep law of the family that registers (`packages.registrant`), in place
    of one it registered before: what it finds through one open hold no declaration states. A law
    that finds nothing there answers its lists empty."""
    _hold(_SWEEP, fn, packages.registrant())
    return fn


def swept(hold: Any) -> Swept:
    """Every sweep law's answer through the open hold `hold`, the laws in the families' order: their
    lists laid together and their rows in that order. ValueError naming both families for a list a
    second law states."""
    packages.load_families()
    document: Dict[str, Any] = {}
    held: Dict[str, str] = {}
    lines: List[str] = []
    for family, law, _derives in _asked(_SWEEP):
        answer = law(hold)
        for name, entries in answer.document.items():
            if name in held:
                raise ValueError(f"sweep.{name}: {family} states it, and {held[name]} states it")
            held[name] = family
            document[name] = entries
        lines += answer.lines
    return Swept(document=document, lines=tuple(lines))


def _hold(kind: str, fn: Callable[..., Any], family: str, builds_on: Tuple[str, ...] = ()) -> None:
    """File `fn` as `family`'s one law of `kind`, building on `builds_on`, in place of its law of that
    kind before; a law another family holds stays its (`packages.held_elsewhere`)."""
    if packages.held_elsewhere(_LAWS, (kind, fn), family):
        return
    for held in [key for key, (owner, *_rest) in _LAWS.items() if key[0] == kind and owner == family]:
        del _LAWS[held]
    _LAWS[(kind, fn)] = (family, (), builds_on)


def _lay(into: Dict[Any, Any], more: Mapping[Any, Any], held: Dict[Tuple[Any, ...], str], family: str,
         path: Tuple[Any, ...]) -> None:
    """Lay `more`, as `family` states it, over `into`, a mapping inside a mapping key by key, noting
    in `held` the family that first states each place. ValueError naming both families for a place
    already stated otherwise."""
    for key, value in more.items():
        at = (*path, key)
        if isinstance(value, Mapping):
            _lay(into.setdefault(key, {}), value, held, family, at)
        elif key in into and into[key] != value:
            raise ValueError(f"{_spelled(at)}: {family} states {value!r}, and {held[at]} states {into[key]!r}")
        else:
            into[key] = value
            held.setdefault(at, family)


def _spelled(path: Tuple[Any, ...]) -> str:
    """A place as a refusal names it: its keys joined by dots, an end's node and port each a key."""
    return ".".join(str(part) for key in path for part in (key if isinstance(key, tuple) else (key,)))


def _asked(kind: str) -> List[_Asked]:
    """The laws of `kind`, each with its family and its facts, in the order
    `packages.families` lists the families that registered them, never the
    order an import registered them: a registrant no family names after
    them by its name, and one family's laws in its own order."""
    rank = {name: i for i, name in enumerate(packages.families())}
    return sorted(((family, fn, derives) for (of_kind, fn), (family, derives, _on) in _LAWS.items()
                   if of_kind == kind), key=lambda law: (rank.get(law[0], len(rank)), law[0]))


def _built(asked: List[_Asked]) -> List[_Asked]:
    """The settle laws `asked`, each after the laws of every family its own builds on, else in the
    order `asked` gives them. A family named that settles nothing orders nothing. ValueError naming
    the families whose laws build on each other."""
    building = {family: _LAWS[(_SETTLE, fn)][2] for family, fn, _derives in asked}
    out: List[_Asked] = []
    waiting = list(asked)
    while waiting:
        placed = {law[0] for law in out}
        ready = next((law for law in waiting if all(on in placed or on not in building for on in building[law[0]])),
                     None)
        if ready is None:
            raise ValueError(f"the settle laws of {' and '.join(law[0] for law in waiting)} build on each other")
        out.append(ready)
        waiting.remove(ready)
    return out


__all__ = ["Across", "Found", "Law", "LawFile", "Mismatch", "Settled", "Swept", "Unverified", "beside", "declaration",
           "derive", "dry", "files", "files_of", "forget", "found", "holder", "runs", "scan", "settle", "settled",
           "sweep", "swept", "trying"]
