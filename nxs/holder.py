# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The holder of a generation's roots: the one process that runs them, the
tool's own or nxsd. It takes the store's holder lock with a line that names
it (`nxs.store.take`), so a second holder is refused with that line. A load
opens one `nxs.owner.Owner` for each root whose owner block runs here, on
the hold that block gives, kept open until the holder closes. Each root runs
the image its generation holds for the values its Context holds, and a look
reads the stored records with no lock taken. A root's owner asks its store
for an image by its name and CRC: a plan file of the generation last loaded
or activated, else a file a block of the root keeps of it, an NXS Pod's
build (`_found`). The holder keeps each root's
link errors' total: each count its reads of the root's Context moved, by
resource (`_tallied`).

Under nxsd each request runs on a thread of its own and a root's own
thread asks its follow, so the holder keeps two locks. The structure lock
covers its roots, its dropped roots, the generation it loaded last and
each root's total: no member reads them while another thread changes
them, and none holds it across a root's request, so a read of the roots,
as `nxs describe`'s, never waits for a bring-up. The action lock
(`acting`) covers a root's requests and images: a load, an activation, a
bring-up, a park, a run, a set, an image and a follow each hold it, and
an action that makes several calls holds it across them, so two actions
on a root and a follow never interleave.

A line a block of a root logs of its own in its words, as an NXS Pod's
flash or upload, is what the run changed. It goes to the holder's `say` and
to the sink an action names for its thread (`relaying`), so a client of
nxsd sees what its own command changed."""

from __future__ import annotations

import contextlib
import dataclasses
import os
import re
import sys
import threading
import time
import zlib
from typing import Any, Callable, ContextManager, Dict, FrozenSet, Iterator, Mapping, Optional, Sequence, Set, Tuple

from nxs import _libnxs_context as context
from nxs import _libnxs_root as libroot
from nxs import blocks, generations, owner, store
from nxs.personality import transports
from nxs.finding import Finding
from nxs.image_program import load
from nxs.records import describer, graph as rg
from nxs.personality import pods
from nxs.suite import schema

#: The value a block's slice counts its link's errors in, a count that wraps at its width.
ERRORS = "errors"
#: The bytes of a generation hash a line prints.
PRINTED = 4
#: The kernel's line of a resource's step that failed, the bring-up going on without that resource.
_FAILED = re.compile(r"^(?P<schedule>[a-z-]+) (?P<index>\d+): (?P<step>.+) failed \((?P<cause>.*)\), going on$")
#: The kernel's line that then takes the resource down, by the name its image's resource row states.
_LEFT = re.compile(r"^(?P<resource>\S+): down, going on without it$")
#: The kernel's line of each resource it takes down, with why.
_DOWN = re.compile(r"^(?P<resource>\S+): down, (?P<why>.+)$")
#: The why of the take-down a failed step makes, said after its `_LEFT` line, and of a resource lost under
#: the running root, its readiness read clear.
_STEPPED, _LOST = "a step failed", "not ready"
#: A cause that is a bare code, `errno ENODEV (19)`.
_CODE = re.compile(r"^errno \w+ \((?P<code>\d+)\)$")


class HolderBusy(Exception):
    """Another process holds the roots. `holder` is the line it wrote in the lock."""

    def __init__(self, holder: str) -> None:
        super().__init__(f"the roots are held by {holder or 'a process that wrote no line'}: wait for it to end")
        self._holder = holder

    @property
    def holder(self) -> str:
        return self._holder


class PinRefused(Exception):
    """An activation refused before it named its generation current: the finding of each root here whose
    describing device holds another generation hash than the root pins (`_pinned`)."""

    def __init__(self, findings: Sequence[Finding]) -> None:
        super().__init__("\n".join(str(finding) for finding in findings))
        self._findings = tuple(findings)

    @property
    def findings(self) -> Tuple[Finding, ...]:
        return self._findings


@dataclasses.dataclass(frozen=True)
class RootRead:
    """One root as a holder or a look reads it: its name, whether its owner
    runs here, the owner node's name, the open root's snapshot (None where
    no root is open in this process), its stored Context (None where its
    owner runs elsewhere), each block's values by node and value name, its
    link errors' total by resource, when that sum started, in seconds
    since the epoch (0 for none), the failed step that took each resource
    down last where one did (`Holder.left`), and each resource its loss
    under the running root took down last (`lost`). A look keeps no total,
    no step and no loss."""

    name: str
    here: bool
    owner: str
    snapshot: Optional[libroot.Snapshot]
    record: Optional[context.ContextRecord]
    values: Mapping[str, Mapping[str, int]]
    errors: Mapping[str, int] = dataclasses.field(default_factory=dict)
    errors_since: float = 0.0
    left: Mapping[str, blocks.StepEnded] = dataclasses.field(default_factory=dict)
    lost: FrozenSet[str] = frozenset()


@dataclasses.dataclass
class _Tally:
    """A root's link errors' total: when the sum started (0 for none), the Context its counts were last read
    from by its boot and verdict time, each node's count as last read, and the sum by resource."""

    since: float = 0.0
    context: Tuple[bytes, int] = (b"", 0)
    seen: Dict[str, int] = dataclasses.field(default_factory=dict)
    total: Dict[str, int] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class _Held:
    """A loaded root: its owner node's name, and where it runs here, the
    owner that holds it open, the hold it runs on, the `say` its run's
    lines take, the composed root whose image it was handed last, its
    link errors' total, the step its last bring-up failed at last, and by
    resource name what took each resource down last: the failed step, else
    its loss under the running root (`_heard`)."""

    node: str
    root: Optional[owner.Owner] = None
    hold: Any = None
    say: Callable[[str], None] = print
    composed: Any = None
    tally: _Tally = dataclasses.field(default_factory=_Tally)
    failed: Optional[blocks.StepEnded] = None
    left: Dict[str, blocks.StepEnded] = dataclasses.field(default_factory=dict)
    lost: Set[str] = dataclasses.field(default_factory=set)


