# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The graph calls of libnxs (`nxs.h`, The graph): what a graph image
states (`info`), the bring-up of the port it states (`up`, and `up2` with
the port Context the verdict lands in), one schedule run by its index,
whole or for one resource (`run`), one parameter set on a block outside
any schedule (`set_param`) and read back as the block holds it
(`read_param`), one program of a block run by its name (`ask`), the
executor's tick (`tick`) and every
block's status program into its slice of the Context (`status`). The
owner's side of a run is a `GraphEnv`: its image store,
the entries of its own blocks, its abort flag and its log, each called back
from inside the library while it runs. A run takes the port's bus lock for
one step at a time; the caller holds none. `set_param` runs under the
caller's lock. Inside `ending_when` a run on the calling thread ends at its
next step once the check holds. The library knows the image's schedules,
resources and blocks by index; `nxs.camera.graph` names them.

The library runs a `vm` and an `owner` block itself, and any other block
through the runner library that serves its kind. The first graph call loads
the runner library the pod block's description names
(`nxs.device_library`), which serves a pod door and a camera door."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from nxs import _libnxs as _base
from nxs.personality import _libnxs_device
from nxs._generated_constants import NxsMap
from nxs._libnxs import Bus, Refusal, Report, _LOG_FN, _Refusal, _Report, _report

#: Per thread, the check a run asks after each step's line (`ending_when`).
_ENDING = threading.local()
#: Per thread, each link's head as the probes of a run on the thread judged it (`probes`).
_PROBES = threading.local()

_NAME_LEN = 32
_STEP_LEN = 128
_SCHEDULES = NxsMap.GRAPH_SCHEDULES_MAX
_DIGEST_LEN = NxsMap.GRAPH_DIGEST_SIZE
#: A record's index for no block, no resource, no schedule and no step, `GRAPH_NONE`.
NONE = NxsMap.GRAPH_NONE
#: What the library says of a block whose runner kind no loaded library serves.
_NO_RUNNER = "no loaded runner library serves"
#: What `info` refuses an image with, by errno.
_INFO_REFUSALS = {errno.EBADF: "the image does not parse", errno.ENOEXEC: "it is no graph image",
                  errno.ENOENT: "a GRAPH record is missing", errno.EBADMSG: "a record is malformed"}


class _Summary(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * _NAME_LEN), ("digest", ctypes.c_uint8 * _DIGEST_LEN),
                ("num_blocks", ctypes.c_uint8), ("num_resources", ctypes.c_uint8),
                ("num_schedules", ctypes.c_uint8), ("steps", ctypes.c_uint8 * _SCHEDULES)]


assert ctypes.sizeof(_Summary) == 83, "nxs_graph_summary is 83 bytes: the name, the digest, three counts, 32 schedules"


class _Image(ctypes.Structure):
    _fields_ = [("data", ctypes.POINTER(ctypes.c_uint8)), ("len", ctypes.c_size_t)]


_FIND_FN = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32,
                            ctypes.POINTER(_Image))
_OWNER_FN = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8,
                             ctypes.c_uint8, ctypes.c_uint32)


class _Env(ctypes.Structure):
    _fields_ = [("find_image", _FIND_FN), ("owner", _OWNER_FN),
                ("abort", ctypes.POINTER(ctypes.c_int)), ("log", _LOG_FN),
                ("ctx", ctypes.c_void_p)]


class _Arg(ctypes.Structure):
    """`nxs_graph_arg`: one parameter an asked program stages on its block."""
    _fields_ = [("param", ctypes.c_uint8), ("reserved", ctypes.c_uint8 * 3), ("value", ctypes.c_uint32)]


class _GraphReport(ctypes.Structure):
    _fields_ = [("rc", ctypes.c_int), ("schedule", ctypes.c_uint8), ("step", ctypes.c_uint8),
                ("block", ctypes.c_uint8), ("program", ctypes.c_uint8), ("resource", ctypes.c_uint8),
                ("what", ctypes.c_char * _STEP_LEN),
                ("run", _Report), ("refusal", _Refusal)]


