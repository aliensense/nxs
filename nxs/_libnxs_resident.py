# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The resident calls of libnxs (`nxs_resident.h`): one resident a process
opens, the roots it steps each on a thread of its own, each root's consumer
rows and followed values, the socket it serves, its run until a stop, and
the rows' states. The structs are the header's, byte for byte, and
`nxs/tests/test_libnxs_resident.py` holds them to the sizes and offsets
`tests/posix/test_resident_abi.cpp` pins."""

from __future__ import annotations

import ctypes
import enum
import errno
import functools
import os
import threading
from typing import Callable, List, Optional, Sequence, Tuple

from nxs import _libnxs_root as libroot
from nxs.row_bounds import ARGS, GRACE_MS, OPEN_MS, TEXT, room

#: Bounds of the header: roots, rows per root, followed values per root, needs and inputs per row.
ROOTS, ROWS, FOLLOWED, NEEDS, INPUTS = 16, 8, 8, 4, 8
#: Bytes of a root's name and of a claim holder's line, their NULs included.
ROOT_NAME, LINE = 16, 64
#: The row value that names no resource and no schedule (`NXS_GRAPH_NONE`).
NONE = 0xFF

_U8, _U16, _U32, _U64 = ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint64
_NAME = ctypes.c_char * 32


class Phase(enum.IntEnum):
    """Where a consumer row stands (`nxs_consumer_phase`)."""

    WAITS = 0
    DEFERRED = 1
    STARTING = 2
    OPEN = 3
    ENDING = 4
    SPENT = 5


class Value(ctypes.Structure):
    """`nxs_consumer_value`: a field of a block's slice, 32 bytes."""
    _fields_ = [("root", ctypes.c_char * ROOT_NAME), ("block", _U8), ("offset", _U8), ("width", _U8),
                ("reserved", _U8 * 13)]


class Row(ctypes.Structure):
    """`nxs_consumer_row`: one consumer row of a root, 512 bytes."""
    _fields_ = [("name", _NAME), ("argv", ctypes.POINTER(ctypes.c_char_p)),
                ("env", ctypes.POINTER(ctypes.c_char_p)), ("claim", ctypes.c_char_p), ("needs", Value * NEEDS), ("inputs", Value * INPUTS),
                ("num_needs", _U8), ("num_inputs", _U8), ("resource", _U8), ("restarts", _U8), ("on_error", _U8),
                ("starts_together", _U8), ("reserved", _U8 * 2), ("open_ms", _U16), ("grace_ms", _U16), ("tail", _U8 * 60)]


class State(ctypes.Structure):
    """`nxs_consumer_state`: a consumer row's state, 128 bytes."""
    _fields_ = [("name", _NAME), ("phase", _U8), ("open", _U8), ("error", ctypes.c_int16), ("pid", ctypes.c_int32),
                ("count", _U32), ("starts", _U32), ("exit", ctypes.c_int32), ("reserved", _U8 * 4),
                ("since_us", _U64), ("holder", ctypes.c_char * LINE)]


_CONNECTION = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int)
_MOVED = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_char_p)
_NOW = ctypes.CFUNCTYPE(_U64, ctypes.c_void_p)
_WAKE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, _U64)
_LOG = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_char_p)


class _Env(ctypes.Structure):
    """`nxs_resident_env`: the caller's callbacks."""
    _fields_ = [("connection", _CONNECTION), ("moved", _MOVED), ("now", _NOW), ("wake", _WAKE), ("log", _LOG),
                ("ctx", ctypes.c_void_p)]


