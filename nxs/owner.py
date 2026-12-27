# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The owner of a root (ADR 0047): it runs a root's image, the hold its
block gives and the programs its block names. A door's row commit in
`nxs/personality/converge.py` runs outside it, as a scan law's door read
on its hold does.

An owner holds one of two call paths. With no open root it makes libnxs's
run calls: each call opens the root's Context, the record libnxs writes
under the root's name, or none for a transient owner. With the root open
(`Owner.open`) it runs the root of `nxs_root.h`, which keeps its image, its
Context and its report across calls and steps at the owner's clock. Each
call answers how it ended."""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import functools
import re
import threading
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

from nxs import _libnxs_context as context
from nxs import _libnxs_graph as graph
from nxs import _libnxs_root as libroot
from nxs import blocks, runners
from nxs._generated_constants import NxsMap
from nxs.records import graph as rg
from nxs.records import programs as rp

#: What a program answers where its change takes effect at the next boot (`NXS_EREBOOT`, nxs.h).
REBOOT = 1025
#: The entry a status pass asks the readiness of the owner's block by (`NXS_OWNER_READINESS`, nxs.h).
READINESS_ENTRY = graph.NONE
#: The program that answers that readiness, by its name among the block's programs: 0 where the owner serves.
READINESS = "readiness"


@dataclasses.dataclass(frozen=True)
class RootStep:
    """A step a program states for an administrator: the line it says, the
    command that takes it, without `sudo`, the staged directory's name
    under `<store>/staged/`, None for none, and the boot files it lands,
    each by the machine's path and the sha256 of its bytes, which a done
    step records as landed (`store.boot_file_landed`)."""

    line: str
    argv: Tuple[str, ...]
    staged: Optional[str] = None
    lands: Tuple[Tuple[str, str], ...] = ()


def _no_stage(step: RootStep) -> None:
    """The stage of a run whose owner keeps no root step."""
    del step


@dataclasses.dataclass(frozen=True)
class Run:
    """What a program of the owner's block is run with: the resource the
    step acts for, by its name, None for none, the step's value, the
    stage that keeps a root step the program states, where its lines go,
    and the options of the action that runs it, by the option's name
    (`source` for `nxs install --from`)."""

    resource: Optional[str]
    value: int
    stage: Callable[[RootStep], None] = dataclasses.field(default=_no_stage, compare=False, repr=False)
    log: Callable[[str], None] = dataclasses.field(default=print, compare=False, repr=False)
    options: Mapping[str, Any] = dataclasses.field(default_factory=dict, compare=False, repr=False)


#: The run's option that names the bundle directory of `nxs install --from`.
SOURCE = "source"
#: A program of the owner's block: what it is run with, to 0, `REBOOT` or a negative errno that refuses the step.
Program = Callable[[Run], int]


def node_install(install: Callable[..., None]) -> int:
    """A node package's `install` program as `nxs install` runs every block's: the package's `install`
    step, its lines printed, the node not named on the command line. 0 once the node installed.
    InstallError names a refusal by its own text."""
    install(print, named=False)

    return 0


@dataclasses.dataclass(frozen=True)
class Ended:
    """How a call on a root ended: what the library returned, where the run
    ended (`nxs._libnxs_graph.GraphReport`), the root's Context as the call
    left it, the values a set or a row read answered, the consumers a
    park's wait left running past their stop grace (`Holder.down`), and the
    root steps the root's programs staged during the call."""

    rc: int
    report: graph.GraphReport
    record: context.ContextRecord
    values: Tuple[int, ...] = ()
    left: Tuple[str, ...] = ()
    steps: Tuple[RootStep, ...] = ()

    @property
    def state(self) -> str:
        """The name of the root's Context verdict, any of them (`NxsMap.ContextVerdict`)."""
        return NxsMap.ContextVerdict._NAMES[self.record.verdict]


def _index(names: Sequence[str], name: str) -> int:
    """The index of `name` among `names`, the first index past them for a
    name they lack, which the library refuses as a row the image has not."""
    return names.index(name) if name in names else len(names)