def _declare(lib: ctypes.CDLL) -> None:
    lib.nxs_graph_info.restype = ctypes.c_int
    lib.nxs_graph_info.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(_Summary)]
    lib.nxs_graph_up.restype = ctypes.c_int
    lib.nxs_graph_up.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
                                 ctypes.POINTER(_Env), ctypes.POINTER(_GraphReport)]
    lib.nxs_graph_set.restype = ctypes.c_int
    lib.nxs_graph_set.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
                                  ctypes.POINTER(_Env), ctypes.c_uint8, ctypes.c_uint8,
                                  ctypes.c_uint8, ctypes.c_uint32, ctypes.POINTER(_GraphReport)]
    lib.nxs_graph_read.restype = ctypes.c_int
    lib.nxs_graph_read.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
                                   ctypes.POINTER(_Env), ctypes.c_char_p, ctypes.c_uint8,
                                   ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(_GraphReport)]
    head = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(_Env), ctypes.c_void_p]
    lib.nxs_graph_run_program.restype = ctypes.c_int
    lib.nxs_graph_run_program.argtypes = head + [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(_Arg),
                                                 ctypes.c_size_t, ctypes.POINTER(_GraphReport)]
    for name, extra in (("nxs_graph_up2", []), ("nxs_graph_run", [ctypes.c_uint8, ctypes.c_uint8]),
                        ("nxs_port_tick", [ctypes.c_uint64]), ("nxs_port_status", [])):
        fn = getattr(lib, name)
        fn.restype = ctypes.c_int
        fn.argtypes = head + extra + [ctypes.POINTER(_GraphReport)]


_base._DECLARERS.append(_declare)
_declared: List[ctypes.CDLL] = []
#: Held while a library's graph calls are declared and its runner library loads: a library is
#: declared only once its runners are loaded, so no thread's first call runs before them.
_declaring = threading.Lock()


def _lib() -> ctypes.CDLL:
    """The library with the graph calls declared, whenever it was loaded,
    and its runner library loaded before the first call."""
    lib = _base._load()
    with _declaring:
        if lib not in _declared:
            _declare(lib)
            _libnxs_device.load_runners()
            _declared.append(lib)
    return lib


#: Each runner library `load` was handed, with why it did not load into libnxs, None for one that did.
_LOADED: Dict[Path, Optional[str]] = {}


def load(libraries: Iterable[Path]) -> None:
    """Load each of `libraries`, the runner libraries the families name
    (`nxs.runners.libraries`), into libnxs (`nxs_runners_load`), once a
    process each. One that does not load is kept with why, which the
    refusal of a block of its kind says."""
    for path in libraries:
        if path not in _LOADED:
            rc = _lib().nxs_runners_load(str(path).encode())
            _LOADED[path] = None if rc == 0 else f"{path}: {os.strerror(-rc)} loading it into libnxs"


@dataclass(frozen=True)
class GraphSummary:
    """What a graph image states: its name (the port's), the declaration's
    digest, its blocks, resources and schedules counted, and each
    schedule's steps by index."""

    name: str
    digest: bytes
    blocks: int
    resources: int
    schedules: int
    steps: Tuple[int, ...]


@dataclass(frozen=True)
class GraphReport:
    """Where a run ended: the verdict, the schedule by index, the failing
    step's index, block (`GRAPH_NONE` for none), program entry and
    resource (None for none), the failing step's line, the executor's
    report of it, and a runner's refusal or the run's reason."""

    rc: int
    schedule: Optional[int]
    step: Optional[int]
    block: int
    program: int
    resource: Optional[int]
    what: str
    run: Report
    refusal: Refusal

    @property
    def ok(self) -> bool:
        return self.rc == 0

    def reason(self) -> str:
        """Why the step failed: the runner's refusal or the run's reason,
        else the executor's fault, either with the register the fault named,
        else the errno."""
        at = (f" at {self.run.reg:#06x} (device {self.run.addr:#04x}, pc {self.run.pc})"
              if self.run.error and self.run.reg is not None else "")
        if self.refusal.reason:
            suffix = f" (errno {self.refusal.device_errno})" if self.refusal.device_errno else ""
            return f"{self.refusal.reason}{at}{suffix}"
        if self.run.error:
            where = at or f" (device {self.run.addr:#04x}, pc {self.run.pc})"
            return f"{self.run.error}{where}"
        if self.rc == -errno.ETIMEDOUT and self.block != NONE:
            return "the block's run did not end within the run's wait"
        return errno.errorcode.get(-self.rc, str(-self.rc))

    def __str__(self) -> str:
        if self.rc == 0:
            return "ok"
        return f"{self.what}: {self.reason()}" if self.what else self.reason()


