# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The holder of a generation's roots: the one process that runs them, the
tool's own or nxsd. It takes the store's holder lock with a line that names
it (`nxs.store.take`), so a second holder is refused with that line. A load
opens one `nxs.owner.Owner` for each root whose owner block runs here, on
the hold that block gives, kept open until the holder closes. Each root runs
the image its generation holds for the values its Context holds, a followed
row it holds no value of at the value a set chose until the next activation
(`holder_roots.chosen_moved`), and a look
reads the stored records with no lock taken. A root's owner asks its store
for an image by its name and CRC: a plan file of the generation last loaded
or activated, else a file a block of the root keeps of it, an NXS Pod's
build (`holder_roots.found_image`). The holder keeps each root's
link errors' total: each count its reads of the root's Context moved, by
resource (`nxs.holder_errors`).

Under nxsd each request runs on a thread of its own and a root's own
thread asks its follow, so the holder keeps two locks. The structure lock
covers its roots, its dropped roots, the generation it loaded last and
each root's total: no member reads them while another thread changes
them, and none holds it across a root's request, so a read of the roots,
as `nxs describe`'s, never waits for a bring-up. The action lock
(`acting`) covers a root's requests and images: a load, an activation, a
bring-up, a park, a run, a set, an image and a follow each hold it, and
an action that makes several calls holds it across them, so two actions
on a root and a follow never interleave. A read of a node's cells holds
neither lock: the root's own turn orders it among the requests. An action
that reaches a device over a root's bus holds that bus too (`holding`), so
the root's own steps wait for it.

A line a block of a root logs of its own in its words, as an NXS Pod's
flash or upload, is what the run changed. It goes to the holder's `say` and
to the sink an action names for its thread (`relaying`), so a client of
nxsd sees what its own command changed. Each line a program of the root's
owner says, as the delivery check of a host's `up`, goes there too."""

from __future__ import annotations

import contextlib
import dataclasses
import os
import sys
import threading
import zlib
from typing import Any, Callable, ContextManager, Dict, FrozenSet, Iterator, Mapping, Optional, Sequence, Tuple

from nxs import _libnxs_context as context
from nxs import _libnxs_root as libroot
from nxs import blocks, generations, holder_errors, holder_left, holder_restarts, holder_roots, owner, roots, store
from nxs.finding import Finding
from nxs.records.fields import ContractError, RecordError
from nxs.suite import schema


class HolderBusy(Exception):
    """Another process holds the roots. `holder` is the line it wrote in the lock."""

    def __init__(self, holder: str) -> None:
        super().__init__(f"the roots are held by {holder or store.NO_LINE}: wait for it to end")
        self._holder = holder

    @property
    def holder(self) -> str:
        return self._holder


@dataclasses.dataclass(frozen=True)
class RootRead:
    """One root as a holder or a look reads it: its name, whether its owner
    runs here, the owner node's name, the open root's snapshot (None where
    no root is open in this process), its stored Context (None where its
    owner runs elsewhere), each block's values by node and value name, its
    link errors' total by resource, when that sum started, in seconds
    since the epoch (0 for none), the failed step that took each resource
    down last where one did (`Holder.left`), each resource its loss
    under the running root took down last (`lost`), and the reader of a
    node's cells, `cells(node, rows, array)`: the raw words of one cell
    array (0 LIVE, 1 MIN, 2 MAX, 3 STEP) of the rows `rows` in their
    order, None where the root does not answer. A look keeps no total,
    no step, no loss and no reader."""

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
    cells: Optional[Callable[[str, Sequence[str], int], Optional[Sequence[int]]]] = None


@dataclasses.dataclass
class _Held:
    """A loaded root: its owner node's name, and where it runs here, the
    owner that holds it open, the hold it runs on, the `say` its run's
    lines take, the composed root whose image it was handed last and the
    one its generation handed it last, its link errors' total, what took
    each resource down last, the joins its restarted devices started and
    the finding its last follow found."""

    node: str
    root: Optional[owner.Owner] = None
    hold: Any = None
    say: Callable[[str], None] = print
    composed: Any = None
    handed: Any = None
    tally: holder_errors.Tally = dataclasses.field(default_factory=holder_errors.Tally)
    left: holder_left.Left = dataclasses.field(default_factory=holder_left.Left)
    restarts: holder_restarts.Restarts = dataclasses.field(default_factory=holder_restarts.Restarts)
    lacks: Optional[Finding] = None


