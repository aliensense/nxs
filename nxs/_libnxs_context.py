# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The port Context of libnxs (`nxs.h`, The port Context): the record the
library writes, under the port's bus lock, and the owner keeps, a file in
the state directory. Its head says how the last bring-up ended; one slice
per block of the image, by the block's index, holds the output values
that block's status program read last (`nxs_port_status`), and how many of
them: no reader takes a value past the slice's count. A resource's state is
its readiness value in its block's slice, which the executor writes 0 when
it takes the resource down. The policy entries hold where each program's
event stands and the programs the owner's port look is due to
run (`nxs_port_tick`). The ctypes mirrors pin the layout (the head 64
B, `nxs_context_slice` 32 B, `nxs_context_policy` 16 B, the `ContextField`
offsets). `open` is the library's handle, which a bring-up, a run, the
tick and the status programs take; `read` decodes the file without
the library, for the actions that read a block's value (`value`); `mark` is
the owner's own write of the port's verdict, `park` of the resources it
parks and `unpark` of the park's end, through the library (`nxs_port_mark`,
`nxs_port_park`, `nxs_port_unpark`). A record of
another boot reads as a fresh one, as the library reads it."""

from __future__ import annotations

import ctypes
import os
import time
import uuid
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from nxs import _libnxs as _base
from nxs._generated_constants import NxsMap
from nxs.records.context import CAMERA_STATE_BITS, Block, Value, camera_values

Verdict = NxsMap.ContextVerdict
SliceState = NxsMap.ContextSliceState
Field = NxsMap.ContextField
SliceField = NxsMap.ContextSliceField
PolicyField = NxsMap.ContextPolicyField
_SLICES = NxsMap.CONTEXT_SLICES_MAX
_POLICIES = NxsMap.CONTEXT_POLICIES_MAX
_VALUES = NxsMap.CONTEXT_SLICE_VALUES_SIZE
_PORT_LEN = 16
_BOOT_LEN = 16
#: The directory under the state store that holds one Context file per port.
CONTEXT_DIR = "context"
class _Record(ctypes.Structure):
    _fields_ = [("magic", ctypes.c_uint32), ("parked", ctypes.c_uint8),
                ("count", ctypes.c_uint8), ("verdict", ctypes.c_uint8),
                ("down", ctypes.c_uint8), ("port", ctypes.c_char * _PORT_LEN),
                ("generation", ctypes.c_uint32), ("image_crc", ctypes.c_uint32),
                ("at", ctypes.c_uint64), ("boot_id", ctypes.c_uint8 * _BOOT_LEN),
                ("release", ctypes.c_uint32), ("crc", ctypes.c_uint32)]


class _Slice(ctypes.Structure):
    _fields_ = [("at", ctypes.c_uint32), ("state", ctypes.c_uint8), ("count", ctypes.c_uint8),
                ("reserved", ctypes.c_uint8 * 2), ("values", ctypes.c_uint8 * _VALUES)]


class _Policy(ctypes.Structure):
    _fields_ = [("program", ctypes.c_uint8), ("flags", ctypes.c_uint8), ("runs", ctypes.c_uint8),
                ("fails", ctypes.c_uint8), ("value", ctypes.c_uint32), ("edge_at", ctypes.c_uint64)]


#: Bytes of the record past its policy entries, written 0.
_TAIL = (NxsMap.CONTEXT_SIZE - NxsMap.CONTEXT_HEAD_SIZE - _SLICES * NxsMap.CONTEXT_SLICE_SIZE
         - _POLICIES * NxsMap.CONTEXT_POLICY_SIZE)


assert _TAIL >= 0, "the head, the slices and the policy entries fit CONTEXT_SIZE"


class _File(ctypes.Structure):
    _fields_ = [("record", _Record), ("slices", _Slice * _SLICES), ("policies", _Policy * _POLICIES),
                ("tail", ctypes.c_uint8 * _TAIL)]


assert ctypes.sizeof(_Record) == NxsMap.CONTEXT_HEAD_SIZE == 64
assert ctypes.sizeof(_Slice) == NxsMap.CONTEXT_SLICE_SIZE == 32
assert ctypes.sizeof(_Policy) == NxsMap.CONTEXT_POLICY_SIZE == 16
assert ctypes.sizeof(_File) == NxsMap.CONTEXT_SIZE == 2048
assert (_Policy.program.offset, _Policy.flags.offset, _Policy.runs.offset, _Policy.fails.offset,
        _Policy.value.offset, _Policy.edge_at.offset) == (PolicyField.PROGRAM, PolicyField.FLAGS, PolicyField.RUNS,
                                                          PolicyField.FAILS, PolicyField.VALUE, PolicyField.EDGE_AT)
assert (_Record.magic.offset, _Record.count.offset,
        _Record.verdict.offset, _Record.down.offset, _Record.port.offset, _Record.generation.offset,
        _Record.image_crc.offset, _Record.at.offset, _Record.boot_id.offset, _Record.crc.offset) == (
    Field.MAGIC, Field.COUNT, Field.VERDICT, Field.DOWN, Field.PORT, Field.GENERATION,
    Field.IMAGE_CRC, Field.AT, Field.BOOT_ID, Field.CRC32)
assert (_Slice.at.offset, _Slice.state.offset, _Slice.count.offset, _Slice.values.offset) == (
    SliceField.AT, SliceField.STATE, SliceField.COUNT, SliceField.VALUES)


@dataclass(frozen=True)
class ContextSlice:
    """One block's slice: whether its status program read it
    (`ContextSliceState`), the owner's monotonic clock in microseconds at
    the read, its values packed in its `VALUES` order, and how many of
    them it holds from the first (`count`)."""

    state: int = SliceState.NONE
    at: int = 0
    values: bytes = bytes(_VALUES)
    count: int = 0

    @property
    def read(self) -> bool:
        return self.state == SliceState.READ


@dataclass(frozen=True)
class ContextPolicy:
    """One policy entry: the program's row in the image's GRAPH_PROGRAMS
    (None for a free entry), its `CONTEXT_POLICY_*` flags, the runs since
    the watched value's last edge, the value at the last sample, and the
    owner's monotonic clock in microseconds at the last edge (0 before
    one)."""

    program: Optional[int] = None
    flags: int = 0
    runs: int = 0
    value: int = 0
    edge_at: int = 0

    @property
    def due(self) -> bool:
        """Whether the program is due for the owner's port look: it holds the port or the bus."""
        return self.program is not None and bool(self.flags & NxsMap.CONTEXT_POLICY_DUE)

    @property
    def held(self) -> bool:
        """Whether the watched value holds past its last edge."""
        return bool(self.flags & NxsMap.CONTEXT_POLICY_HELD)