def _heard(held: _Held, line: str) -> None:
    """Say the kernel's `line` of the root `held`, keeping the step a resource's failed step names
    (`_FAILED`) and, at each line that takes a resource down, what took it down (`_took_down`): that step
    at the failed step's line (`_LEFT`), else its loss where its readiness read clear (`_LOST`), else
    nothing. The failed step's own take-down line after `_LEFT` (`_STEPPED`) changes nothing."""
    if (failed := _FAILED.match(line)) is not None:
        code = _CODE.match(failed["cause"])
        held.failed = blocks.StepEnded(failed["step"], int(code["code"]) if code else 0,
                                       "" if code else failed["cause"], failed["schedule"], int(failed["index"]))
    elif (left := _LEFT.match(line)) is not None:
        _took_down(held, left["resource"], held.failed, False)
    elif (down := _DOWN.match(line)) is not None and down["why"] != _STEPPED:
        _took_down(held, down["resource"], None, down["why"] == _LOST)
    held.say(line)


def _took_down(held: _Held, resource: str, step: Optional[blocks.StepEnded], lost: bool) -> None:
    """Keep what took `resource` of the root `held` down last, in place of what took it down before: the
    failed step `step`, else its loss under the running root where `lost`, else nothing."""
    held.left.pop(resource, None)
    held.lost.discard(resource)
    if step is not None:
        held.left[resource] = step
    if lost:
        held.lost.add(resource)


def _line(argv: Sequence[str], pid: int) -> str:
    """The holder's line: the program's name and its arguments as typed,
    then its pid, the command cut so the line and its newline fit the
    bytes a reader reads (`store.LINE_MAX`)."""
    suffix = f" (pid {pid})"
    command = " ".join([os.path.basename(argv[0]), *argv[1:]]) if argv else ""
    room = store.LINE_MAX - 1 - len(suffix.encode())

    return command.encode()[:room].decode(errors="ignore") + suffix