def _named(held: Mapping[str, Any], name: str, fact: str) -> Any:
    """What `held` holds under `name`. LookupError says `fact` and the names it holds."""
    if name not in held:
        raise LookupError(f"{fact} {', '.join(held) or 'none'}")
    return held[name]


def _image_records(composed: Any) -> rg.GraphRecords:
    """The records of the image of the root `composed`, which name its blocks, schedules, resources and program
    rows. RecordError, naming the root, for an image a reader refuses."""
    return rg.read_image(composed.image, composed.name)


def _closed(root: str, member: str) -> LookupError:
    return LookupError(f"{root}: {member} needs the root open (Owner.open)")


class _Calls:
    """The path of an owner with no open root: libnxs's run calls, each in
    the root's stored Context, or in none for a transient owner."""

    def __init__(self, owner: "Owner") -> None:
        self._owner = owner

    def _call(self, run: Callable[[Any], Any]) -> Ended:
        """One graph call in the root's Context: `run` takes the Context's handle."""
        o = self._owner
        with context.open(None if o._transient else o._composed.name) as ctx:
            found = run(ctx)
            rc, report = found if isinstance(found, tuple) else (found.rc, found)
            return Ended(rc, report, ctx.read())

    def stage(self, step: RootStep) -> None:
        # A run with no open root keeps no root step: an open root's request carries them on its end.
        _no_stage(step)

    def up(self, resources: int) -> Ended:
        o = self._owner
        if resources:
            raise _closed(o._composed.name, "up of named resources")
        return self._call(lambda ctx: graph.up2(o._hold, o._composed.image, o, ctx))

    def run(self, schedule: int, resource: Optional[int]) -> Ended:
        o = self._owner
        return self._call(lambda ctx: graph.run(o._hold, o._composed.image, o, ctx, schedule, resource))

    def tick(self, now_us: int) -> Ended:
        o = self._owner
        return self._call(lambda ctx: graph.tick(o._hold, o._composed.image, o, ctx, now_us))

    def status(self) -> Ended:
        o = self._owner
        return self._call(lambda ctx: graph.status(o._hold, o._composed.image, o, ctx))

    def ask(self, node: str, program: str, staged: Mapping[int, int]) -> Ended:
        o = self._owner
        return self._call(lambda ctx: graph.ask(o._hold, o._composed.image, o, ctx, node, program, staged))

    def set(self, node: str, row: str, value: int) -> Ended:
        return self._owner.ask(node, "set", {row: value})

    def image(self, composed: Any) -> None:
        del composed
        raise _closed(self._owner._composed.name, "image")

    def park(self) -> Ended:
        raise _closed(self._owner._composed.name, "park")

    def cells(self, node: str, row: str, count: int, array: int) -> Ended:
        del node, row, count, array
        raise _closed(self._owner._composed.name, "cells")

    def due(self) -> Ended:
        raise _closed(self._owner._composed.name, "due")

    def read(self) -> libroot.Snapshot:
        raise _closed(self._owner._composed.name, "read")

    def step(self, now_us: int) -> Tuple[int, int]:
        del now_us
        raise _closed(self._owner._composed.name, "step")

    def open_root(self) -> libroot.Root:
        raise _closed(self._owner._composed.name, "open_root")

    def close(self) -> None:
        """Nothing is open."""


