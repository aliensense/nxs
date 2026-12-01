# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The root calls of libnxs (`nxs_root.h`): a root opened on a port's bus
with its owner's callbacks, the image it wants, a step at the owner's
clock, a request run in its turn, a resource reported silent, its snapshot
read, and its close. The structs are the header's, byte for byte, and
`nxs/tests/test_libnxs_root.py` holds them to `tests/posix/test_root_abi.cpp`."""

from __future__ import annotations

import ctypes
import enum
import functools
import os
import threading
import zlib
from typing import Callable, Dict, List, Optional, Tuple

from nxs import _libnxs_context as context
from nxs import _libnxs_graph as graph

#: The tick's period in microseconds, the one period a root keeps (`NXS_ROOT_TICK_US`).
TICK_US = 500000
#: Rows one CELLS request reads at most (`NXS_ROOT_MAX_CELLS`).
MAX_CELLS = 16
#: The Context's slices a snapshot carries (`NXS_ROOT_SERVED_SLICES`).
SERVED_SLICES = 2


class Work(enum.IntEnum):
    """A root's works (`nxs_root_work`): the requests, the due works and the step works."""

    NONE = 0
    UP = 1
    PARK = 2
    RUN = 3
    SET = 4
    CELLS = 5
    BRING = 6
    REJOIN = 7
    DUE = 8
    STATUS = 9
    TICK = 10
    LOOK = 11
    READY = 12


_U8, _U32, _U64 = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint64


class Asked(ctypes.Structure):
    """`nxs_root_asked`: a work the owner asks of a root, 16 bytes."""
    _fields_ = [("work", _U8), ("schedule", _U8), ("resource", _U8), ("block", _U8), ("entry", _U8),
                ("param", _U8), ("array", _U8), ("count", _U8), ("value", _U32), ("resources", _U8),
                ("tail", _U8 * 3)]


class Ended(ctypes.Structure):
    """`nxs_root_ended`: how a request ended, 1024 bytes."""
    _fields_ = [("rc", ctypes.c_int32), ("count", _U32), ("values", _U32 * MAX_CELLS),
                ("report", graph._GraphReport), ("record", context._Record), ("tail", _U8 * 488)]


class Snapshot(ctypes.Structure):
    """`nxs_root_snapshot`: what a root holds, as `nxs_root_read` copies it, 2048 bytes."""
    _fields_ = [("work", _U8), ("due", _U8), ("due_resource", _U8), ("waiting", _U8), ("silent", _U8),
                ("slices", _U8), ("reserved", _U8 * 6), ("wanted_crc", _U32), ("parsed_crc", _U32),
                ("refused_rc", ctypes.c_int32), ("since_us", _U64), ("ended_us", _U64),
                ("step", ctypes.c_char * graph._STEP_LEN), ("last", graph._GraphReport),
                ("record", context._Record), ("served", context._Slice * SERVED_SLICES),
                ("policies", context._Policy * context._POLICIES), ("tail", _U8 * 840)]


def _declare(lib) -> None:
    """The seven calls of `nxs_root.h` declared on `lib`."""
    handle = ctypes.c_void_p
    for name, restype, args in (
            ("nxs_root_open", handle, [ctypes.c_char_p, handle, ctypes.POINTER(graph._Env),
                                       ctypes.POINTER(ctypes.c_int)]),
            ("nxs_root_image", ctypes.c_int, [handle, ctypes.c_char_p, ctypes.c_size_t]),
            ("nxs_root_step", ctypes.c_int, [handle, _U64, ctypes.POINTER(_U64)]),
            ("nxs_root_request", ctypes.c_int, [handle, ctypes.POINTER(Asked), ctypes.POINTER(Ended)]),
            ("nxs_root_report", ctypes.c_int, [handle, _U8, _U8]),
            ("nxs_root_read", ctypes.c_int, [handle, ctypes.POINTER(Snapshot)]),
            ("nxs_root_close", None, [handle])):
        getattr(lib, name).restype = restype
        getattr(lib, name).argtypes = args


