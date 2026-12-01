# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A Cyphal link of the host through libnxs-pod (`nxs_cyphal_*`, `nxs_device.h`): the
heartbeats on it name the nodes, and the stock services reach any node by
its node-ID, an ESC or a pod alike: `GetInfo`, the register list and its
access, and `ExecuteCommand`. A pod's own protocol is `nxs.personality._libnxs_pod`."""

from __future__ import annotations

import ctypes
import errno
import os
import struct
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple, Union

from nxs.personality import _libnxs_device as _device
from nxs._generated_constants import CyphalDefaults
from nxs._libnxs import live

#: The serial baud a Cyphal link opens at (the pod's lpuart1), and the CAN
#: frame MTU (CAN FD) where the command names none.
DEFAULT_BAUD = 460800
DEFAULT_CAN_MTU = 64
HOST_NODE_ID = CyphalDefaults.HOST_NODE_ID

_REGISTER_NAME_LEN = 256
_REGISTER_DATA_MAX = 256
_NODE_NAME_LEN = 51
_NODE_UID_LEN = 16
_FRAME_MAX = 64
#: The nodes a link names at most, one per node-ID.
_NODES_MAX = 128
#: The command that commits a node's registers to its persistent store.
COMMAND_STORE_PERSISTENT_STATES = 65530
#: The status a node answers a command it ran with.
STATUS_SUCCESS = 0

#: A register value's variants, numbered as `uavcan.register.Value` tags them.
TYPES = ("empty", "string", "unstructured", "bit", "integer64", "integer32", "integer16", "integer8",
         "natural64", "natural32", "natural16", "natural8", "real64", "real32", "real16")
#: The struct format of one element of each numeric variant.
_FORMATS = {"integer64": "q", "integer32": "i", "integer16": "h", "integer8": "b",
            "natural64": "Q", "natural32": "I", "natural16": "H", "natural8": "B",
            "real64": "d", "real32": "f", "real16": "e"}


class _RegisterValue(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint8), ("count", ctypes.c_uint16),
                ("data", ctypes.c_uint8 * _REGISTER_DATA_MAX)]


class _Register(ctypes.Structure):
    _fields_ = [("is_mutable", ctypes.c_uint8), ("is_persistent", ctypes.c_uint8),
                ("value", _RegisterValue)]


class _Info(ctypes.Structure):
    _fields_ = [("software_vcs_revision", ctypes.c_uint64), ("protocol_major", ctypes.c_uint8),
                ("protocol_minor", ctypes.c_uint8), ("hardware_major", ctypes.c_uint8),
                ("hardware_minor", ctypes.c_uint8), ("software_major", ctypes.c_uint8),
                ("software_minor", ctypes.c_uint8), ("unique_id", ctypes.c_uint8 * _NODE_UID_LEN),
                ("name", ctypes.c_char * _NODE_NAME_LEN)]


class _Heard(ctypes.Structure):
    _fields_ = [("uptime_s", ctypes.c_uint32), ("node_id", ctypes.c_uint8), ("health", ctypes.c_uint8),
                ("mode", ctypes.c_uint8), ("vendor_status", ctypes.c_uint8)]


_SEND_FN = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32,
                            ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t)
_RECEIVE_FN = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32),
                               ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_size_t))

Elements = Union[str, bytes, Tuple[Union[int, float, bool], ...]]