def _declare(lib) -> None:
    """The thirteen calls of `nxs_resident.h` declared on `lib`."""
    handle, name = ctypes.c_void_p, ctypes.c_char_p
    for call, restype, args in (
            ("nxs_resident_open", handle, [ctypes.POINTER(_Env), ctypes.POINTER(ctypes.c_int)]),
            ("nxs_resident_add", ctypes.c_int, [handle, handle]),
            ("nxs_resident_drop", ctypes.c_int, [handle, name]),
            ("nxs_resident_rows", ctypes.c_int, [handle, name, ctypes.POINTER(Row), ctypes.c_size_t]),
            ("nxs_resident_follow", ctypes.c_int, [handle, name, ctypes.POINTER(Value), ctypes.c_size_t]),
            ("nxs_resident_ended", ctypes.c_int, [handle, name, ctypes.POINTER(State), ctypes.c_size_t]),
            ("nxs_resident_hold", ctypes.c_int, [handle, name]),
            ("nxs_resident_release", ctypes.c_int, [handle, name]),
            ("nxs_resident_listen", ctypes.c_int, [handle, ctypes.c_int]),
            ("nxs_resident_run", ctypes.c_int, [handle]),
            ("nxs_resident_stop", ctypes.c_int, [handle, ctypes.c_int]),
            ("nxs_resident_states", ctypes.c_int, [handle, name, ctypes.POINTER(State), ctypes.c_size_t]),
            ("nxs_resident_close", None, [handle])):
        getattr(lib, call).restype = restype
        getattr(lib, call).argtypes = args


_declared: List[ctypes.CDLL] = []
_declaring = threading.Lock()


#: libnxs with the root calls and the resident calls declared.
_lib = functools.partial(libroot.declared, libroot._lib, _declare, _declared, _declaring)


def _strings(items: Sequence[str]) -> ctypes.Array:
    """`items` as a NULL-terminated array of C strings."""
    return (ctypes.c_char_p * (len(items) + 1))(*[item.encode() for item in items], None)


def row(name: str, argv: Sequence[str], env: Sequence[str] = (), claim: Optional[str] = None,
        needs: Sequence[Value] = (), inputs: Sequence[Value] = (), resource: int = NONE, restarts: int = 2,
        on_error: int = NONE, open_ms: int = OPEN_MS, grace_ms: int = GRACE_MS,
        starts_together: bool = False) -> Tuple[Row, Tuple[ctypes.Array, ...]]:
    """One row and the arrays its pointers name, which must live until `Resident.rows` returns. `starts_together`
    states that the root's receiver starts its resources' channels together.
    ValueError past the header's bounds (`room`)."""
    if len(needs) > NEEDS or len(inputs) > INPUTS:
        raise ValueError(f"{name}: a row holds {NEEDS} needs and {INPUTS} inputs at most")
    if (past := room(name, argv, env, open_ms)) is not None:
        raise ValueError(past)
    kept = (_strings(argv), _strings(env))
    out = Row(name=name.encode(), argv=ctypes.cast(kept[0], ctypes.POINTER(ctypes.c_char_p)),
              env=ctypes.cast(kept[1], ctypes.POINTER(ctypes.c_char_p)),
              claim=claim.encode() if claim is not None else None, num_needs=len(needs), num_inputs=len(inputs),
              resource=resource, restarts=restarts, on_error=on_error, starts_together=int(starts_together),
              open_ms=open_ms, grace_ms=grace_ms)
    for i, value in enumerate(needs):
        out.needs[i] = value
    for i, value in enumerate(inputs):
        out.inputs[i] = value

    return out, kept


def value(block: int, offset: int, width: int, root: str = "") -> Value:
    """The field of `width` bits from bit `offset` of block `block`'s slice of the root `root`, the row's own for ''."""
    return Value(root=root.encode(), block=block, offset=offset, width=width)