@contextlib.contextmanager
def ending_when(check: Callable[[], bool]):
    """Every run on the calling thread inside the block ends at its next
    step once `check` holds (`after_step`): nxsd's bring-up of a port ends
    for a reload."""
    before = getattr(_ENDING, "check", None)
    _ENDING.check = check
    try:
        yield
    finally:
        _ENDING.check = before


@contextlib.contextmanager
def probes():
    """Each link's head as the runs on the calling thread inside the block
    judged it, a dict of `ProbeVerdict` by link that fills as a run logs
    each probe it ran (`probe_reported`): whoever ran the probe, the host's
    executor for a camera it runs or a pod's camera door for its configure,
    the run's line says the verdict. A link the block holds no verdict of
    ran no probe in it."""
    before = getattr(_PROBES, "verdicts", None)
    _PROBES.verdicts = verdicts = {}
    try:
        yield verdicts
    finally:
        _PROBES.verdicts = before


def probe_reported(link: str, verdict: int) -> None:
    """A run on the calling thread judged link `link`'s head `verdict` (`ProbeVerdict`)."""
    verdicts = getattr(_PROBES, "verdicts", None)
    if verdicts is not None:
        verdicts[link] = int(verdict)


def after_step(env: "GraphEnv") -> None:
    """What the library's log callback does after each step's line: the
    run of `env` ends before its next step once the calling thread's check
    holds (`ending_when`)."""
    check = getattr(_ENDING, "check", None)
    if check is not None and check():
        env.stop()


class GraphEnv:
    """The owner's side of a run, called back while the library runs:
    `find_image` answers an image of the owner's store by its name and the
    CRC-32 of its bytes, `owner` runs an entry of a block the owner runs, `log`
    takes one line per step and per decision of the policy. `stop` asks the
    run to end before its next step. Each callback answers what the base
    class does when the owner does not override it."""

    def __init__(self) -> None:
        self._abort = ctypes.c_int(0)

    def find_image(self, name: str, crc: int) -> Optional[bytes]:
        del name, crc
        return None

    def owner(self, block: int, entry: int, resource: Optional[int], value: int) -> int:
        del block, entry, resource, value
        return -errno.ENOTSUP

    def log(self, line: str) -> None:
        del line

    def raised(self, exc: BaseException) -> None:
        """A callback raised `exc`, which the call keeps and the callback
        answers as a failure. A graph call raises the first again once its
        run returns. An open root's runs return to no caller that raises it,
        so an owner says it here."""
        del exc

    def returned(self) -> None:
        """The run returned, passed or failed, and its steps hold the bus no
        more: the owner's writes that take another lock before the bus."""

    def stop(self) -> None:
        """End the run before its next step: it reports `-ECANCELED`."""
        self._abort.value = 1


class _Call:
    """One call's C side of an env: the callbacks and the buffers the run
    reads, kept alive for the call, and the first exception a callback
    raised, which the call raises again once the run returns. Each
    exception a callback raises is handed to the env (`GraphEnv.raised`).
    An open root holds one for its life and asks for its devices' images
    at each look, so each image has one buffer, however often it is asked."""

    def __init__(self, env: Optional[GraphEnv]):
        self._failure: Optional[BaseException] = None
        self._images: Dict[bytes, ctypes.Array] = {}
        self._c_env = _Env()
        if env is None:
            return

        def guard(fn, fallback):
            def wrapped(*args):
                try:
                    return fn(*args)
                except BaseException as exc:
                    if self._failure is None:
                        self._failure = exc
                    env.raised(exc)
                    return fallback
            return wrapped

        def find(_ctx, name, crc, out):
            image = env.find_image(name.decode(), int(crc))
            if not image:
                return -errno.ENOENT
            data = bytes(image)
            if data not in self._images:
                self._images[data] = ctypes.create_string_buffer(data, len(data))
            out.contents.data = ctypes.cast(self._images[data], ctypes.POINTER(ctypes.c_uint8))
            out.contents.len = len(data)
            return 0

        def owner(_ctx, block, entry, resource, value):
            return int(env.owner(int(block), int(entry), None if resource == NONE else int(resource),
                                 int(value)))

        def log(_ctx, line):
            env.log(line.decode(errors="replace"))
            after_step(env)

        self._callbacks = (_FIND_FN(guard(find, -errno.EIO)), _OWNER_FN(guard(owner, -errno.EIO)),
                           _LOG_FN(guard(log, None)))
        c_env = self._c_env
        c_env.find_image, c_env.owner, c_env.log = self._callbacks
        c_env.abort = ctypes.pointer(env._abort)

    @property
    def failure(self) -> Optional[BaseException]:
        return self._failure

    @property
    def c_env(self) -> _Env:
        return self._c_env