def _programs(block: Any, generation: generations.Generation, composed: Any, node: str) -> Any:
    """The programs `block` runs for the root `composed`: a block that names the family whose law lays its
    files (`family`) takes the view of `generation` its owner node `node` is handed."""
    family = getattr(block, "family", None)
    if family is None:
        return block.programs(composed)

    return block.programs(composed, view=generations.View.of(generation, node, family))


def _owner_node(composed: Any) -> str:
    """The owner node of the root `composed`: the one its tree reaches from none."""
    return next(name for name, (above, _port) in composed.tree.items() if above is None)


def _own(rig: schema.Rig, composed: Any, node: str, row: str) -> Any:
    """The value of the followed row `row` of `node` the root `composed`'s own image runs: the one its settle
    laws state (`Composed.own_values`), else the declaration's, else its description's default."""
    stated = composed.own_values.get(node, {})
    if row in stated:
        return stated[row]
    found = rig.graph.nodes[node]

    return found.values[row] if row in found.values else found.description.row(row).default


def moved_values(rig: schema.Rig, composed: Any,
                 values: Mapping[str, Mapping[str, int]]) -> Dict[str, Dict[str, int]]:
    """The value of each followed row of `composed` that `values` (by node and row) holds off the one
    its own image runs (`_own`), by node and row: the values whose variant the root wants, {} for its
    own image."""
    moved: Dict[str, Dict[str, int]] = {}
    for node, row in composed.follows:
        value = values.get(node, {}).get(row)
        if value is not None and value != _own(rig, composed, node, row):
            moved.setdefault(node, {})[row] = value

    return moved