class _Kept:
    """The path of an owner that holds its root open: the requests and the
    step of `nxs_root.h` on the root `root`, which answers the owner's
    callbacks for its life."""

    def __init__(self, owner: "Owner", root: libroot.Root) -> None:
        self._owner = owner
        self._root = root
        # The steps of the request each thread runs: a request's programs run on its caller's thread, and a due
        # work's on the root's own, which no caller's end takes.
        self._staged = threading.local()

    def stage(self, step: RootStep) -> None:
        if (staged := getattr(self._staged, "steps", None)) is not None:
            staged.append(step)

    def _request(self, asked: libroot.Asked) -> Ended:
        """One request in its turn: the Context is the store's, where the root keeps it, and its end carries the
        root steps its programs staged on this thread."""
        self._staged.steps = staged = []
        try:
            out = self._root.request(asked)
        finally:
            self._staged.steps = None

        return Ended(int(out.rc), graph._graph_report(out.report), context.read(self._owner._composed.name),
                     tuple(int(v) for v in out.values[:out.count]), steps=tuple(staged))

    def image(self, composed: Any) -> None:
        self._owner._rebind(composed)
        if (rc := self._root.image(composed.image)) != 0:
            raise OSError(-rc, f"{composed.name}: the root takes no image of {len(composed.image)} bytes")

    def up(self, resources: int) -> Ended:
        return self._request(libroot.Asked(work=libroot.Work.UP, resources=resources))

    def park(self) -> Ended:
        return self._request(libroot.Asked(work=libroot.Work.PARK))

    def run(self, schedule: int, resource: Optional[int]) -> Ended:
        which = graph.NONE if resource is None else resource
        return self._request(libroot.Asked(work=libroot.Work.RUN, schedule=schedule, resource=which))

    def ask(self, node: str, program: str, staged: Mapping[int, int]) -> Ended:
        """The schedule of the node's program row, for its resource: a root has no request that stages rows."""
        row = self._owner._program(node, program)
        if staged or row is None or row.schedule is None:
            raise LookupError(f"{node} {program}: an open root runs a program by its schedule alone, and "
                              f"{'it stages no row' if staged else 'no schedule runs it'}")
        return self.run(row.schedule, row.resource)

    def set(self, node: str, row: str, value: int) -> Ended:
        block, param = self._owner._row(node, row)
        setter = self._owner._program(node, "set")
        entry = setter.entry if setter is not None and setter.entry is not None else graph.NONE
        return self._request(libroot.Asked(work=libroot.Work.SET, block=block, entry=entry, param=param,
                                           value=value & 0xFFFFFFFF))

    def cells(self, node: str, row: str, count: int, array: int) -> Ended:
        block, param = self._owner._row(node, row)
        return self._request(libroot.Asked(work=libroot.Work.CELLS, block=block, param=param, array=array,
                                           count=count))

    def due(self) -> Ended:
        # With nothing due the root answers the BRING asked with -EALREADY.
        snapshot = self._root.read()
        return self._request(libroot.Asked(work=snapshot.due or libroot.Work.BRING, resource=snapshot.due_resource))

    def read(self) -> libroot.Snapshot:
        return self._root.read()

    def step(self, now_us: int) -> Tuple[int, int]:
        return self._root.step(now_us)

    def open_root(self) -> libroot.Root:
        return self._root

    def tick(self, now_us: int) -> Ended:
        del now_us
        raise LookupError(f"{self._owner._composed.name}: an open root steps itself (Owner.step), so it takes no tick")

    def status(self) -> Ended:
        raise LookupError(f"{self._owner._composed.name}: an open root reads its status at its step (Owner.step)")

    def close(self) -> None:
        self._root.close()