def _said(held: _Held, line: str) -> None:
    """Take the kernel's `line` of the root of `held` for what took a resource down (`holder_left`), then say it."""
    held.left.heard(line)
    held.say(line)


def _named(held: _Held, resources: int) -> Tuple[str, ...]:
    """The names of the resources of the root `held` whose bits `resources` sets, as its image's resource rows
    state them."""
    composed = held.composed
    ends = roots.resources(composed) if resources and composed is not None else {}

    return tuple(name for name, end in ends.items() if resources & (1 << composed.resources[end]))


def _line(argv: Sequence[str], pid: int) -> str:
    """The holder's line: the program's name and its arguments as typed,
    then its pid, the command cut so the line and its newline fit the
    bytes a reader reads (`store.LINE_MAX`)."""
    suffix = f" (pid {pid})"
    command = " ".join([os.path.basename(argv[0]), *argv[1:]]) if argv else ""
    room = store.LINE_MAX - 1 - len(suffix.encode())

    return command.encode()[:room].decode(errors="ignore") + suffix


class Holder:
    """The holder of the roots of one machine. `take` makes one, `close`
    ends it. Every member that names a root refuses, before any call, a
    root it has not loaded and one whose owner runs on another machine."""

    def __init__(self, lock: int, say: Callable[[str], None]) -> None:
        self._holding = lock
        self._say = owner.passed_over(say)
        self._roots: Dict[str, _Held] = {}
        self._dropped: Dict[str, _Held] = {}
        self._loaded: Optional[Tuple[generations.Generation, schema.Rig]] = None
        self._ended: Optional[Callable[[str], Sequence[str]]] = None
        self._closes: Optional[Callable[[str], None]] = None
        self._holds: Optional[Callable[[str], ContextManager[Any]]] = None
        # Every writer replaces the map whole under the structure lock, so a reader holds a finished one.
        self._lacked: Mapping[str, Finding] = {}
        # The refusal's text of each root whose stored image or hold the last load refused, by root: why it
        # is not held. Text, so no caught exception keeps the frames of the load or of a later call alive.
        self._refused: Dict[str, str] = {}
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
            node = holder_roots.owner_node(composed)
            if not holder_roots.runs_here(rig, node):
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
        one line that names it and the values, and stays closed (`lacked`).
        A root whose stored image a reader refuses, or whose hold does not
        open, as a bus the running boot lacks, is refused in the refusal's
        lines and stays closed: a later call on the root raises that refusal
        (`_owner`)."""
        rig = schema.load(str(generation.declaration_file()))
        with self._acting:
            with self._lock:
                self._loaded, self._lacked, self._refused = (generation, rig), {}, {}
            for name in generation.roots():
                self._refusing(self._load, generation, rig, name)
            for finding in self.lacked().values():
                self._say(f"{finding.where}: {finding.fact}, so it is not opened")

    def activate(self, generation: generations.Generation,
                 before: Optional[Callable[[], None]] = None) -> Dict[str, owner.Ended]:
        """Make `generation` the current one, then hand each root here the image it wants of it, loading a root it has
        not, and bring up each root that moved and is not up on its image: how each bring-up ended, by root. A root
        whose owner node is another, or runs here where it did not or the other way, is closed and loaded again
        (`_reloaded`). A root whose image did not move runs nothing. Once the generation is taken, the activation
        ends every set: it empties the values a set chose that the store's record of each root's activation keeps
        (`holder_roots.end_chosen`). Each root gets its own image, the declaration's values, whatever values its
        Context holds: a compose of the unchanged declaration returns a camera to its declared mode too. A
        root whose hold or image the activation refuses is refused as a load refuses it, closed where it was held, and
        the next root moves (`_refusing`). A root the generation lacks leaves the roots, its owner held open until
        `release` (`dropped`).
        `holder_roots.PinRefused`, with the current generation left as it is, where a root here pins a describing
        device's generation hash and the device holds another, and RecordError for an image of it the reader
        refuses, each raised before anything moved (`holder_roots.activatable`). `before` runs once the generation
        is taken and before anything moves: what a caller ends with the generation that still runs. What it raises
        ends the activation there."""
        rig = holder_roots.activatable(generation)
        if before is not None:
            before()
        with self._acting:
            generations.activate(generation.id, generation.path.parent)
            holder_roots.end_chosen(generation)
            with self._lock:
                self._loaded, self._lacked, self._refused = (generation, rig), {}, {}
                self._drop_lacked(generation)
                for held in self._roots.values():
                    held.restarts = holder_restarts.Restarts()
            ended: Dict[str, owner.Ended] = {}
            for name in generation.roots():
                if (end := self._refusing(self._moved_up, generation, rig, name)) is not None:
                    ended[name] = end

        return ended

    def wait(self, generation: generations.Generation) -> None:
        """Name `generation` to wait for the next boot (`generations.wait`), as a compose stopped for a reboot leaves
        it: the roots and the values a set chose stay until that boot's settle (`generations.settle_boot`)."""
        with self._acting:
            generations.wait(generation.id, generation.path.parent)

    def up(self, root: str, resources: int = 0) -> owner.Ended:
        """Bring the root `root` up on the image it was handed, its consumers ended across it (`quiet`), its
        link errors' total and what took its resources down started again. `resources` sets a bit for each
        resource row to join alone on a live root (`nxs.owner.Owner.up`), whose total and the facts of its other
        resources stay; 0 for the whole bring-up. A join on a live root runs outside `quiet`."""
        with self._acting:
            running = self._owner(root)
            with self._lock:
                held = self._roots[root]
                if not resources:
                    held.tally = holder_errors.Tally()
                    held.left, held.restarts = holder_left.Left(), holder_restarts.Restarts()
                for name in _named(held, resources):
                    held.left.forget(name)
            if resources and _up_on_wanted(running.read()):
                return self._tally(root, running.up(resources))
            with self.quiet(root):
                return self._tally(root, running.up(resources))

    def down(self, root: str) -> owner.Ended:
        """Park the root `root`, then wait for its consumers' ends where a resident runs them (`consumers_by`): the
        consumers their stop grace left running are the end's `left`."""
        with self._acting:
            end = self._tally(root, self._owner(root).park())
            if end.rc != 0 or self._ended is None:
                return end

            return dataclasses.replace(end, left=tuple(self._ended(root)))

    def consumers_by(self, ended: Optional[Callable[[str], Sequence[str]]],
                     holds: Optional[Callable[[str], ContextManager[Any]]]) -> None:
        """Have each park wait with `ended` for the ends of its root's consumers, which answers the names of
        those their stop grace left running (`nxs._libnxs_resident.Resident.ended`), and each bring-up of a
        root, from its first step, run inside `holds(root)`, which ends each process a resident runs on the
        root's resources before the body and starts them again after it (`quiet`). None for both where no
        resident runs a consumer, as in the tool's own process."""
        self._ended, self._holds = ended, holds

    @contextlib.contextmanager
    def quiet(self, root: str) -> Iterator[None]:
        """The consumers of the root `root` ended across the `with` body, which runs a bring-up of the root from
        its first step: each closes its session before any block of the root's chain is set up again, and the
        resident starts each again once the body ended (`consumers_by`). Nothing where no resident runs them. A
        `quiet` inside another keeps them ended until the outer one ends. A join on a live root takes none (`up`)."""
        holds = self._holds
        if holds is None:
            yield
            return
        with holds(root):
            yield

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

    def cells(self, root: str, node: str, rows: Sequence[str], array: int) -> Optional[Tuple[int, ...]]:
        """The raw words of the cell array `array` (0 LIVE, 1 MIN, 2 MAX, 3 STEP) of the rows `rows` of the
        node `node`, in their order, read from the first row on in requests of `MAX_CELLS` rows at most
        (`nxs.owner.Owner.cells`). None where a request does not end 0: a runner that serves no cell array, a
        door that does not answer, a resource parked, a root busy with another work, and a root, a node or a
        row the holder no longer holds (LookupError). The root's turn orders
        the requests, so no action lock is held and a describe never waits for a bring-up."""
        words: list = []
        try:
            held = self._owner(root)
            for first in range(0, len(rows), libroot.MAX_CELLS):
                count = min(libroot.MAX_CELLS, len(rows) - first)
                ended = held.cells(node, rows[first], count, array)
                if ended.rc != 0 or len(ended.values) < count:
                    return None
                words.extend(ended.values[:count])
        except LookupError:
            return None

        return tuple(words)

    def read(self) -> Dict[str, RootRead]:
        """Each loaded root: its open root's snapshot, Context, values, link errors' total, what took each
        resource down last and the reader of its nodes' cells (`cells`)."""
        out: Dict[str, RootRead] = {}
        with self._lock:
            for name, held in self._roots.items():
                if held.root is None:
                    out[name] = RootRead(name, False, held.node, None, None, {})
                    continue
                record = context.read(name)
                holder_errors.tallied(held, record)
                out[name] = RootRead(name, True, held.node, held.root.read(), record, held.root.values(),
                                     dict(held.tally.total), held.tally.since, dict(held.left.steps),
                                     frozenset(held.left.lost), self._reader(name))

        return out

    def follow(self, root: str) -> bool:
        """Hand the root `root` the image its Context's values want now, of
        the generation last loaded or activated: whether its image moved. An
        image a set composed at those values stays (`image`). The machine of a
        root whose image moved makes its bring-up due, which a resident runs.
        Values the generation holds no image of are said in their finding,
        and the root keeps the image it runs. `holder_roots.Untold`, with
        nothing moved, where a device does not say yet whether somebody
        chose the value it reads, or a link waits for its next join. A device
        that restarted has its link joined (`holder_restarts`), where the root
        is up on the image it wants: its bring-up configures every device."""
        with self._acting:
            with self._lock:
                held, loaded = self._roots.get(root), self._loaded
            if loaded is None or held is None or held.root is None:
                raise LookupError(f"{root}: no root {root} runs here")
            moved, said, waits = self._hand(*loaded, root, held, follows=True), held.lacks, None
            if _up_on_wanted(snapshot := held.root.read()):
                out = snapshot.record.down | snapshot.record.parked
                waits = held.restarts.join(loaded[1], held.composed, held.root, out, self._say)
            # The follow of a link that waits is asked again and again, and says what is new alone.
            finding = held.lacks = self.lacked().get(root)
            if finding is not None and (waits is None or finding != said):
                self._say(finding)
            if waits is not None:
                raise holder_roots.Untold(waits)

            return moved

    def image(self, root: str, composed: Any) -> Any:
        """Hand the root `root` the image of `composed`, a compose of it the generation holds no image of,
        with its block's programs for it and its run's lines said in its blocks' words: the composed root
        it was handed before. The image holds until an activation hands the root one of its generation, a
        followed value moves off the one `composed` states, or the holder closes. LookupError for a root not
        loaded or whose owner runs elsewhere."""
        with self._acting:
            self._owner(root)
            with self._lock:
                held, loaded = self._roots[root], self._loaded
            before = held.composed
            generation, rig = loaded
            self._give(rig, held, composed, self._programs_of(generation, rig, held, composed))

            return before

    def live(self, root: str) -> Any:
        """The composed root the root `root` runs, as a set composed it: by a new image, or at the image its
        generation holds of a followed row's value, which `image` handed or a load handed at the values a set
        chose (`_give_variant`). Each holds the composition a later set lays its values over. None where the
        root runs its generation's root read back, its own image or a variant of a root whose owner names no
        family, and for a root not loaded here."""
        with self._lock:
            held = self._roots.get(root)

        return held.composed if held is not None and held.composed is not held.handed else None

    def starts_together(self, root: str) -> bool:
        """Whether the receiver of the root `root` starts its resources' channels together, as the laws of its
        owner's description state (`starts_port_together`); False where they state nothing."""
        with self._lock:
            held, (_generation, rig) = self._roots[root], self._loaded
        stated = getattr(rig.graph.nodes[held.node].description.laws, "starts_port_together", None)

        return bool(stated()) if stated is not None else False

    def left(self, root: str) -> Mapping[str, blocks.StepEnded]:
        """The failed step that took each resource of the root `root` down last where one did, by the name
        its image's resource row states. LookupError for a root not loaded or whose owner runs
        elsewhere."""
        with self._lock:
            self._owner(root)

            return dict(self._roots[root].left.steps)

    def root_owner(self, root: str) -> owner.Owner:
        """The owner that holds the root `root` open. LookupError for a root not loaded or whose owner runs
        elsewhere."""
        return self._owner(root)

    def outdated(self, root: str) -> Optional[Finding]:
        """The refusal of the root `root` of the generation last loaded or activated whose files name a fact of
        this machine that moved since its compose (`holder_roots.outdated`); None where nothing moved, and before
        any load."""
        loaded = self._loaded
        if loaded is None or root not in loaded[0].roots():
            return None

        return holder_roots.outdated(*loaded, root)

    def lacked(self) -> Mapping[str, Finding]:
        """The finding of each root whose Context's values the generation last loaded or activated holds no
        image of, by root, naming the values and `nxs compose`."""
        return self._lacked

    @contextlib.contextmanager
    def relaying(self, say: Callable[[str], None]) -> Iterator[None]:
        """While the `with` body runs, each line a root's block logs of its own in its words on this thread
        also goes to `say`: what the run changed (`owner.worded`). So does each line a program of the root's
        owner says (`_told`). A run on another thread, as a bring-up nxsd's resident runs, says its lines to
        the holder's `say` alone. A line whose reader is gone is dropped (`owner.passed_over`)."""
        before = getattr(self._relays, "say", None)
        self._relays.say = owner.passed_over(say)
        try:
            yield
        finally:
            self._relays.say = before

    def acting(self) -> ContextManager[Any]:
        """The action lock, which an action that makes several calls on the roots holds across them, as nxsd
        runs each action but `describe`: a re-entrant lock each member that runs a root's request or hands an
        image also takes."""
        return self._acting

    @contextlib.contextmanager
    def holding(self, root: str) -> Iterator[None]:
        """The action lock, and the bus of the root `root` held for this thread, across the `with` body, where
        its owner's hold is a bus (`lock`): a step of the root on another thread, and a transfer another thread
        makes on that bus, waits for the body's end. LookupError for a root not loaded or whose owner runs
        elsewhere, OSError where the bus's lock does not come within its wait."""
        with self._acting:
            self._owner(root)
            with self._lock:
                hold = self._roots[root].hold
            if not callable(getattr(hold, "lock", None)):
                yield
                return
            hold.lock()
            try:
                yield
            finally:
                hold.unlock()

    @property
    def generation(self) -> Optional[generations.Generation]:
        """The generation last loaded or activated, None before any and where its declaration was refused."""
        loaded = self._loaded

        return loaded[0] if loaded is not None else None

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

    def _reader(self, root: str) -> Callable[[str, Sequence[str], int], Optional[Tuple[int, ...]]]:
        """The reader of the cells of a node of the root `root` (`cells`)."""
        return lambda node, rows, array: self.cells(root, node, rows, array)

    def tell(self, line: str) -> None:
        """Say `line` where the lines of the holder's runs go: nxsd's journal, or the terminal of the tool's own
        process."""
        self._say(line)

    def _told(self, line: str) -> None:
        """Say `line`, which a program of a root's owner said, to the holder's `say` and to the sink the action
        on this thread names (`relaying`)."""
        self._say(line)
        self._relayed(line)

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

    def _refusing(self, opens: Callable[..., Any], generation: generations.Generation, rig: schema.Rig, name: str,
                  *more: Any) -> Any:
        """What `opens` answers for the root `name` of `generation` and `rig`, a load or an activation's move, else
        None for the refusal `load` names: kept (`_owner`), the root let go (`_let_go`), its line told (`_told`)."""
        try:
            return opens(generation, rig, name, *more)
        except ContractError as refused:
            with self._lock:
                self._refused[name] = str(refused)
            self._let_go(name)
            found = Finding.of("", refused)
            self._told(Finding("", f"{found.fact}, so it is not opened", found.alternatives))

            return None

    def _moved_up(self, generation: generations.Generation, rig: schema.Rig, name: str) -> Optional[owner.Ended]:
        """The root `name` handed its own image of `generation`, loaded where it is not, and how its bring-up ended
        where it moved and is not up on its image; None where it runs nothing."""
        self._reloaded(rig, name, holder_roots.owner_node(generation.root(name)))
        moved = name not in self._roots and self._load(generation, rig, name, pinned=False, own=True)
        held = self._roots.get(name)
        if held is None or held.root is None:
            return None
        if (moved or self._hand(generation, rig, name, held, own=True)) and _brings_up(held):
            with self.quiet(name):
                return held.root.up()

        return None

    def _reloaded(self, rig: schema.Rig, name: str, node: str) -> None:
        """Let the root `name` go (`_let_go`) where its owner node in `rig` is another than `node`'s held one, or
        runs here where it did not or the other way, so the activation loads it again."""
        held = self._roots.get(name)
        if held is None or (held.node == node and (held.root is not None) == holder_roots.runs_here(rig, node)):
            return
        self._let_go(name)

    def _let_go(self, name: str) -> None:
        """The root `name` out of the roots, a resident first letting it go (`closes_by`), then closed; nothing
        where it is not held."""
        with self._lock:
            held = self._roots.pop(name, None)
        if held is None:
            return
        if held.root is not None and self._closes is not None:
            self._closes(name)
        _closed(held)

    def _tally(self, root: str, ended: owner.Ended) -> owner.Ended:
        """`ended`, the root `root`'s Context it left added to the root's link errors' total."""
        with self._lock:
            holder_errors.tallied(self._roots[root], ended.record)

        return ended

    def _owner(self, root: str) -> owner.Owner:
        """The open owner of `root`. A RecordError of the refusal the last load kept for a root whose stored image
        or hold it refused, or of the finding it kept for one whose values it holds no image of (`lacked`), a new
        one each call; LookupError for another root not loaded or whose owner runs elsewhere."""
        with self._lock:
            held, names = self._roots.get(root), ', '.join(self._roots)
            refused = self._refused.get(root) or self._lacked.get(root)
        if held is None and refused is not None:
            raise RecordError(str(refused))
        if held is None:
            raise LookupError(f"{root}: no root {root} is loaded, its roots are {names or 'none'}")
        if held.root is None:
            raise LookupError(f"{root}: its owner {held.node} runs on another machine")

        return held.root

    def _load(self, generation: generations.Generation, rig: schema.Rig, name: str, pinned: bool = True,
              own: bool = False) -> bool:
        """Load the root `name` of `generation`, opened and handed its image, its own where `own`, where its owner
        runs here: whether it was opened. Where `pinned`, a root whose describing device holds another generation
        than the root pins (`holder_roots.pinned`), and one whose files name a fact of this machine that moved since
        its compose (`holder_roots.outdated`), are refused in one line and not loaded. A root whose values the
        generation holds no image of is closed again, as `load` states: no root stays open with no image."""
        composed = generation.root(name)
        node = holder_roots.owner_node(composed)
        if not holder_roots.runs_here(rig, node):
            with self._lock:
                self._roots[name] = _Held(node)
            return False
        refused = (holder_roots.pinned(generation, composed)
                   or holder_roots.outdated(generation, rig, name)) if pinned else None
        if refused is not None:
            self._say(refused)
            return False
        block = blocks.find(rig.graph.nodes[node].type)
        held = _Held(node, hold=block.hold(composed))
        nodes = tuple(composed.tree)
        # Its programs come with the image it is handed (`_give`).
        held.root = owner.Owner(composed, held.hold, {},
                                kept=lambda file, crc: holder_roots.found_image(*self._loaded, nodes, file, crc),
                                say=lambda line: _said(held, line), log=self._told)
        held.root.open()
        try:
            self._hand(generation, rig, name, held, own)
        except BaseException:
            # A root that is no holder's root keeps no hold: the next load opens it again.
            _closed(held)
            raise
        if held.composed is None:
            _closed(held)
            return False
        with self._lock:
            # A reader finds the root once it is open and handed its image.
            self._roots[name] = held

        return True

    def _hand(self, generation: generations.Generation, rig: schema.Rig, name: str, held: _Held,
              own: bool = False, follows: bool = False) -> bool:
        """Hand the open root `name` the image it wants of `generation`, its own where `own`, its run's lines
        said in its blocks' words: whether its image moved. A variant of a root whose owner's block names a
        family is handed composed as a set composes it (`_give_variant`). Any other image is the generation's
        root at that image, which `live` does not answer. A follow (`follows`) leaves an image a set composed
        (`image`) where the followed values are the ones it was composed at: the generation holds none of it."""
        composed = generation.root(name)
        moved, image = self._wanted(generation, rig, composed, held.root, own, follows)
        if image is None or _crc(image) == held.root.read().wanted_crc:
            return False
        live = held.composed is not held.handed
        if follows and live and holder_roots.composed_at(rig, composed, held.composed) == moved:
            return False
        if image != composed.image and getattr(holder_roots.block_of(rig, held.node), "family", None) is not None:
            return self._give_variant(generation, rig, name, held, moved, image)
        handed = dataclasses.replace(composed, image=image)
        self._give(rig, held, handed, self._programs_of(generation, rig, held, handed))
        held.handed = held.composed

        return True

    def _give_variant(self, generation: generations.Generation, rig: schema.Rig, name: str, held: _Held,
                      moved: Mapping[str, Mapping[str, int]], image: bytes) -> bool:
        """Hand the open root `name` of `held` its root composed at the followed values `moved`, at `image`, the
        generation's image of them (`holder_roots.variant_root`), so its programs, `live` and every reader of it
        see the variant: whether it was handed. A compose or programs of it that fail, of any kind, are the
        root's finding with `nxs compose` under it, before anything moved: the root keeps the image it runs."""
        try:
            variant = holder_roots.variant_root(rig, name, moved, image)
            programs = self._programs_of(generation, rig, held, variant)
        except (Exception, SystemExit) as failed:
            self._lack(name, Finding(name, f"the image of the row a set chose does not compose here: {failed}",
                                     ["nxs compose"]))
            return False
        self._give(rig, held, variant, programs)
        held.handed = None

        return True

    def _programs_of(self, generation: generations.Generation, rig: schema.Rig, held: _Held, composed: Any) -> Any:
        """The programs the owner's block of the root of `held` runs for `composed` (`holder_roots.programs`)."""
        return holder_roots.programs(blocks.find(rig.graph.nodes[held.node].type), generation, composed, held.node)

    def _give(self, rig: schema.Rig, held: _Held, composed: Any, programs: Any) -> None:
        """Hand the open root of `held` the image of `composed`, with `programs`, the programs its owner's block
        runs for it, its run's lines said in its blocks' words."""
        held.say = owner.worded(composed, lambda node: holder_roots.block_of(rig, node), self._say, own=self._relayed)
        held.root.image(composed, programs)
        held.composed = composed

    def _wanted(self, generation: generations.Generation, rig: schema.Rig, composed: Any, running: owner.Owner,
                own: bool = False, follows: bool = False) -> Tuple[Dict[str, Dict[str, int]], Optional[bytes]]:
        """The followed values that leave the root's own image and the image of `composed` they want: none and
        its own where `own` or where no followed row's value leaves the one its own image runs, else the variant
        of the values that leave it, its Context's or the ones a set chose (`holder_roots.chosen_moved`). The
        image None, its finding kept (`lacked`), for values the generation holds no image of."""
        moved = {} if own else holder_roots.chosen_moved(generation, rig, composed, running.values(), follows=follows)
        try:
            image = generation.image_at(composed.name, moved) if moved else composed.image
        except LookupError:
            # The owner loads no variant: the root runs its own image.
            image = composed.image
        lacks = f"generation {generation.id} {generation.lacks(composed.name, moved)}" if image is None else None
        self._lack(composed.name, None if lacks is None else Finding(composed.name, lacks, ["nxs compose"]))

        return moved, image

    def _lack(self, name: str, finding: Optional[Finding]) -> None:
        """Keep `finding` as the root `name`'s (`lacked`), in place of the one it had. None keeps none."""
        with self._lock:
            lacked = {root: found for root, found in self._lacked.items() if root != name}
            if finding is not None:
                lacked[name] = finding
            self._lacked = lacked


def _closed(held: _Held) -> None:
    """Close the root of `held` where it runs here, then its hold."""
    if held.root is not None:
        held.root.close()
    closing = getattr(held.hold, "close", None)
    if callable(closing):
        closing()


def _brings_up(held: _Held) -> bool:
    """Whether the root `held` holds runs a bring-up: it runs another image than the one it wants and is not up
    on that one."""
    snapshot = held.root.read()

    return snapshot.parsed_crc != snapshot.wanted_crc and not _up_on_wanted(snapshot)


def _up_on_wanted(snapshot: libroot.Snapshot) -> bool:
    """Whether the root of `snapshot` opened on a Context of this boot that is up, or runs with a resource down,
    on the image it wants. Its first step parses that image with no bring-up, so the holder adopts it."""
    record = snapshot.record
    verdict = context.Verdict.UP, context.Verdict.DEGRADED

    return (record.verdict in verdict and record.image_crc == snapshot.wanted_crc
            and bytes(record.boot_id) == context.boot_id_bytes())


def _crc(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


__all__ = ["Holder", "HolderBusy", "RootRead", "elsewhere", "moved_values", "outdated", "outdated_roots"]