class Holder:
    """The holder of the roots of one machine. `take` makes one, `close`
    ends it. Every member that names a root refuses, before any call, a
    root it has not loaded and one whose owner runs on another machine."""

    def __init__(self, lock: int, say: Callable[[str], None]) -> None:
        self._holding = lock
        self._say = say
        self._roots: Dict[str, _Held] = {}
        self._dropped: Dict[str, _Held] = {}
        self._loaded: Optional[Tuple[generations.Generation, schema.Rig]] = None
        self._ended: Optional[Callable[[str], Sequence[str]]] = None
        self._closes: Optional[Callable[[str], None]] = None
        # Every writer replaces the map whole under the structure lock, so a reader holds a finished one.
        self._lacked: Mapping[str, Finding] = {}
        self._lock = threading.RLock()
        self._acting = threading.RLock()
        # The sink of the action that runs on each thread, as nxsd serves each request on a thread of its own.
        self._relays = threading.local()

    @classmethod
    def take(cls, say: Callable[[str], None]) -> Holder:
        """The holder of this process, its line in the store's holder lock;
        `say` takes each line its roots' runs and its findings say.
        HolderBusy with the line of the process that holds the roots."""
        try:
            lock = store.take(store.run_dir() / store.HOLDER_LOCK, _line(sys.argv, os.getpid()))
        except store.Held as held:
            raise HolderBusy(held.holder) from None

        return cls(lock, say)

    @classmethod
    def look(cls) -> Dict[str, RootRead]:
        """Each root of the current generation as the store keeps it, with
        no lock taken: its stored Context and values, no snapshot. {} where
        no generation is current, and where an earlier release recorded it
        (`describe.findings.unread`)."""
        from nxs.describe import findings

        generation = generations.current()
        if generation is None or findings.unread(generation) is not None:
            return {}
        rig = schema.load(str(generation.declaration_file()))
        out: Dict[str, RootRead] = {}
        for name in generation.roots():
            composed = generation.root(name)
            node = _owner_node(composed)
            if not _runs_here(rig, node):
                out[name] = RootRead(name, False, node, None, None, {})
                continue
            record = context.read(name)
            out[name] = RootRead(name, True, node, None, record, owner.Owner(composed, None, {}).values(record))

        return out

    def load(self, generation: generations.Generation) -> None:
        """Open each root of `generation` whose owner runs here on its
        owner block's hold, and hand it the image it wants (`activate`). A
        root whose owner runs elsewhere is kept by its owner node alone. A
        root whose values the generation holds no image of is refused in
        one line that names it and the values, and stays closed (`lacked`)."""
        rig = schema.load(str(generation.declaration_file()))
        with self._acting:
            with self._lock:
                self._loaded, self._lacked = (generation, rig), {}
            for name in generation.roots():
                self._load(generation, rig, name)
            for finding in self.lacked().values():
                self._say(f"{finding.where}: {finding.fact}, so it is not opened")

    def activate(self, generation: generations.Generation) -> Dict[str, owner.Ended]:
        """Make `generation` the current one, then hand each root here the
        image it wants of it, loading a root it has not, and bring up each
        root that moved and is not up on its image: how each bring-up ended,
        by root. A root whose owner node is another, or runs here where it did
        not or the other way, is closed and loaded again (`_reloaded`). A
        root whose image did not move runs nothing. A combination of values
        the generation holds no image of is the root's finding (`lacked`):
        the root keeps the image it runs, and a root not loaded stays closed.
        A root the generation lacks leaves the roots, its owner held open until
        `release` (`dropped`). PinRefused, with the current generation left
        as it is, where a root here pins a describing device's generation
        hash and the device holds another."""
        rig = schema.load(str(generation.declaration_file()))
        refused = [found for name in generation.roots() if _runs_here(rig, _owner_node(generation.root(name)))
                   if (found := _pinned(generation, generation.root(name))) is not None]
        if refused:
            raise PinRefused(refused)
        with self._acting:
            generations.activate(generation.id, generation.path.parent)
            with self._lock:
                self._loaded, self._lacked = (generation, rig), {}
                self._drop_lacked(generation)
            ended: Dict[str, owner.Ended] = {}
            for name in generation.roots():
                if (end := self._moved_up(generation, rig, name)) is not None:
                    ended[name] = end

        return ended

    def up(self, root: str) -> owner.Ended:
        """Bring the root `root` up on the image it was handed, its link errors' total and what took its
        resources down started again."""
        with self._acting:
            running = self._owner(root)
            with self._lock:
                self._roots[root].tally = _Tally()
                self._roots[root].failed, self._roots[root].left, self._roots[root].lost = None, {}, set()

            return self._tally(root, running.up())

    def down(self, root: str) -> owner.Ended:
        """Park the root `root`, then wait for its consumers' ends where a resident runs them (`ends_by`): the
        consumers their stop grace left running are the end's `left`."""
        with self._acting:
            end = self._tally(root, self._owner(root).park())
            if end.rc != 0 or self._ended is None:
                return end

            return dataclasses.replace(end, left=tuple(self._ended(root)))

    def ends_by(self, ended: Optional[Callable[[str], Sequence[str]]]) -> None:
        """Have each park wait with `ended` for the ends of its root's consumers, which answers the names of
        those their stop grace left running (`nxs._libnxs_resident.Resident.ended`); None for no wait, as
        in the tool's own process, where no consumer runs."""
        self._ended = ended

    def closes_by(self, closes: Optional[Callable[[str], None]]) -> None:
        """Have each root an activation closes to load it again, one whose owner node moved, first go to
        `closes`, which a resident's drop of that root answers (`nxs._libnxs_resident.Resident.drop`); None
        where nothing steps the roots but the holder, as in the tool's own process."""
        self._closes = closes

    def run(self, root: str, node: str, program: str, args: Mapping[str, int],
            files: Optional[Mapping[Tuple[str, int], bytes]] = None, resource: Optional[str] = None) -> owner.Ended:
        """Run the program `program` of the node `node` of the root `root`
        with `args` (`nxs.owner.Owner.ask`), `files` answering an image by its
        name and CRC for this run, for the resource `resource` where the node
        states the program once for each."""
        with self._acting:
            return self._tally(root, self._owner(root).ask(node, program, args, files, resource))

    def set(self, root: str, node: str, values: Mapping[str, int]) -> owner.Ended:
        """Set each row of `values` of the node `node`, in order, up to the
        first that does not end 0: how that one, else the last, ended.
        LookupError for no row."""
        if not values:
            raise LookupError(f"{node}: a set names one row at least")
        with self._acting:
            held = self._owner(root)
            for row, value in values.items():
                ended = held.set(node, row, value)
                if ended.rc != 0:
                    break

            return self._tally(root, ended)

    def read(self) -> Dict[str, RootRead]:
        """Each loaded root: its open root's snapshot, Context, values, link errors' total and what took each
        resource down last."""
        out: Dict[str, RootRead] = {}
        with self._lock:
            for name, held in self._roots.items():
                if held.root is None:
                    out[name] = RootRead(name, False, held.node, None, None, {})
                    continue
                record = context.read(name)
                _tallied(held, record)
                out[name] = RootRead(name, True, held.node, held.root.read(), record, held.root.values(),
                                     dict(held.tally.total), held.tally.since, dict(held.left),
                                     frozenset(held.lost))

        return out

    def follow(self, root: str) -> bool:
        """Hand the root `root` the image its Context's values want now, of
        the generation last loaded or activated: whether its image moved. The
        root's machine then makes its bring-up due, which a resident runs.
        Values the generation holds no image of are said in their finding,
        and the root keeps the image it runs."""
        with self._acting:
            with self._lock:
                held, loaded = self._roots.get(root), self._loaded
            if loaded is None or held is None or held.root is None:
                raise LookupError(f"{root}: no root {root} runs here")
            moved = self._hand(*loaded, root, held)
            if (finding := self.lacked().get(root)) is not None:
                self._say(finding)

            return moved

    def image(self, root: str, composed: Any) -> Any:
        """Hand the root `root` the image of `composed`, a compose of it the generation holds no image of,
        with its block's programs for it and its run's lines said in its blocks' words: the composed root
        it was handed before. The image holds until an activation or a followed value hands the root one
        of its generation, or the holder closes. LookupError for a root not loaded or whose owner runs
        elsewhere."""
        with self._acting:
            self._owner(root)
            with self._lock:
                held, loaded = self._roots[root], self._loaded
            before = held.composed
            self._give(*loaded, held, composed)

            return before

    def left(self, root: str) -> Mapping[str, blocks.StepEnded]:
        """The failed step that took each resource of the root `root` down last where one did, by the name
        its image's resource row states. LookupError for a root not loaded or whose owner runs
        elsewhere."""
        with self._lock:
            self._owner(root)

            return dict(self._roots[root].left)

    def root_owner(self, root: str) -> owner.Owner:
        """The owner that holds the root `root` open. LookupError for a root not loaded or whose owner runs
        elsewhere."""
        return self._owner(root)

    def lacked(self) -> Mapping[str, Finding]:
        """The finding of each root whose Context's values the generation last loaded or activated holds no
        image of, by root, naming the values and `nxs compose`."""
        return self._lacked

    @contextlib.contextmanager
    def relaying(self, say: Callable[[str], None]) -> Iterator[None]:
        """While the `with` body runs, each line a root's block logs of its own in its words on this thread
        also goes to `say`: what the run changed (`owner.worded`). A run on another thread, as a bring-up
        nxsd's resident runs, says its lines to the holder's `say` alone."""
        before = getattr(self._relays, "say", None)
        self._relays.say = say
        try:
            yield
        finally:
            self._relays.say = before

    def acting(self) -> ContextManager[Any]:
        """The action lock, which an action that makes several calls on the roots holds across them, as nxsd
        runs each action but `describe`: a re-entrant lock each member that runs a root's request or hands an
        image also takes."""
        return self._acting

    @property
    def generation(self) -> Optional[generations.Generation]:
        """The generation last loaded or activated, None before any and where its declaration was refused."""
        loaded = self._loaded

        return loaded[0] if loaded is not None else None

    def staged(self, root: str) -> Tuple[owner.RootStep, ...]:
        """The root steps the programs of the root `root`'s last call stated."""
        return self._owner(root).staged()

    def dropped(self) -> Tuple[str, ...]:
        """The roots an activation left out whose owner is still open, each until `release` closes it: a
        resident ends a root's consumers and stops stepping it first."""
        with self._lock:
            return tuple(self._dropped)

    def release(self, root: str) -> None:
        """Close the root `root` an activation left out, then its hold."""
        with self._lock:
            held = self._dropped.pop(root)
        _closed(held)

    def close(self) -> None:
        """Close each root, then each hold, then free the roots for the next holder."""
        with self._acting, self._lock:
            for held in (*self._roots.values(), *self._dropped.values()):
                _closed(held)
            self._roots, self._dropped = {}, {}
            if self._holding >= 0:
                os.close(self._holding)
                self._holding = -1

    def _relayed(self, line: str) -> None:
        """Say `line` to the sink the action on this thread names (`relaying`), nothing where none does."""
        say = getattr(self._relays, "say", None)
        if say is not None:
            say(line)

    def _drop_lacked(self, generation: generations.Generation) -> None:
        """Each root held here that `generation` lacks leaves the roots, its owner held open until `release`. The
        caller holds the structure lock."""
        for name in [name for name in self._roots if name not in generation.roots()]:
            if (held := self._roots.pop(name)).root is not None:
                self._dropped[name] = held

    def _moved_up(self, generation: generations.Generation, rig: schema.Rig, name: str) -> Optional[owner.Ended]:
        """The root `name` handed the image it wants of `generation`, loaded where it is not, and how its
        bring-up ended where it moved and is not up on its image; None where it runs nothing."""
        self._reloaded(rig, name, _owner_node(generation.root(name)))
        moved = name not in self._roots and self._load(generation, rig, name, pinned=False)
        held = self._roots.get(name)
        if held is None or held.root is None:
            return None
        if moved or self._hand(generation, rig, name, held):
            return _brought_up(held)

        return None

    def _reloaded(self, rig: schema.Rig, name: str, node: str) -> None:
        """Close the root `name` where its owner node in `rig` is another than `node`'s held one, or runs
        here where it did not or the other way: it leaves the roots, a resident first lets it go
        (`closes_by`), and the activation loads it again."""
        held = self._roots.get(name)
        if held is None or (held.node == node and (held.root is not None) == _runs_here(rig, node)):
            return
        with self._lock:
            del self._roots[name]
        if held.root is not None and self._closes is not None:
            self._closes(name)
        _closed(held)

    def _tally(self, root: str, ended: owner.Ended) -> owner.Ended:
        """`ended`, the root `root`'s Context it left added to the root's link errors' total."""
        with self._lock:
            _tallied(self._roots[root], ended.record)

        return ended

    def _owner(self, root: str) -> owner.Owner:
        """The open owner of `root`. LookupError for a root not loaded or whose owner runs elsewhere."""
        with self._lock:
            held, names = self._roots.get(root), ', '.join(self._roots)
        if held is None:
            raise LookupError(f"{root}: no root {root} is loaded, its roots are {names or 'none'}")
        if held.root is None:
            raise LookupError(f"{root}: its owner {held.node} runs on another machine")

        return held.root

    def _load(self, generation: generations.Generation, rig: schema.Rig, name: str, pinned: bool = True) -> bool:
        """Load the root `name` of `generation`, opened and handed its image
        where its owner runs here: whether it was opened. Where `pinned`, a
        root whose describing device holds another generation than the root
        pins is refused in one line and not loaded (`_pinned`). A root whose
        values the generation holds no image of is closed again and not
        loaded, its finding kept (`lacked`): no root stays open with no image."""
        composed = generation.root(name)
        node = _owner_node(composed)
        if not _runs_here(rig, node):
            with self._lock:
                self._roots[name] = _Held(node)
            return False
        refused = _pinned(generation, composed) if pinned else None
        if refused is not None:
            self._say(refused)
            return False
        block = blocks.find(rig.graph.nodes[node].type)
        held = _Held(node, hold=block.hold(composed))
        nodes = tuple(composed.tree)
        # Its programs come with the image it is handed (`_give`).
        held.root = owner.Owner(composed, held.hold, {}, kept=lambda file, crc: _found(*self._loaded, nodes, file, crc),
                                say=lambda line: _heard(held, line))
        held.root.open()
        self._hand(generation, rig, name, held)
        if held.composed is None:
            _closed(held)
            return False
        with self._lock:
            # A reader finds the root once it is open and handed its image.
            self._roots[name] = held

        return True

    def _hand(self, generation: generations.Generation, rig: schema.Rig, name: str, held: _Held) -> bool:
        """Hand the open root `name` the image it wants of `generation`, its
        run's lines said in its blocks' words: whether its image moved."""
        composed = generation.root(name)
        image = self._wanted(generation, rig, composed, held.root)
        if image is None or _crc(image) == held.root.read().wanted_crc:
            return False
        self._give(generation, rig, held, dataclasses.replace(composed, image=image))

        return True

    def _give(self, generation: generations.Generation, rig: schema.Rig, held: _Held, composed: Any) -> None:
        """Hand the open root of `held` the image of `composed`, with the programs its owner's block runs for
        it, its run's lines said in its blocks' words."""
        block = blocks.find(rig.graph.nodes[held.node].type)
        held.say = owner.worded(composed, lambda node: _block_of(rig, node), self._say, own=self._relayed)
        held.root.image(composed, _programs(block, generation, composed, held.node))
        held.composed = composed

    def _wanted(self, generation: generations.Generation, rig: schema.Rig, composed: Any,
                running: owner.Owner) -> Optional[bytes]:
        """The image of `composed` its Context's values want: the root's own
        where no followed row's value leaves the one its own image runs, else
        the variant of the values that leave it. None, its finding kept
        (`lacked`), for values the generation holds no image of."""
        moved = moved_values(rig, composed, running.values())
        try:
            image = generation.image_at(composed.name, moved) if moved else composed.image
        except LookupError:
            # The owner loads no variant: the root runs its own image.
            image = composed.image
        with self._lock:
            lacked = {name: finding for name, finding in self._lacked.items() if name != composed.name}
            if image is None:
                lacked[composed.name] = Finding(
                    composed.name, f"generation {generation.id} {generation.lacks(composed.name, moved)}",
                    ["nxs compose"])
            self._lacked = lacked

        return image