class Owner(graph.GraphEnv):
    """One root's owner. `composed` is the root's image (`nxs.compose.Composed`),
    `hold` the handle the calls take, which the owner's block gives and the
    caller keeps open, and `programs` the programs that block runs itself,
    by name: the image maps each entry of the block's steps to a program
    row's name. The program `READINESS`, where the block names one,
    answers a status pass's ask of the block's readiness, else the owner
    names none. `kept` answers an image by its name and CRC, `say` takes
    each line of a run, and `log` each line its programs say (`Run.log`).
    A `transient` owner runs in a Context no store keeps.
    The constructor opens nothing. `open` opens the root, `close` closes it,
    and the owner is a context manager over the two."""

    def __init__(self, composed: Any, hold: Any, programs: Mapping[str, Program],
                 kept: Optional[Callable[[str, int], Optional[bytes]]] = None,
                 say: Optional[Callable[[str], None]] = None, transient: bool = False,
                 log: Callable[[str], None] = print) -> None:
        super().__init__()
        self._composed = composed
        self._hold = hold
        self._programs = dict(programs)
        self._kept = kept
        self._say = say
        self._transient = transient
        self._log = log
        self._files: Mapping[Tuple[str, int], bytes] = {}
        self._raised: Optional[str] = None
        self._path: Any = _Calls(self)
        graph.load(runners.libraries())

    def __enter__(self) -> "Owner":
        self.open()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def open(self) -> None:
        """Open the root by its name on the hold (`nxs_root_open`): the calls
        run through it until `close`. The root is stepped once at the
        owner's clock (`context.now_us`) before it holds an image, a step
        that runs nothing: a root stamps its works with its last step's
        time, so a request before any other step is stamped on the clock a
        reader of its snapshot reads. OSError with `EBUSY` for a root of
        that name open already, and with the step's errno where it fails."""
        root = libroot.Root(self._composed.name, self._hold, self)
        if (rc := root.step(context.now_us())[0]) < 0:
            root.close()
            raise OSError(-rc, f"{self._composed.name}: its first step failed")
        self._path = _Kept(self, root)

    def close(self) -> None:
        """Close the root, its Context and report kept in the store: the calls are the run calls again."""
        self._path.close()
        self._path = _Calls(self)

    def find_image(self, name: str, crc: int) -> Optional[bytes]:
        if (name, crc) in self._files:
            return self._files[(name, crc)]
        return self._kept(name, crc) if self._kept is not None else None

    def owner(self, block: int, entry: int, resource: Optional[int], value: int) -> int:
        # The programs are the root's own block's, the image's first: no other block runs through its owner.
        if entry == READINESS_ENTRY:
            ready = self._programs.get(READINESS) if block == 0 else None
            return -errno.ENOENT if ready is None else int(ready(Run(self._resource(resource), value)))
        name = self._entries.get(entry) if block == 0 else None
        program = self._programs.get(name) if name is not None else None
        if program is None:
            self.log(self._unrun(block, entry, name))
            return -errno.ENOTSUP
        rc = int(program(Run(self._resource(resource), value, self._path.stage, self._log)))

        return -REBOOT if rc == REBOOT else rc

    def log(self, line: str) -> None:
        if self._say is not None:
            self._say(line)

    def raised(self, exc: BaseException) -> None:
        """Say the line of `exc`, which a callback of this owner raised, once while each next one raises the
        same: an open root's run returns to no caller that raises it."""
        line = f"{self._composed.name}: a callback of its owner raised {type(exc).__name__}: {exc}"
        if line != self._raised:
            self._raised = line
            self.log(line)

    def image(self, composed: Any, programs: Optional[Mapping[str, Program]] = None) -> None:
        """Hand the open root the image `composed` (`nxs_root_image`), which this owner runs from then on,
        with `programs`, its block's for that image, where given."""
        self._path.image(composed)
        if programs is not None:
            self._programs = dict(programs)

    def up(self, resources: int = 0) -> Ended:
        """Bring the root up by the per-resource policy, or on a live root join each resource whose bit
        `resources` sets (a bit for each resource row) that is down or parked, touching no resource that is up
        (`NXS_ROOT_UP`). A root that is not live runs its whole bring-up. 0 for the whole bring-up."""
        return self._path.up(resources)

    def park(self) -> Ended:
        """Park the open root: its PARK programs, then its park."""
        return self._path.park()

    def run(self, schedule: str, resource: Optional[str] = None) -> Ended:
        """Run the schedule named `schedule`, whole or for the resource named `resource`."""
        at = _index([s.name for s in self._records.schedules], schedule)
        only = _index([r.name for r in self._records.resources], resource) if resource is not None else None
        return self._path.run(at, only)

    def tick(self, now_us: int) -> Ended:
        """The executor's tick at `now_us`, the owner's monotonic clock in microseconds."""
        return self._path.tick(now_us)

    def status(self) -> Ended:
        """Every block's status once into its slice of the Context."""
        return self._path.status()

    def step(self, now_us: int) -> Tuple[int, int]:
        """The open root's step at `now_us`, the owner's monotonic clock in
        microseconds: the due work as a positive `nxs._libnxs_root.Work`, 0
        for none or a negative errno, and when to step again."""
        return self._path.step(now_us)

    def due(self) -> Ended:
        """Run the work the open root's last step found due: a BRING, a REJOIN or a DUE."""
        return self._path.due()

    def ask(self, node: str, program: str, args: Optional[Mapping[str, int]] = None,
            files: Optional[Mapping[Tuple[str, int], bytes]] = None, resource: Optional[str] = None) -> Ended:
        """Run the program `program` of the node `node`, each of `args` a row
        of the node staged for the run, `files` answering an image by its name
        and CRC for this call before `kept`. An open root runs the schedule of
        the program's row, for its resource. `resource` names the row of a
        program the node states once for each resource, which runs by its
        schedule for that resource. LookupError, before any call, for a node
        or a row the root has not, for a program the node states in several
        rows asked with no resource, and on an open root for `args` or a row
        no schedule runs."""
        rows = _named(self._composed.rows, node, f"{self._composed.name}: no node {node}, its nodes are")
        if resource is None:
            self._one(node, program)
        staged = {_named({r: i for i, r in enumerate(rows)}, row, f"{node}: no row {row}, its rows are"): value
                  for row, value in (args or {}).items()}
        scheduled = self._scheduled(node, program, resource, staged) if resource is not None else None
        self._files = dict(files or {})
        try:
            return self._path.run(*scheduled) if scheduled is not None else self._path.ask(node, program, staged)
        finally:
            self._files = {}

    def set(self, node: str, row: str, value: int) -> Ended:
        """Set the row `row` of the node `node`: with no open root its block's
        program `set`, asked with that row, and on an open root the runner's
        set, which answers the value in effect."""
        return self._path.set(node, row, value)

    def cells(self, node: str, row: str, count: int = 1, array: int = 0) -> Ended:
        """Read `count` rows of the node `node` from the row `row` on, of its
        cell array `array` (0 LIVE, 1 MIN, 2 MAX, 3 STEP), from the open root."""
        return self._path.cells(node, row, count, array)

    def read(self) -> libroot.Snapshot:
        """The open root's snapshot (`nxs_root_read`)."""
        return self._path.read()

    def open_root(self) -> libroot.Root:
        """The root `open` opened, which a resident steps (`nxs._libnxs_resident.Resident.add`)."""
        return self._path.open_root()

    def values(self, record: Optional[context.ContextRecord] = None) -> Dict[str, Dict[str, int]]:
        """Each block's values as the last status read left them in `record`,
        a call's `Ended.record`, else in the root's stored Context, by the
        node's name and the value's. LookupError for a transient owner asked
        with no record: it keeps no Context."""
        if record is None and self._transient:
            raise LookupError(f"{self._composed.name}: a transient owner keeps no Context, so its values are read "
                              f"from the record a call ended with")
        record = record if record is not None else context.read(self._composed.name)
        out: Dict[str, Dict[str, int]] = {}
        for name, block in self._composed.slices.items():
            read = {value.name: record.value(block, value.name) for value in block.values}
            out[name] = {value: found for value, found in read.items() if found is not None}
        return out

    @functools.cached_property
    def _records(self) -> rg.GraphRecords:
        """The image's records, which name its blocks, schedules, resources and program rows."""
        return _image_records(self._composed)

    @functools.cached_property
    def _entries(self) -> Dict[int, str]:
        """The name of each one-entry program row of the owner's block, by its entry."""
        out: Dict[int, str] = {}
        for row in self._records.programs:
            if row.block == 0 and row.entry is not None and row.schedule is None:
                out.setdefault(row.entry, row.name)
        return out

    def _rebind(self, composed: Any) -> None:
        """Run `composed` from now on: its records are read again at their first use."""
        self._composed = composed
        for cached in ("_records", "_entries"):
            self.__dict__.pop(cached, None)

    def _resource(self, row: Optional[int]) -> Optional[str]:
        """The resource of the row `row` by its name, None for none."""
        return self._records.resources[row].name if row is not None else None

    def _block(self, node: str) -> int:
        """The index of the block of `node`."""
        return next(b.block for b in self._records.blocks if b.name == node)

    def _program(self, node: str, program: str) -> Optional[rp.GraphProgram]:
        """The first program row of the block of `node` named `program`, None for none."""
        index = self._block(node)
        return next((p for p in self._records.programs if p.block == index and p.name == program), None)

    def _row(self, node: str, row: str) -> Tuple[int, int]:
        """The block of `node` and the index of its row `row`. LookupError for a node or a row the root has not."""
        rows = _named(self._composed.rows, node, f"{self._composed.name}: no node {node}, its nodes are")
        return self._block(node), _named({r: i for i, r in enumerate(rows)}, row, f"{node}: no row {row}, its rows are")

    def _unrun(self, block: int, entry: int, name: Optional[str]) -> str:
        """The line of a step the owner does not run: of another block, of an
        entry no program row of its block names, or of a name its programs lack."""
        owner = self._records.block(0).name
        if block != 0:
            return f"{self._records.block(block).name}: {owner} runs the programs of its own block alone"
        if name is None:
            return f"{owner} {entry}: no program row of {owner} names the entry {entry}"
        return f"{owner} {name}: its owner runs no program {name}"

    def _scheduled(self, node: str, program: str, resource: str, staged: Mapping[int, int]) -> Tuple[int, int]:
        """The schedule and the resource, by index, of the row of `program`
        of `node` stated for `resource`. LookupError for no such row, a row
        no schedule runs, or rows staged, which a schedule's run takes not."""
        row = self._program_row(node, program, resource)
        if row is None or row.schedule is None or staged:
            why = "it stages no row" if staged else f"no schedule runs it for {resource}"
            raise LookupError(f"{node} {program}: a program runs for one resource by its schedule alone, and {why}")

        return row.schedule, row.resource

    def _program_row(self, node: str, program: str, resource: str) -> Optional[Any]:
        """The row of `program` of `node` stated for `resource`, None for none."""
        index = self._block(node)

        return next((p for p in self._records.programs if p.block == index and p.name == program
                     and self._resource(p.resource) == resource), None)

    def _one(self, node: str, program: str) -> None:
        """LookupError where the block of `node` states `program` in several
        rows, one for each resource: the library would run the first."""
        index = self._block(node)
        rows = [p for p in self._records.programs if p.block == index and p.name == program]
        if len(rows) < 2:
            return
        schedule = self._records.schedules[rows[0].schedule].name if rows[0].schedule is not None else program
        each = ", ".join(self._resource(p.resource) or "none" for p in rows)
        raise LookupError(f"{node}: {program} is stated once for each of {each}, so it runs for one of them: "
                          f"run({schedule!r}, <resource>)")


