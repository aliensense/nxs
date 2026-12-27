# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The holder as nxsd's resident: every root it holds open here stepped by
libnxs on a thread of its own (`nxs._libnxs_resident`), each root's
consumer rows started while they are wanted and its followed values
watched, and each connection to the listening socket served on a thread of
its own, which the serve shuts down and joins before it returns. A row's
needs and inputs, and a followed value, are fields of a block's slice:
their bits are read here from the root's slices, once, and libnxs reads
them at each step. A park waits for its root's consumers'
ends, and a bring-up of a root from its first step, a request's or the
root's own due work, runs with the root's consumers ended, which start
again once it ended (`Holder.consumers_by`). A followed value that moves hands the root
the image its values want (`Holder.follow`) on a thread of the serve's,
so the root's own thread never waits for the action lock an action holds
(`Holder.acting`), and the root's machine makes that bring-up due. After each request the roots of a generation activated
since are handed to the resident: a root it does not step yet is added,
and a root it steps takes that generation's rows and followed values. A
root that generation lacks is dropped, its consumers ended, and closed. A
root the holder closes to load it again, its owner node moved, is dropped
first and added again at the next sync. An idle tick runs in libnxs alone."""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import os
import socket
import threading
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from nxs import _libnxs_resident as libres
from nxs import blocks, consumers, generations, holder_roots
from nxs.consumers import Need
from nxs.holder import Holder
from nxs.records import graph as rg
from nxs.suite import schema


#: How long a root waits whose follow a device does not judge yet, until it is asked again: a look's period.
ASK_AGAIN_S = 0.5


@dataclasses.dataclass
class _Handed:
    """What a resident holds of the holder's roots and lone nodes: the names it holds a slot for (`added`), and
    the generation each one's rows were last handed from, refused or not (`rows`)."""

    added: Set[str] = dataclasses.field(default_factory=set)
    rows: Dict[str, int] = dataclasses.field(default_factory=dict)


def serve(holder: Holder, listen: socket.socket, served: Callable[[socket.socket], None],
          say: Callable[[str], None] = print, now: Optional[Callable[[], int]] = None,
          wake: Optional[Callable[[int], int]] = None) -> int:
    """Run the resident over each root `holder` holds open here, of the
    current generation, until a stop: its status, 0 for SIGTERM or SIGINT.
    Each connection to `listen` runs `served` on a thread of its own, then
    hands the resident the roots of a generation activated since (`_sync`),
    also where `served` raised.
    A stop shuts each connection still open down and `serve` returns once
    each one's thread has ended, its sync with it. `say` takes each line of a root or a consumer and each refusal of a
    root handed on so. `now` and `wake` are a test's clock. OSError where
    libnxs refuses a root, its rows or the socket at the start."""
    handed = _Handed()
    connections = _Connections()
    follows = _Follows(holder, say)

    def served_then_synced(connection: socket.socket) -> None:
        try:
            served(connection)
        finally:
            # Whatever the action changed before it ended is handed on, an action that raised too.
            with holder.acting():
                try:
                    _sync(resident, holder, handed, say)
                except (OSError, LookupError) as refused:
                    say(f"nxsd: {refused}")

    resident = libres.Resident(connection=lambda fd: connections.serve(served_then_synced, fd),
                               moved=follows.moved, log=say, now=now, wake=wake)
    holder.consumers_by(resident.ended, lambda name: _held(resident, name, say))
    holder.closes_by(lambda name: _let_go(resident, name, handed))
    follows.start()
    try:
        with holder.acting():
            _sync(resident, holder, handed, say)
        _checked(resident.listen(listen.fileno()), "the listening socket")

        return resident.run()
    finally:
        connections.end()
        follows.end()
        holder.consumers_by(None, None)
        holder.closes_by(None)
        resident.close()