_declared: List[ctypes.CDLL] = []
_declaring = threading.Lock()


def declared(load: Callable[[], ctypes.CDLL], declare: Callable[[ctypes.CDLL], None],
             held: List[ctypes.CDLL], lock: threading.Lock) -> ctypes.CDLL:
    """The library `load` gives with `declare` run on it once: `held` lists each library it ran on, under
    `lock`."""
    lib = load()
    with lock:
        if lib not in held:
            declare(lib)
            held.append(lib)
    return lib


#: libnxs with its runner libraries loaded and the root calls declared.
_lib = functools.partial(declared, graph._lib, _declare, _declared, _declaring)


class Root:
    """One root of libnxs on `bus`, with the owner `env` (a
    `nxs._libnxs_graph.GraphEnv`) answering its callbacks for the root's
    life. The root reads an image's bytes in place, so the root keeps the
    buffer of each image it wants or parsed, and of the one it wanted
    before the last image, which a step may be parsing as it is replaced:
    three at most, by CRC-32 (`image`). OSError with the open's errno where
    the library refuses the root."""

    def __init__(self, name: str, bus, env: graph.GraphEnv) -> None:
        self._call = graph._Call(env)
        self._images: Dict[int, ctypes.Array] = {}
        self._handed = 0
        err = ctypes.c_int(0)
        self._handle = _lib().nxs_root_open(name.encode(), bus._live(), ctypes.byref(self._call.c_env),
                                            ctypes.byref(err))
        if not self._handle:
            raise OSError(err.value, os.strerror(err.value), name)

    @property
    def handle(self) -> Optional[int]:
        """The root's `nxs_root *`, which a resident steps (`nxs_resident_add`); None once closed."""
        return self._handle

    def image(self, image: Optional[bytes]) -> int:
        """Hand the root the image it wants, None to clear it: 0 or a negative errno. An image of a CRC-32 it
        holds a buffer of with the same bytes takes that buffer, and each buffer of an image the root no longer
        wants, parses or wanted last is freed."""
        if image is None:
            return _lib().nxs_root_image(self._handle, None, 0)
        crc = zlib.crc32(image) & 0xFFFFFFFF
        held = self._images.get(crc)
        if held is None or held.raw != bytes(image):
            held = self._images[crc] = ctypes.create_string_buffer(bytes(image), len(image))
        rc = _lib().nxs_root_image(self._handle, held, len(image))
        if rc == 0:
            snapshot = self.read()
            kept = (snapshot.wanted_crc, snapshot.parsed_crc, self._handed)
            self._images = {at: buffer for at, buffer in self._images.items() if at in kept}
            self._handed = crc

        return rc

    def step(self, now_us: int) -> Tuple[int, int]:
        """The step at `now_us`: its return, a due work as a positive `Work`, and when to step again."""
        next_us = _U64(0)
        rc = _lib().nxs_root_step(self._handle, now_us, ctypes.byref(next_us))

        return rc, next_us.value

    def request(self, asked: Asked) -> Ended:
        """Run `asked` in its turn on this thread. The call's return is the ended's `rc`."""
        out = Ended()
        out.rc = _lib().nxs_root_request(self._handle, ctypes.byref(asked), ctypes.byref(out))

        return out

    def report(self, resource: int, silent: bool) -> int:
        """Set or clear the silent bit of the resource row `resource`: 0 or a negative errno."""
        return _lib().nxs_root_report(self._handle, resource, 1 if silent else 0)

    def read(self) -> Snapshot:
        """The root's snapshot."""
        out = Snapshot()
        rc = _lib().nxs_root_read(self._handle, ctypes.byref(out))
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc), "nxs_root_read")

        return out

    def close(self) -> None:
        """Close the root once: the store keeps its Context and its report."""
        if self._handle:
            _lib().nxs_root_close(self._handle)
            self._handle = None


__all__ = ["Asked", "Ended", "MAX_CELLS", "Root", "SERVED_SLICES", "Snapshot", "TICK_US", "Work"]