#: A step's line as the executor logs it, `park 0: pump stop`, with the suffix of a soft step that
#: failed (its cause bracketed) or of a step skipped while its resource is out.
_STEP_LINE = re.compile(r"^(?P<schedule>[a-z-]+) (?P<index>\d+): .*?"
                        r"(?P<soft> failed(?: \(.*\))?, going on)?(?P<skipped> skipped: \S+ (?:down|is not running))?$")
#: A line a block logs of its own, `pump: primed`, by the block's name.
_OWN_LINE = re.compile(r"^(?P<block>\S+): ")
#: What the kernel adds to the words of a soft step that failed.
SOFT = ": failed, going on"


def worded(composed: Any, block_of: Callable[[str], Optional[Any]], say: Callable[[str], None],
           bench: bool = False, own: Optional[Callable[[str], None]] = None) -> Callable[[str], None]:
    """A `say` for the runs of `composed` that says each step's line, and
    each line a block logs of its own, in the words of the node's block
    (`blocks.Said`): `block_of` answers a node's block by its name, None for
    none. A block's `said` answers the words, or None for a line the bench
    alone reads, which `bench` says as the executor wrote it. Each `said` is
    handed the root's name and the last line of its node it kept to the
    bench, which this `say` keeps for the run. A line of no step and of no
    block, a line of a block with no `said` and a skipped step whose block
    words nothing are said as written, and so is a soft step that failed
    where its block words nothing, its cause in the runner's words. `own`
    takes besides each line a block logs of its own in its block's words,
    which is what the run changed."""
    records = _image_records(composed)
    kept: Dict[str, str] = {}

    def said(line: str) -> None:
        words, owned = _words(records, composed, block_of, line, kept)
        if words is not None:
            say(words)
        elif bench:
            say(line)
        if owned and own is not None:
            own(words)

    return said