def _found(generation: generations.Generation, rig: schema.Rig, nodes: Sequence[str], name: str,
           crc: int) -> Optional[bytes]:
    """The image `name` of CRC-32 `crc` the owner of the root of `nodes` asks its store: the plan file
    `generation` holds, else the file a block of one of `nodes` keeps of it (`kept` of the node's family
    view, as `_programs` builds it). None for neither."""
    found = generation.find(name, crc)
    for node in nodes if found is None else ():
        block = _block_of(rig, node)
        family, keeps = getattr(block, "family", None), getattr(block, "kept", None)
        path = keeps(generations.View.of(generation, node, family)).get((name, crc)) if family and keeps else None
        if path is not None:
            return path.read_bytes()

    return found


def _pinned(generation: generations.Generation, composed: Any) -> Optional[Finding]:
    """The finding that refuses the root `composed` of `generation` where the device that describes its
    streams, the one its facts name (`describer.DEVICE`), answers on a Cyphal route of the generation's
    declaration with another generation hash than the root pins (`describer.GENERATION`). None for a root
    composed at no read, and where the device holds the pinned hash or answers on no route: its stream then
    arrives or not."""
    name = composed.facts.get(describer.DEVICE)
    if name is None:
        return None
    device = next((one for one in pods.of(schema.load(str(generation.declaration_file()))) if one.name == name), None)
    if device is None:
        return None
    served = next((found[1] for route in device.links if route.transport in describer.CYPHAL
                   if (found := describer.answered(route, transports.open_cyphal)) is not None), None)
    pins = bytes.fromhex(str(composed.facts.get(describer.GENERATION, "")))
    if served is None or served == pins:
        return None

    return Finding(composed.name, f"{name} holds generation {served[:PRINTED].hex()}, and generation "
                                  f"{generation.id} pins {pins[:PRINTED].hex()}", ["nxs compose"])