def rows(generation: Any, root: str, together: bool = False) -> List[Tuple[libres.Row, Tuple[Any, ...]]]:
    """The consumer rows of the root `root` of `generation` as libnxs takes
    them, each with the arrays its pointers name, and `together` in each
    (`Holder.starts_together`). LookupError for a row whose resource,
    schedule, need or input the root's image lacks."""
    composed = generation.root(root)
    records = _records(composed.image, root)
    out = []
    for row in map(consumers.row_of, composed.consumers):
        out.append(libres.row(row.name, row.argv, consumers.env_lines(row), row.claim,
                              [field(generation, root, need) for need in row.needs],
                              [field(generation, root, need) for need in row.inputs],
                              _index(records.resource, row.resource, root, "resource"), row.restarts,
                              _index(records.schedule, row.on_error, root, "schedule"), row.open_ms, row.grace_ms,
                              together))

    return out


def unreached(generation: Any) -> Iterator[Tuple[Any, Any]]:
    """Each pod node of `generation`'s declaration that no root reaches, with its block, in the declaration's
    order (`suite.declared_pods`): a node whose type no block plans is left out."""
    from nxs.suite import declared_pods

    reached = {member for name in generation.roots() for member in generation.root(name).slices}
    for node in declared_pods(str(generation.declaration_file())):
        block = None if node.name in reached else blocks.find(node.module)
        if block is not None:
            yield node, block


def reached(generation: Any) -> Iterator[Tuple[Any, Any, str]]:
    """Each pod node of `generation`'s declaration that a root reaches, with its block and the first root that
    reaches it, in the declaration's order (`suite.declared_pods`): a node whose type no block plans is left out."""
    from nxs.suite import declared_pods

    reaching = {}
    for name in generation.roots():
        for member in generation.root(name).slices:
            reaching.setdefault(member, name)
    for node in declared_pods(str(generation.declaration_file())):
        block = blocks.find(node.module) if node.name in reaching else None
        if block is not None:
            yield node, block, reaching[node.name]


def lone(generation: Any) -> Dict[str, List[Tuple[libres.Row, Tuple[Any, ...]]]]:
    """The consumer rows of each node of `generation` no root reaches whose block states `resident`, by
    node, as libnxs takes them: rows of no resource, need or schedule."""
    out = {}
    for node, block in unreached(generation):
        stated = getattr(block, "resident", None)
        rows = stated(node, generations.View.of(generation, node.name, block.family)) if stated else ()
        if rows:
            out[node.name] = [libres.row(row.name, row.argv, consumers.env_lines(row), row.claim,
                                         restarts=row.restarts, open_ms=row.open_ms,
                                         grace_ms=row.grace_ms) for row in map(consumers.row_of, rows)]
    return out


def followed(generation: Any, root: str) -> List[libres.Value]:
    """The values of the root `root` of `generation` a holder follows: each followed row's value of the same name,
    where its block states one, and the value each block tells a restart of its device by (`configured_by`)."""
    composed, rig = generation.root(root), schema.load(str(generation.declaration_file()))
    told = [(node, getattr(holder_roots.block_of(rig, node), "configured_by", None)) for node in composed.slices]
    out = []
    for node, row in (*composed.follows, *((node, value) for node, value in told if value is not None)):
        try:
            out.append(field(generation, root, Need(node, row)))
        except LookupError:
            continue

    return out


def field(generation: Any, own: str, need: Need) -> libres.Value:
    """The bits of the value `need` names in its block's slice: of the root `need.root`, else of `own`.
    LookupError for a node or a value the root's slices lack."""
    root = need.root or own
    block = generation.root(root).slices.get(need.node)
    if block is None:
        raise LookupError(f"{own}: {need.node} has no slice in the root {root}")
    offset = 0
    for value in block.values:
        if value.name == need.value:
            return libres.value(block.index, offset, value.width, need.root or "")
        offset += value.width
    raise LookupError(f"{own}: {need.node} reads no value {need.value}")