class Resident:
    """The one resident of this process. `connection` takes each client's
    descriptor, `moved` a root whose followed value moved, `log` each line
    of a root or a consumer; `now` and `wake` are a test's clock, None for
    the machine's. OSError with the open's errno, `EBUSY` while another
    resident of this process is open."""

    def __init__(self, connection: Optional[Callable[[int], None]] = None,
                 moved: Optional[Callable[[str], None]] = None, log: Optional[Callable[[str], None]] = None,
                 now: Optional[Callable[[], int]] = None, wake: Optional[Callable[[int], int]] = None) -> None:
        given = {"connection": connection and _CONNECTION(lambda ctx, fd: connection(fd)),
                 "moved": moved and _MOVED(lambda ctx, root: moved(root.decode())),
                 "now": now and _NOW(lambda ctx: now()),
                 "wake": wake and _WAKE(lambda ctx, until: wake(until)),
                 "log": log and _LOG(lambda ctx, line: log(line.decode(errors="replace")))}
        self._env = _Env(**{field: call for field, call in given.items() if call is not None})
        err = ctypes.c_int(0)
        self._handle = _lib().nxs_resident_open(ctypes.byref(self._env), ctypes.byref(err))
        if not self._handle:
            raise OSError(err.value, os.strerror(err.value), "nxs_resident_open")

    def add(self, root: libroot.Root) -> int:
        """Step `root` on a thread of its own: 0 or a negative errno."""
        return _lib().nxs_resident_add(self._handle, root.handle)

    def drop(self, root: str) -> int:
        """End the root's consumers and its thread: 0 or a negative errno."""
        return _lib().nxs_resident_drop(self._handle, root.encode())

    def rows(self, root: str, rows: Sequence[Row]) -> int:
        """Replace the root's consumer rows: 0 or a negative errno."""
        array = (Row * max(len(rows), 1))(*rows)
        return _lib().nxs_resident_rows(self._handle, root.encode(), array, len(rows))

    def follow(self, root: str, values: Sequence[Value]) -> int:
        """Name the root's values whose move calls `moved`: 0 or a negative errno."""
        array = (Value * max(len(values), 1))(*values)
        return _lib().nxs_resident_follow(self._handle, root.encode(), array, len(values))

    def ended(self, root: str) -> Tuple[str, ...]:
        """Wait until each consumer of the root its snapshot no longer wants has ended, as after a park: the
        names of the rows that outlived their grace and took their SIGKILL, () once each ended and for a root
        the resident does not step, which runs no consumer of it. OSError for any other refusal."""
        out = (State * ROWS)()
        n = _lib().nxs_resident_ended(self._handle, root.encode(), out, ROWS)
        if n == -errno.ENOENT:
            return ()
        if n < 0:
            raise OSError(-n, os.strerror(-n), root)
        return tuple(state.name.decode(errors="replace") for state in out[:min(n, ROWS)])

    def hold(self, root: str) -> int:
        """End the root's consumers and keep them ended until `release`, as around a bring-up: 0 once each
        exited, or a negative errno, -ENOENT for a root the resident does not step."""
        return _lib().nxs_resident_hold(self._handle, root.encode())

    def release(self, root: str) -> int:
        """Give back one `hold` of the root, whose consumers start again once none stands: 0 or a negative
        errno."""
        return _lib().nxs_resident_release(self._handle, root.encode())

    def listen(self, fd: int) -> int:
        """Serve the listening socket `fd`: 0 or a negative errno."""
        return _lib().nxs_resident_listen(self._handle, fd)

    def run(self) -> int:
        """Run until a stop: the stop's status, 0 for SIGTERM or SIGINT."""
        return _lib().nxs_resident_run(self._handle)

    def stop(self, status: int) -> int:
        """Ask the run to end with `status`, from any thread."""
        return _lib().nxs_resident_stop(self._handle, status)

    def states(self, root: str) -> Tuple[State, ...]:
        """The states of the root's consumer rows, in their order. OSError for a root the resident does not step."""
        out = (State * ROWS)()
        n = _lib().nxs_resident_states(self._handle, root.encode(), out, ROWS)
        if n < 0:
            raise OSError(-n, os.strerror(-n), root)
        return tuple(out[:min(n, ROWS)])

    def close(self) -> None:
        """Stop a run, end every consumer and release the resident, once."""
        if self._handle:
            _lib().nxs_resident_close(self._handle)
            self._handle = None


__all__ = ["ARGS", "FOLLOWED", "INPUTS", "LINE", "NEEDS", "NONE", "Phase", "ROOTS", "ROOT_NAME", "ROWS", "Resident",
           "Row", "State", "TEXT", "Value", "room", "row", "value"]