@dataclass(frozen=True)
class ContextRecord:
    """The port Context as the library last left it: the port's verdict
    (`ContextVerdict`), the port, the writes counted, the owner's clock at
    the last verdict, the boot it was written in, the slices in use, the
    resources the executor took down and the ones the owner parked (a bit
    per resource row each), each block's slice and each policy entry; and
    the CRC-32 of the graph image the last bring-up ran, 0 before one this
    boot."""

    verdict: int = Verdict.NONE
    port: str = ""
    generation: int = 0
    at: int = 0
    image_crc: int = 0
    boot_id: bytes = bytes(_BOOT_LEN)
    count: int = 0
    down: int = 0
    parked: int = 0
    slices: Tuple[ContextSlice, ...] = tuple(ContextSlice() for _ in range(_SLICES))
    policies: Tuple[ContextPolicy, ...] = tuple(ContextPolicy() for _ in range(_POLICIES))

    def policy(self, program: int) -> Optional[ContextPolicy]:
        """The policy entry of program row `program`, None for a row no entry follows."""
        return next((p for p in self.policies if p.program == program), None)

    @property
    def due(self) -> Tuple[int, ...]:
        """The program rows the owner's port look is due to run, in entry order."""
        return tuple(p.program for p in self.policies if p.due)

    def slice(self, block: Block) -> ContextSlice:
        """Block `block`'s slice."""
        return self.slices[block.index] if 0 <= block.index < len(self.slices) else ContextSlice()

    def value(self, block: Block, name: str) -> Optional[int]:
        """Block `block`'s value `name` as its last status program read it;
        None for a slice no role read, a role that failed, a value the
        block does not name, or one the slice does not hold."""
        found = self.slice(block)
        return block.value(found.values, name, found.count) if found.read else None

    @property
    def degraded(self) -> bool:
        return self.verdict == Verdict.DEGRADED