def passed_over(say: Callable[[str], None]) -> Callable[[str], None]:
    """`say` for the lines said inside a root's run: a line whose reader is gone (`ConnectionError`), as a client
    that left or a closed output, is dropped, since it would end the run as a step that failed."""
    def said(line: str) -> None:
        with contextlib.suppress(ConnectionError):
            say(line)

    return said


def _taken(records: rg.GraphRecords, line: str) -> Optional[Tuple[Any, Any, Any]]:
    """The match of a step's line, the step and the block that took it; None for a line of no step the image holds."""
    m = _STEP_LINE.match(line)
    step = _step_of(records, m["schedule"], int(m["index"])) if m is not None else None
    return (m, step, records.block(step.block)) if step is not None else None


def _words(records: rg.GraphRecords, composed: Any, block_of: Callable[[str], Optional[Any]], line: str,
           kept: Dict[str, str]) -> Tuple[Optional[str], bool]:
    """`line` in its block's words, the line itself where no block words it, None for a bench line, and
    whether it is a line the block logged of its own that its block words (`blocks.OWN`).
    `kept` holds each node's last bench line, and takes this one where it is one. A soft step that
    failed is never a bench line: where its block words nothing, it is said as the runner wrote it."""
    taken = _taken(records, line)
    node = taken[2] if taken is not None else _owning(records, line)
    speak = getattr(block_of(node.name), "said", None) if node is not None else None
    if speak is None:
        return line, False
    if taken is not None and taken[0]["skipped"]:
        return None, False
    step = _said(records, composed, node, line, taken)
    words = speak(dataclasses.replace(step, before=kept.get(node.name)))
    if words is None:
        kept[node.name] = line
        return (line if step.soft else None), False

    return (words + SOFT if step.soft else words), step.program == blocks.OWN