def _closed(held: _Held) -> None:
    """Close the root of `held` where it runs here, then its hold."""
    if held.root is not None:
        held.root.close()
    closing = getattr(held.hold, "close", None)
    if callable(closing):
        closing()


def _tallied(held: _Held, record: Optional[context.ContextRecord]) -> None:
    """Add to the link errors' total of `held` what each count named `ERRORS` of a node behind a resource moved
    since the root's Context was last read, a count wrapping at its width: from 0 for a Context that starts
    over, whose sum runs on. The sum's start is the first move's time."""
    composed, tally = held.composed, held.tally
    if composed is None or record is None:
        return
    if tally.context != (bytes(record.boot_id), int(record.at)):
        tally.context, tally.seen = (bytes(record.boot_id), int(record.at)), {}
    for node, resource, width in _counts(composed):
        count = record.value(composed.slices[node], ERRORS)
        if count is None:
            continue
        moved = (int(count) - tally.seen.get(node, 0)) & ((1 << width) - 1)
        tally.seen[node] = int(count)
        if moved:
            tally.since = tally.since or time.time()
            tally.total[resource] = tally.total.get(resource, 0) + moved


def _counts(composed: Any) -> Tuple[Tuple[str, str, int], ...]:
    """Each node behind a resource of `composed` whose slice counts `ERRORS`: the node, the resource's name and
    the count's width."""
    names = _resource_names(composed)
    out = []
    for end, index in composed.resources.items():
        for node in composed.behind(*end):
            block = composed.slices.get(node)
            width = next((v.width for v in block.values if v.name == ERRORS), None) if block is not None else None
            if width is not None:
                out.append((node, names[index], int(width)))

    return tuple(out)