# ── the blocks ──────────────────────────────────────────────────────

def value(block: Block, name: str) -> Optional[int]:
    """Block `block`'s value `name` in its port's Context as the last
    status program left it (`ContextRecord.value`)."""
    return read(block.port).value(block, name)


# ── the record's codec ──────────────────────────────────────────────

def boot_id_bytes() -> bytes:
    """The host's boot id as the record carries it: the kernel's UUID as 16
    raw bytes, zeros where the kernel publishes none; a boot id that is no
    UUID (a test's) as a 16-byte digest of its text."""
    import hashlib

    from nxs import store

    text = store.boot_id()
    if not text:
        return bytes(_BOOT_LEN)
    try:
        return uuid.UUID(text).bytes
    except ValueError:
        return hashlib.blake2b(text.encode(), digest_size=_BOOT_LEN).digest()


def now_us() -> int:
    """The owner's monotonic clock in microseconds, the clock `at` is on."""
    return time.monotonic_ns() // 1000


def _crc(raw: bytes) -> int:
    """The record's CRC-32 over its bytes with the CRC field zero."""
    zeroed = bytearray(raw)
    zeroed[Field.CRC32:Field.CRC32 + 4] = bytes(4)
    return zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF


def decode(raw: bytes) -> ContextRecord:
    """The record `raw` holds; a fresh one for bytes that do not decode (a
    file of another length, another magic or version, a CRC that does not hold) or a
    record of another boot."""
    if len(raw) != ctypes.sizeof(_File):
        return ContextRecord()
    whole = _File.from_buffer_copy(raw)
    rec = whole.record
    if (rec.magic != NxsMap.CONTEXT_MAGIC
            or (rec.release & 0xFFFF) != (NxsMap.RELEASE_VALUE & 0xFFFF) or rec.crc != _crc(raw)):
        return ContextRecord()
    if bytes(rec.boot_id) != boot_id_bytes():
        return ContextRecord()
    return _record_of(rec, list(whole.slices), list(whole.policies))


def _policy_of(entry: _Policy) -> ContextPolicy:
    if entry.program == NxsMap.GRAPH_NONE:
        return ContextPolicy()
    return ContextPolicy(program=int(entry.program), flags=int(entry.flags), runs=int(entry.runs),
                         value=int(entry.value), edge_at=int(entry.edge_at))


def _record_of(rec: _Record, slices: Sequence[_Slice], policies: Sequence[_Policy]) -> ContextRecord:
    kept = tuple(ContextSlice(state=int(s.state), at=int(rec.at) + 1000 * int(s.at),
                              values=bytes(s.values), count=int(s.count))
                 if s.state != SliceState.NONE else ContextSlice() for s in slices)
    return ContextRecord(verdict=int(rec.verdict), port=rec.port.decode(errors="replace"),
                         generation=int(rec.generation), at=int(rec.at), image_crc=int(rec.image_crc),
                         boot_id=bytes(rec.boot_id), count=int(rec.count), down=int(rec.down),
                         parked=int(rec.parked), slices=kept,
                         policies=tuple(_policy_of(p) for p in policies))