def _owning(records: rg.GraphRecords, line: str) -> Optional[Any]:
    """The block of the image that logged `line` of its own, `<name>: ...`; None for none."""
    m = _OWN_LINE.match(line)
    return next((b for b in records.blocks if b.name == m["block"]), None) if m is not None else None


def _said(records: rg.GraphRecords, composed: Any, node: Any, line: str,
          taken: Optional[Tuple[Any, Any, Any]]) -> blocks.Said:
    """`line` of `node`'s block as its `said` reads it: the step `taken` took, else the block's own line."""
    m, step = (taken[0], taken[1]) if taken is not None else (None, None)
    at = step.resource if step is not None else node.resource
    resource = records.resources[at].name if at is not None and at < len(records.resources) else None

    return blocks.Said(node=node.name, line=line, program=step.entry if step is not None else blocks.OWN,
                       value=step.value if step is not None else 0, resource=resource,
                       soft=m is not None and m["soft"] is not None, attributes=composed.attributes.get(node.name, {}),
                       image=node.image or None, root=composed.name)


def _step_of(records: rg.GraphRecords, schedule: str, index: int) -> Optional[Any]:
    """The step `index` of the schedule named `schedule`, None for a schedule or a step the image lacks."""
    at = records.schedule(schedule)
    steps = records.schedules[at].steps if at is not None else ()
    return steps[index] if index < len(steps) else None


__all__ = ["Ended", "Owner", "Program", "REBOOT", "RootStep", "Run", "SOFT", "passed_over", "worded"]