def _sync(resident: libres.Resident, holder: Holder, handed: _Handed, say: Callable[[str], None]) -> None:
    """Hand `resident` each root `holder` holds open here of the generation it loaded last whose rows `handed`
    does not hold from that generation: a root it does not step yet is added first. A root or a lone node that
    generation lacks is dropped first, and each root the holder's activation left out is then closed
    (`Holder.release`). A root or a node whose add or rows the resident refuses is said in one line with
    `say`, and the roots and nodes after it are handed on. Where a root's file does not read, which nodes no root
    reaches is not known: that is said, the nodes stay as they are, and the roots go on. Nothing before the
    holder loads one, as where it refused the current generation's declaration."""
    generation = holder.generation
    if generation is None:
        return
    gone = list(holder.dropped())
    try:
        nodes = lone(generation)
        gone = [name for name in handed.rows if name not in generation.roots() and name not in nodes]
    except rg.RecordError as refused:
        say(f"nxsd: {refused}")
        nodes = {}
    for name in gone:
        # The generation lacks it: its consumers end before its root closes.
        _let_go(resident, name, handed)
    for name in holder.dropped():
        holder.release(name)
    _hand_roots(resident, holder, generation, handed, say)
    _hand_nodes(resident, generation, nodes, handed, say)


@contextlib.contextmanager
def _held(resident: libres.Resident, name: str, say: Callable[[str], None]) -> Iterator[None]:
    """The consumers of the root `name` ended across the `with` body and started again by `resident` after it
    (`nxs._libnxs_resident.Resident.hold`). A root the resident does not step yet, as one an activation opens
    before the next sync, runs no consumer, so nothing is held. The release never replaces what the body
    returned or raised: a root dropped while the hold stood holds no hold to give back, and any other refusal
    is said."""
    held = resident.hold(name)
    if held not in (0, -errno.ENOENT):
        raise OSError(-held, os.strerror(-held), f"{name}: the hold of its consumers")
    try:
        yield
    finally:
        if held == 0 and (released := resident.release(name)) not in (0, -errno.ENOENT):
            say(f"nxsd: {name}: the release of its consumers: {os.strerror(-released)}")


def _let_go(resident: libres.Resident, name: str, handed: _Handed) -> None:
    """Drop the root or the lone node `name` from `resident`, where it holds a slot for it, before the holder
    closes it: its consumers end, its thread ends, and the next sync adds a root the holder opens in its
    place."""
    handed.rows.pop(name, None)
    if name in handed.added:
        handed.added.discard(name)
        _checked(resident.drop(name), name)


def _hand_roots(resident: libres.Resident, holder: Holder, generation: Any, handed: _Handed,
                say: Callable[[str], None]) -> None:
    """Hand `resident` the rows of each root `holder` holds open here of `generation` that `handed` does not
    hold from it, a root it does not step yet added first."""
    def added_and_rowed(name: str) -> None:
        if name not in handed.added:
            _checked(resident.add(holder.root_owner(name).open_root()), name)
            handed.added.add(name)
        _rows(resident, generation, name, holder.starts_together(name))

    for name, read in holder.read().items():
        if read.here and name in generation.roots():
            _once(handed, name, generation.id, say, added_and_rowed)


def _hand_nodes(resident: libres.Resident, generation: Any, nodes: Dict[str, List[Tuple[libres.Row, Tuple[Any, ...]]]],
                handed: _Handed, say: Callable[[str], None]) -> None:
    """Hand `resident` the consumer rows of each lone node of `generation` that `handed` does not hold from it."""
    def rowed(name: str) -> None:
        _checked(resident.rows(name, [row for row, _kept in nodes[name]]), f"{name}: its consumer rows")
        handed.added.add(name)

    for name in nodes:
        _once(handed, name, generation.id, say, rowed)


def _once(handed: _Handed, name: str, generation: int, say: Callable[[str], None],
          hand: Callable[[str], None]) -> None:
    """`hand` the root or the lone node `name` once for the generation numbered `generation`, recorded in
    `handed` whether the resident takes it or not: a refusal is said in one line, and the next name goes on."""
    if handed.rows.get(name) == generation:
        return
    handed.rows[name] = generation
    try:
        hand(name)
    except (OSError, LookupError) as refused:
        say(f"nxsd: {refused}")


def _rows(resident: libres.Resident, generation: Any, name: str, together: bool) -> None:
    """Hand `resident` the consumer rows and the followed values of the root `name` of `generation`, `together` in
    each row. A row
    set the resident does not take, or one row of it past a row's bounds, is refused in one line that names
    why and that the root runs with no consumers, with its next step, a compose that writes the rows again."""
    try:
        built = rows(generation, name, together)
        refused = resident.rows(name, [row for row, _kept in built])
        why = os.strerror(-refused) if refused != 0 else None
    except ValueError as past:
        why = str(past).split("\n")[0]  # a finding's fact: its next steps stand under this line
    if why is not None:
        raise LookupError(f"{name}: its consumer rows are refused ({why}), so {name} runs with no consumers\n"
                          "  - nxs compose")
    _checked(resident.follow(name, followed(generation, name)), f"{name}: its followed values")