def _resource_names(composed: Any) -> Dict[int, str]:
    """The name of each resource row of `composed`'s image, by its index."""
    records = rg.read_records({int(t): bytes(p) for t, p in load(composed.image).trailer})

    return dict(enumerate(row.name for row in records.resources))


def _brought_up(held: _Held) -> Optional[owner.Ended]:
    """How the bring-up of the root `held` holds ended, where it runs another image than the one it wants and is
    not up on that one; None where it runs nothing."""
    snapshot = held.root.read()

    return held.root.up() if snapshot.parsed_crc != snapshot.wanted_crc and not _up_on_wanted(snapshot) else None


def _up_on_wanted(snapshot: libroot.Snapshot) -> bool:
    """Whether the root of `snapshot` opened on a Context of this boot that is up, or runs with a resource down,
    on the image it wants. Its first step parses that image with no bring-up, so the holder adopts it."""
    record = snapshot.record
    verdict = context.Verdict.UP, context.Verdict.DEGRADED

    return (record.verdict in verdict and record.image_crc == snapshot.wanted_crc
            and bytes(record.boot_id) == context.boot_id_bytes())


def _runs_here(rig: schema.Rig, node: str) -> bool:
    """Whether the owner node `node` of `rig` runs on this machine, as its block answers."""
    declared = rig.graph.nodes[node]

    return bool(blocks.find(declared.type).here(declared))


def _block_of(rig: schema.Rig, node: str) -> Optional[Any]:
    """The block of the declared node `node`, None for a name the declaration lacks."""
    declared = rig.graph.nodes.get(node)

    return blocks.find(declared.type) if declared is not None else None


def _crc(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


__all__ = ["Holder", "HolderBusy", "PinRefused", "RootRead", "moved_values"]