def encode(record: ContextRecord) -> bytes:
    """The record as the library writes its file, its CRC computed."""
    whole = _File()
    rec = whole.record
    rec.magic = NxsMap.CONTEXT_MAGIC
    rec.release = NxsMap.RELEASE_VALUE
    rec.count = min(int(record.count), _SLICES)
    rec.down = int(record.down) & 0xFF
    rec.parked = int(record.parked) & 0xFF
    rec.verdict = int(record.verdict)
    rec.port = record.port.encode()[:_PORT_LEN - 1]
    rec.generation = int(record.generation) & 0xFFFFFFFF
    rec.image_crc = int(record.image_crc) & 0xFFFFFFFF
    rec.at = int(record.at)
    rec.boot_id = (ctypes.c_uint8 * _BOOT_LEN)(*record.boot_id[:_BOOT_LEN].ljust(_BOOT_LEN, b"\0"))
    for i, kept in enumerate(record.slices[:_SLICES]):
        if kept.state == SliceState.NONE:
            continue
        out = whole.slices[i]
        out.state = int(kept.state)
        out.count = int(kept.count) & 0xFF
        out.at = min(max(0, (int(kept.at) - int(record.at)) // 1000), 0xFFFFFFFF)
        out.values = (ctypes.c_uint8 * _VALUES)(*bytes(kept.values)[:_VALUES].ljust(_VALUES, b"\0"))
    for i in range(_POLICIES):
        entry = record.policies[i] if i < len(record.policies) else ContextPolicy()
        out_policy = whole.policies[i]
        out_policy.program = NxsMap.GRAPH_NONE if entry.program is None else int(entry.program)
        out_policy.flags = int(entry.flags) & 0xFF
        out_policy.runs = min(int(entry.runs), 0xFF)
        out_policy.value = int(entry.value) & 0xFFFFFFFF
        out_policy.edge_at = int(entry.edge_at)
    raw = bytes(whole)
    whole.record.crc = _crc(raw)
    return bytes(whole)


# ── the file ────────────────────────────────────────────────────────

def path(port: str) -> Path:
    """The port's Context file: `context/<port>` in the state store, where
    the library keeps it."""
    from nxs import store

    return store.state_dir() / CONTEXT_DIR / port


def read(port: str) -> ContextRecord:
    """The port's Context as its file holds it; a fresh record where the
    file is absent, does not decode, or is another boot's."""
    try:
        raw = path(port).read_bytes()
    except OSError:
        return ContextRecord()
    return decode(raw)


# ── the library's handle ────────────────────────────────────────────

def _declare(lib: ctypes.CDLL) -> None:
    lib.nxs_context_open.restype = ctypes.c_void_p
    lib.nxs_context_open.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_context_read.restype = ctypes.c_int
    lib.nxs_context_read.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Record)]
    lib.nxs_context_read_slice.restype = ctypes.c_int
    lib.nxs_context_read_slice.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(_Slice)]
    lib.nxs_context_read_policy.restype = ctypes.c_int
    lib.nxs_context_read_policy.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(_Policy)]
    lib.nxs_context_close.restype = None
    lib.nxs_context_close.argtypes = [ctypes.c_void_p]
    lib.nxs_port_mark.restype = ctypes.c_int
    lib.nxs_port_mark.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint8]
    lib.nxs_port_park.restype = ctypes.c_int
    lib.nxs_port_park.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint8]
    lib.nxs_port_unpark.restype = ctypes.c_int
    lib.nxs_port_unpark.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint8]


_base._DECLARERS.append(_declare)
_declared: List[ctypes.CDLL] = []


def _lib() -> ctypes.CDLL:
    """The library with the Context calls declared, whenever it was loaded."""
    lib = _base._load()
    if lib not in _declared:
        _declare(lib)
        _declared.append(lib)
    return lib