def _checked(rc: int, what: str) -> None:
    if rc != 0:
        raise OSError(-rc, os.strerror(-rc), what)


def _index(find: Callable[[str], Optional[int]], name: Optional[str], root: str, what: str) -> int:
    """The row of the image's `what` named `name`, `libres.NONE` for no name. LookupError for a name it lacks."""
    if name is None:
        return libres.NONE
    if (found := find(name)) is None:
        raise LookupError(f"{root}: its image has no {what} {name}")

    return found


def _records(image: bytes, root: str) -> rg.GraphRecords:
    """The records of the root `root`'s image `image`: its resources and schedules by name. RecordError,
    naming the root, for an image a reader refuses."""
    return rg.read_image(image, root)


class _Connections:
    """The connections one serve runs, each on a thread of its own, which `end` ends: a serve's thread
    outlives no serve, so none runs a sync after the serve's caller moved on."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: Dict[threading.Thread, socket.socket] = {}

    def serve(self, served: Callable[[socket.socket], None], fd: int) -> None:
        """Serve the client `fd` on a thread of its own, closed once `served` returns."""
        connection = socket.socket(fileno=fd)
        thread = threading.Thread(target=self._serve_one, args=(served, connection), daemon=True)
        with self._lock:
            self._open[thread] = connection
        thread.start()

    def end(self) -> None:
        """Shut each connection still open down, so a read or a question waiting on its client returns, then
        wait for each thread."""
        with self._lock:
            threads = list(self._open)
            for connection in self._open.values():
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    # A client already gone leaves nothing to shut down: its thread ends on its own.
                    continue
        for thread in threads:
            thread.join()

    def _serve_one(self, served: Callable[[socket.socket], None], connection: socket.socket) -> None:
        try:
            served(connection)
        finally:
            # Closed under the lock, so `end` never shuts down a descriptor another open took.
            with self._lock:
                del self._open[threading.current_thread()]
                connection.close()


class _Follows:
    """The roots whose followed values moved, each handed the image its values want on one thread of the
    serve's (`Holder.follow`), in the order they moved, a root once while it waits. The root's thread
    only names the root: a park holds the action lock while it waits on that thread for its consumers' ends,
    and a sync holds it while the resident ends that thread."""

    def __init__(self, holder: Holder, say: Callable[[str], None]) -> None:
        self._holder = holder
        self._say = say
        self._due: List[str] = []
        self._ended = False
        self._wake = threading.Condition()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def moved(self, root: str) -> None:
        """Name `root` as moved: its follow runs on the serve's thread."""
        with self._wake:
            if root not in self._due:
                self._due.append(root)
            self._wake.notify()

    def end(self) -> None:
        """End the thread once the follow in hand returns; a root still named is not followed."""
        with self._wake:
            self._ended = True
            self._wake.notify()
        self._thread.join()

    def _run(self) -> None:
        while (root := self._next()) is not None:
            if not _moved(self._holder, root, self._say):
                with self._wake:
                    if not self._ended:
                        self._wake.wait(ASK_AGAIN_S)
                self.moved(root)

    def _next(self) -> Optional[str]:
        """The next root named, None once `end` came."""
        with self._wake:
            while not self._due and not self._ended:
                self._wake.wait()
            return None if self._ended else self._due.pop(0)


def _moved(holder: Holder, root: str, say: Callable[[str], None]) -> bool:
    """Hand the root `root` the image its moved values want; a root the holder does not hold, and an image of it
    the reader refuses, is said, and the thread goes on. False where a device does not say yet whether somebody
    chose its value (`holder_roots.Untold`): the root is asked again."""
    try:
        holder.follow(root)
    except holder_roots.Untold:
        return False
    except (LookupError, rg.RecordError) as refused:
        say(str(refused))

    return True


__all__ = ["field", "followed", "lone", "reached", "rows", "serve", "unreached"]