def info(image: bytes) -> GraphSummary:
    """What a graph image states; OSError with the library's errno and why
    for an image it refuses."""
    out = _Summary()
    rc = _lib().nxs_graph_info(bytes(image), len(image), ctypes.byref(out))
    if rc != 0:
        why = _INFO_REFUSALS.get(-rc, os.strerror(-rc))
        raise OSError(-rc, f"graph image: {why}")
    count = int(out.num_schedules)
    return GraphSummary(name=out.name.decode(), digest=bytes(out.digest),
                        blocks=int(out.num_blocks), resources=int(out.num_resources),
                        schedules=count, steps=tuple(int(out.steps[i]) for i in range(count)))


def _graph_report(report: _GraphReport) -> GraphReport:
    return GraphReport(
        rc=int(report.rc), schedule=None if report.schedule == NONE else int(report.schedule),
        step=None if report.step == NONE else int(report.step), block=int(report.block),
        program=int(report.program),
        resource=None if report.resource == NONE else int(report.resource),
        what=report.what.decode(errors="replace"), run=_report(report.run),
        refusal=Refusal(int(report.refusal.device_errno), _refusal_reason(report)))


def _refusal_reason(report: _GraphReport) -> str:
    """The refusal's reason as the library wrote it. A block whose runner
    kind no loaded library serves reads with why the tool's runner library
    is absent and the next step, where it is, then why each library a
    family named did not load (`load`)."""
    reason = report.refusal.reason.decode(errors="replace")
    gap = "; ".join(why for why in (_libnxs_device.load_runners(), *_LOADED.values()) if why)
    if report.rc == -errno.ENOTSUP and _NO_RUNNER in reason and gap:
        return f"{reason} ({gap})"
    return reason


def _call(bus: Bus, image: bytes, env: Optional[GraphEnv], run) -> GraphReport:
    return _call_rc(bus, image, env, run)[1]


def _call_rc(bus: Bus, image: bytes, env: Optional[GraphEnv], run) -> Tuple[int, GraphReport]:
    """One graph call: what it returned, and the report it filled."""
    call = _Call(env)
    report = _GraphReport()
    data = bytes(image)
    bus._failure = None
    try:
        rc = run(bus._live(), data, len(data), ctypes.byref(call.c_env), ctypes.byref(report))
    finally:
        if env is not None:
            env.returned()
    for failure in (call.failure, bus._failure):
        if failure is not None:
            raise failure
    return int(rc), _graph_report(report)


def up(bus: Bus, image: bytes, env: Optional[GraphEnv] = None) -> GraphReport:
    """Bring the port `image` states up (`nxs_graph_up`): the programs its
    GRAPH_PROGRAMS schedules at the bring-up in their order. Any failed
    step refuses the bring-up, a resource left down included, which `up2`
    runs degraded instead. An exception a callback raised ends the call and
    is raised here."""
    return _call(bus, image, env, lambda handle, data, n, c_env, out:
                 _lib().nxs_graph_up(handle, data, n, c_env, out))


def up2(bus: Bus, image: bytes, env: Optional[GraphEnv], ctx) -> GraphReport:
    """Bring the port `image` states up by the per-resource policy and
    write the verdict into its Context `ctx` (`nxs_graph_up2`, a `Context`
    of `nxs._libnxs_context`): a resource whose step fails is taken down,
    which refuses the bring-up when it is required, else the run goes on
    without it and the bring-up ends 0 with the Context degraded."""
    return _call(bus, image, env, lambda handle, data, n, c_env, out:
                 _lib().nxs_graph_up2(handle, data, n, c_env, ctx._live(), out))


def run(bus: Bus, image: bytes, env: Optional[GraphEnv], ctx, schedule: int,
        resource: Optional[int] = None) -> GraphReport:
    """Run schedule `schedule` of `image` by its index (`nxs_graph_run`):
    every step in its order, or with `resource` that resource's steps and
    the steps of no resource, every other resource untouched. `ctx` is the
    port's Context, or None for one in RAM. `-ENOENT` for a schedule or a
    resource the image does not carry, `-ESTALE` for the Context of a port
    that is up on another image."""
    handle_ctx = ctx._live() if ctx is not None else None
    which = NONE if resource is None else int(resource)
    return _call(bus, image, env, lambda handle, data, n, c_env, out:
                 _lib().nxs_graph_run(handle, data, n, c_env, handle_ctx, int(schedule), which, out))