@dataclass(frozen=True)
class RegisterValue:
    """A register's value: its variant (`TYPES`) and its elements, the text
    of a string, the bytes of an unstructured value, else a tuple of
    numbers, booleans for a bit array. An empty value is a register the
    node does not have."""

    type: str
    elements: Elements = ()

    @property
    def empty(self) -> bool:
        return self.type == "empty"

    def to_c(self) -> _RegisterValue:
        """The value as the library carries it: each element little-endian at
        its variant's width, a bit array packed from the lowest bit."""
        out = _RegisterValue()
        out.type = TYPES.index(self.type)
        if self.type == "string":
            data = str(self.elements).encode("utf-8")
            count = len(data)
        elif self.type == "unstructured":
            data = bytes(self.elements)
            count = len(data)
        elif self.type == "bit":
            bits = [bool(b) for b in self.elements]
            data = bytes(sum(1 << i for i, b in enumerate(bits[at:at + 8]) if b)
                         for at in range(0, len(bits), 8))
            count = len(bits)
        elif self.type in _FORMATS:
            data = struct.pack("<" + _FORMATS[self.type] * len(self.elements), *self.elements)
            count = len(self.elements)
        else:
            data, count = b"", 0
        if len(data) > _REGISTER_DATA_MAX:
            raise ValueError(f"a {self.type} value of {len(data)} B, a register holds "
                             f"{_REGISTER_DATA_MAX} at most")
        out.count = count
        ctypes.memmove(out.data, data, len(data))
        return out

    @classmethod
    def from_c(cls, value: _RegisterValue) -> "RegisterValue":
        """The value the library filled in."""
        kind = TYPES[value.type] if value.type < len(TYPES) else "empty"
        count = int(value.count)
        raw = bytes(value.data)
        if kind == "string":
            return cls(kind, raw[:count].decode("utf-8", "replace"))
        if kind == "unstructured":
            return cls(kind, raw[:count])
        if kind == "bit":
            return cls(kind, tuple(bool(raw[i // 8] >> (i % 8) & 1) for i in range(count)))
        if kind in _FORMATS:
            width = struct.calcsize("<" + _FORMATS[kind])
            return cls(kind, struct.unpack("<" + _FORMATS[kind] * count, raw[:width * count]))
        return cls("empty")


@dataclass(frozen=True)
class Register:
    """A register as the node answers it: its value and its flags."""

    value: RegisterValue
    mutable: bool
    persistent: bool


@dataclass(frozen=True)
class NodeInfo:
    """A node's identity as `GetInfo` serves it."""

    name: str
    unique_id: bytes
    software: Tuple[int, int]
    hardware: Tuple[int, int]
    protocol: Tuple[int, int]
    vcs_revision: int


@dataclass(frozen=True)
class Heartbeat:
    """A node a heartbeat named, as its last heartbeat said."""

    node_id: int
    health: int
    mode: int
    vendor_status: int
    uptime_s: int


SendFn = Callable[[int, bytes], int]
ReceiveFn = Callable[[], Optional[Tuple[int, bytes]]]


class CyphalLink:
    """One Cyphal link of the host. A node that does not answer raises
    TimeoutError, a link that fails OSError."""

    def __init__(self, handle: int, describe: str, keep: tuple = ()):
        self._handle = handle
        self._describe = describe
        self._keep = keep
        self._failure: Optional[BaseException] = None

    @classmethod
    def open_can(cls, can_iface: str = "can0", can_mtu: int = DEFAULT_CAN_MTU,
                 local_node_id: int = HOST_NODE_ID, **_ignored) -> "CyphalLink":
        return cls._open("can", can_iface, can_mtu, local_node_id)

    @classmethod
    def open_serial(cls, port: str, baud: int = DEFAULT_BAUD, local_node_id: int = HOST_NODE_ID,
                    **_ignored) -> "CyphalLink":
        return cls._open("serial", port, baud, local_node_id)

    @classmethod
    def _open(cls, kind: str, where: str, rate: int, local_node_id: int) -> "CyphalLink":
        """The link over Cyphal on `kind` ("can" or "serial") at the interface
        or port `where` at `rate` (the CAN MTU or the baud); OSError naming
        `where` when none opens."""
        lib = _device._load()
        opener = {"can": lib.nxs_cyphal_open_can, "serial": lib.nxs_cyphal_open_serial}[kind]
        err = ctypes.c_int(0)
        handle = opener(where.encode(), rate, local_node_id, ctypes.byref(err))
        if not handle:
            raise OSError(err.value, os.strerror(err.value), where)
        return cls(handle, f"cyphal-{kind} {where}")

    @classmethod
    def scripted(cls, send: SendFn, receive: ReceiveFn,
                 local_node_id: int = HOST_NODE_ID) -> "CyphalLink":
        """A link of CAN FD frames Python scripts: `send(can_id, data)` takes
        each frame the host sends and returns 0, `receive()` returns the
        next frame for the host or None. An exception in either fails the
        call with EIO and is raised again when it returns."""
        link = cls(0, "cyphal-can scripted")

        def c_send(_ctx, can_id, data, length):
            try:
                return int(send(int(can_id), bytes(data[:length])))
            except BaseException as exc:        # noqa: BLE001 (raised again by the call)
                link._failure = exc
                return -errno.EIO

        def c_receive(_ctx, can_id, data, length):
            try:
                frame = receive()
            except BaseException as exc:        # noqa: BLE001 (raised again by the call)
                link._failure = exc
                return -errno.EIO
            if frame is None:
                return 0
            can_id[0] = frame[0]
            payload = bytes(frame[1])[:_FRAME_MAX]
            ctypes.memmove(data, payload, len(payload))
            length[0] = len(payload)
            return 1

        send_cb, receive_cb = _SEND_FN(c_send), _RECEIVE_FN(c_receive)
        link._keep = (send_cb, receive_cb)
        err = ctypes.c_int(0)
        link._handle = _device._load().nxs_cyphal_open_scripted(send_cb, receive_cb, None, local_node_id,
                                                              ctypes.byref(err))
        if not link._handle:
            raise OSError(err.value, os.strerror(err.value), "a scripted Cyphal link")
        return link

    def describe(self) -> str:
        return self._describe

    def listen(self, window_ms: int) -> List[Heartbeat]:
        """The nodes whose heartbeat arrives within `window_ms`, lowest node-ID first."""
        out = (_Heard * _NODES_MAX)()
        n = self._check(_device._load().nxs_cyphal_listen(self._live(), window_ms, out, _NODES_MAX),
                        "listen")
        return [Heartbeat(int(h.node_id), int(h.health), int(h.mode), int(h.vendor_status),
                          int(h.uptime_s)) for h in out[:n]]

    def get_info(self, node_id: int) -> NodeInfo:
        out = _Info()
        self._check(_device._load().nxs_cyphal_get_info(self._live(), node_id, ctypes.byref(out)),
                    f"node {node_id} GetInfo")
        return NodeInfo(name=out.name.decode("utf-8", "replace"), unique_id=bytes(out.unique_id),
                        software=(out.software_major, out.software_minor),
                        hardware=(out.hardware_major, out.hardware_minor),
                        protocol=(out.protocol_major, out.protocol_minor),
                        vcs_revision=int(out.software_vcs_revision))

    def register_names(self, node_id: int) -> List[str]:
        """Every register's name, in the order the node lists them."""
        names: List[str] = []
        out = ctypes.create_string_buffer(_REGISTER_NAME_LEN)
        while len(names) <= 0xFFFF:
            self._check(_device._load().nxs_cyphal_register_name(self._live(), node_id, len(names), out),
                        f"node {node_id} register {len(names)}")
            name = out.value.decode("utf-8", "replace")
            if not name:
                break
            names.append(name)
        return names

    def access(self, node_id: int, name: str, value: Optional[RegisterValue] = None) -> Register:
        """Register `name` of a node: read, or written with `value` and read
        back. A register the node does not have reads an empty value."""
        written = value.to_c() if value is not None else None
        out = _Register()
        self._check(_device._load().nxs_cyphal_register_access(
            self._live(), node_id, name.encode("utf-8"),
            ctypes.byref(written) if written is not None else None, ctypes.byref(out)),
            f"node {node_id} register {name}")
        return Register(RegisterValue.from_c(out.value), bool(out.is_mutable), bool(out.is_persistent))

    def execute(self, node_id: int, command: int, parameter: bytes = b"") -> int:
        """Run `command` on a node; the status it answers, 0 for success."""
        status = ctypes.c_uint8(0xFF)
        data = (ctypes.c_uint8 * max(1, len(parameter)))(*parameter)
        self._check(_device._load().nxs_cyphal_execute(self._live(), node_id, command, data,
                                                     len(parameter), ctypes.byref(status)),
                    f"node {node_id} command {command}")
        return int(status.value)

    def close(self) -> None:
        if self._handle:
            _device._load().nxs_cyphal_close(self._handle)
            self._handle = 0

    def __enter__(self) -> "CyphalLink":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _live(self) -> int:
        return live(self._handle, "the Cyphal link")

    def _check(self, rc: int, what: str) -> int:
        if self._failure is not None:
            failure, self._failure = self._failure, None
            raise failure
        if rc >= 0:
            return rc
        if rc == -errno.ETIMEDOUT:
            raise TimeoutError(f"{what}: the node did not answer")
        raise OSError(-rc, f"{os.strerror(-rc)} ({what})")


def _declare_cyphal(lib: ctypes.CDLL) -> None:
    link = ctypes.c_void_p
    for name, args in (("nxs_cyphal_open_can", [ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8,
                                                ctypes.POINTER(ctypes.c_int)]),
                       ("nxs_cyphal_open_serial", [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint8,
                                                   ctypes.POINTER(ctypes.c_int)]),
                       ("nxs_cyphal_open_scripted", [_SEND_FN, _RECEIVE_FN, ctypes.c_void_p,
                                                     ctypes.c_uint8, ctypes.POINTER(ctypes.c_int)])):
        fn = getattr(lib, name)
        fn.restype = ctypes.c_void_p
        fn.argtypes = args
    lib.nxs_cyphal_close.restype = None
    lib.nxs_cyphal_close.argtypes = [link]
    for name, args in (("nxs_cyphal_listen", [link, ctypes.c_uint32, ctypes.POINTER(_Heard),
                                              ctypes.c_size_t]),
                       ("nxs_cyphal_get_info", [link, ctypes.c_uint8, ctypes.POINTER(_Info)]),
                       ("nxs_cyphal_register_name", [link, ctypes.c_uint8, ctypes.c_uint16,
                                                     ctypes.c_char_p]),
                       ("nxs_cyphal_register_access", [link, ctypes.c_uint8, ctypes.c_char_p,
                                                       ctypes.POINTER(_RegisterValue),
                                                       ctypes.POINTER(_Register)]),
                       ("nxs_cyphal_execute", [link, ctypes.c_uint8, ctypes.c_uint16,
                                               ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t,
                                               ctypes.POINTER(ctypes.c_uint8)])):
        fn = getattr(lib, name)
        fn.restype = ctypes.c_int
        fn.argtypes = args


_device._DECLARERS.append(_declare_cyphal)
if _device._lib is not None:
    _declare_cyphal(_device._lib)


__all__ = ["COMMAND_STORE_PERSISTENT_STATES", "CyphalLink", "Heartbeat", "NodeInfo", "Register",
           "RegisterValue", "STATUS_SUCCESS", "TYPES"]