class Context:
    """One libnxs Context handle: the port's record the store keeps, which
    a bring-up, a run, the executor's tick and the status programs read and write
    through the handle. `read` is the record as the last call left it;
    `close` releases the handle and the store keeps the record."""

    def __init__(self, handle: int, port: Optional[str]):
        self._handle = handle
        self._port = port
        self._closed = False

    @classmethod
    def open(cls, port: Optional[str]) -> "Context":
        """The port's Context (`nxs_context_open`); None opens one in RAM
        that no store keeps. OSError with the library's errno."""
        err = ctypes.c_int(0)
        handle = _lib().nxs_context_open(port.encode() if port is not None else None,
                                         ctypes.byref(err))
        if not handle:
            raise OSError(err.value, os.strerror(err.value), port)
        return cls(handle, port)

    def read(self) -> ContextRecord:
        """The record as the last call left it (`nxs_context_read`,
        `nxs_context_read_slice`, `nxs_context_read_policy`)."""
        lib = _lib()
        out = _Record()
        rc = lib.nxs_context_read(self._live(), ctypes.byref(out))
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc), self._port)
        slices = []
        for block in range(_SLICES):
            kept = _Slice()
            rc = lib.nxs_context_read_slice(self._handle, block, ctypes.byref(kept))
            if rc != 0:
                raise OSError(-rc, os.strerror(-rc), self._port)
            slices.append(kept)
        policies = []
        for index in range(_POLICIES):
            entry = _Policy()
            rc = lib.nxs_context_read_policy(self._handle, index, ctypes.byref(entry))
            if rc != 0:
                raise OSError(-rc, os.strerror(-rc), self._port)
            policies.append(entry)
        return _record_of(out, slices, policies)

    def mark(self, bus: str, verdict: int) -> None:
        """The owner's write of the port's verdict (`nxs_port_mark`), under
        the lock of the bus at `bus`: any verdict starts every slice read
        before it over. OSError with the library's errno."""
        rc = _lib().nxs_port_mark(self._live(), bus.encode(), int(verdict))
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc), self._port)

    def park(self, bus: str, resources: int) -> None:
        """The owner's park of `resources`, a bit per resource row
        (`nxs_port_park`), under the lock of the bus at `bus`: each reads
        down, the executor's tick leaves it alone, and a bring-up skips its
        steps, until `unpark`. OSError with the library's errno."""
        rc = _lib().nxs_port_park(self._live(), bus.encode(), int(resources) & 0xFF)
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc), self._port)

    def unpark(self, bus: str, resources: int) -> None:
        """The end of the owner's park of `resources` (`nxs_port_unpark`),
        under the lock of the bus at `bus`: each stays down until a bring-up
        or its join. OSError with the library's errno."""
        rc = _lib().nxs_port_unpark(self._live(), bus.encode(), int(resources) & 0xFF)
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc), self._port)

    def close(self) -> None:
        if self._handle:
            _lib().nxs_context_close(self._handle)
            self._handle = 0
        self._closed = True

    def _live(self) -> int:
        """The native handle; RuntimeError once closed, since the library
        dereferences the handle it is given."""
        if self._closed or not self._handle:
            raise RuntimeError("libnxs: the Context is closed")
        return self._handle

    @property
    def port(self) -> Optional[str]:
        return self._port

    def __enter__(self) -> "Context":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def open(port: Optional[str]) -> Context:  # noqa: A001 (the library's name for it)
    """The port's Context handle (`Context.open`)."""
    return Context.open(port)


def mark(port: str, bus: str, verdict: int) -> None:
    """The owner's write of the port's verdict into its Context
    (`Context.mark`) under the bus's lock."""
    with open(port) as ctx:
        ctx.mark(bus, verdict)


def park(port: str, bus: str, resources: int) -> None:
    """The owner's park of resources of the port (`Context.park`) under the bus's lock."""
    with open(port) as ctx:
        ctx.park(bus, resources)


def unpark(port: str, bus: str, resources: int) -> None:
    """The end of the owner's park of resources of the port (`Context.unpark`) under the bus's lock."""
    with open(port) as ctx:
        ctx.unpark(bus, resources)


__all__ = ["CAMERA_STATE_BITS", "CONTEXT_DIR", "Block", "Context", "ContextPolicy", "ContextRecord",
           "ContextSlice", "Value", "SliceState", "Verdict", "boot_id_bytes", "camera_values", "decode",
           "encode", "mark", "now_us", "open", "park", "path", "read", "unpark", "value"]