def tick(bus: Bus, image: bytes, env: Optional[GraphEnv], ctx,
         now_us: int) -> Tuple[int, GraphReport]:
    """The executor's tick on an up or degraded port at `now_us`, the
    owner's monotonic clock in microseconds (`nxs_port_tick`): every
    block's status read, then each witness program whose event
    holds run, or left due for the owner. 0, `-ESTALE` for a Context of
    another boot or another image, else the last failed program's errno, with the last
    run's report. The owner reads the Context after each call."""
    return _call_rc(bus, image, env, lambda handle, data, n, c_env, out:
                    _lib().nxs_port_tick(handle, data, n, c_env, ctx._live(), int(now_us), out))


def status(bus: Bus, image: bytes, env: Optional[GraphEnv], ctx) -> GraphReport:
    """Run every block's status program once under one hold of the bus and
    keep what each read in its slice of the Context `ctx`
    (`nxs_port_status`). The report names the first program that failed."""
    return _call(bus, image, env, lambda handle, data, n, c_env, out:
                 _lib().nxs_port_status(handle, data, n, c_env, ctx._live(), out))


def ask(bus: Bus, image: bytes, env: Optional[GraphEnv], ctx, block: str, program: str,
        args: Mapping[int, int]) -> GraphReport:
    """Run the program `program` of the block named `block` outside any
    schedule (`nxs_graph_run_program`), each of `args` a parameter's index
    and the value staged on the block for the run. `ctx` is the Context its
    status reads land in, or None for one in RAM. `-ENOENT` for a block or
    a program the image does not carry. ValueError, before any call, for a
    number an argument cannot carry (`_staged`)."""
    staged = (_Arg * max(1, len(args)))()
    for i, (param, value) in enumerate(args.items()):
        staged[i].param, staged[i].value = _staged(int(param), int(value))
    live = ctx._live() if ctx is not None else None
    return _call(bus, image, env, lambda handle, data, n, c_env, out:
                 _lib().nxs_graph_run_program(handle, data, n, c_env, live, block.encode(), program.encode(),
                                              staged, len(args), out))


def _staged(param: int, value: int) -> Tuple[int, int]:
    """A parameter's index and value as `nxs_graph_arg` carries them: an
    index of 0 to 255 and a value of 32 bits, a negative one as its two's
    complement. ValueError naming the number past either."""
    if not 0 <= param <= 0xFF:
        raise ValueError(f"parameter {param}: an index is 0 to 255")
    if not -(1 << 31) <= value <= 0xFFFFFFFF:
        raise ValueError(f"parameter {param}: a value is {-(1 << 31)} to {0xFFFFFFFF}, got {value}")
    return param, value


def set_param(bus: Bus, image: bytes, block: int, entry: int, param: int, value: int,
              env: Optional[GraphEnv] = None) -> GraphReport:
    """Set parameter `param` of block `block` of `image` outside any
    schedule (`nxs_graph_set`). A camera block commits its row `param` at
    `value` as the row's kind runs; a `vm` and an owner's block take no
    set (`-ENOTSUP`), and `entry` names the step a failure reports. A block
    the image does not carry reports `-ENOENT`."""
    return _call(bus, image, env, lambda handle, data, n, c_env, out:
                 _lib().nxs_graph_set(handle, data, n, c_env, int(block), int(entry), int(param),
                                      int(value), out))


def read_param(bus: Bus, image: bytes, block: str, param: int,
               env: Optional[GraphEnv] = None) -> Tuple[Optional[int], GraphReport]:
    """Parameter `param` of the block named `block` as the block holds it
    now (`nxs_graph_read`): a camera block's row `param` from its `LIVE`
    cell, outside the port Context. The value, None where the read failed,
    and the read's report."""
    value = ctypes.c_uint32(0)
    rc, report = _call_rc(bus, image, env, lambda handle, data, n, c_env, out:
                          _lib().nxs_graph_read(handle, data, n, c_env, block.encode(), int(param),
                                                ctypes.byref(value), out))
    return (int(value.value) if rc == 0 else None), report
