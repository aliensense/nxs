# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The tool's client of one pod, over libnxs-pod (`nxs_pod_*`, `nxs_device.h`): the same
operation set on I²C, Cyphal/CAN and Cyphal/serial, as `NxsClient` and the
capability surfaces the actions check."""

from __future__ import annotations

import ctypes
import errno
import json
import os
import time
from types import SimpleNamespace
from typing import List, Optional, Tuple

from nxs._libnxs import EREFUSED, Bus, live
from nxs.personality._libnxs_abi import (
    _Commission, _Diag, _Identity, _OutputInfo, _ParamInfo, _PROGRESS_FN,
    _Sample, _SocketInfo, _State, _StreamOpts, _XferState)
from nxs.personality._libnxs_calibration import PodCalibration
from nxs.personality._libnxs_clock import PodClock
from nxs.personality._libnxs_model import ModelPartition
from nxs.personality._libnxs_schedule import ModuleSchedule
from nxs.personality._libnxs_turns import Turns
from nxs.personality.capabilities import (
    SupportsBitTiming, SupportsCalibration, SupportsCameraRun,
    SupportsCanTermination, SupportsCommissioning, SupportsEgressDecimation,
    SupportsFaultCounters, SupportsIdentify, SupportsRecovery, SupportsSampleFifo,
    SupportsSocketPeek, SupportsTimeSync, validate_can_bitrate, validate_can_term,
    validate_commission, validate_sample_fifo_depth)
from nxs._generated_constants import CyphalDefaults, NxsDriverImage, NxsMap
from nxs.personality._libnxs_cyphal import DEFAULT_BAUD, DEFAULT_CAN_MTU, HOST_NODE_ID
from nxs.personality._libnxs_device import _load
from nxs.personality.client import COMMISSION_TOPICS, LINK_DROP_ADVICE, NxsClient, RawSample, running_socket
from nxs.personality.device_errors import DeviceRefused

_TRAILER_MAX = NxsDriverImage.MAX_TRAILER_SIZE
#: The default pod address on a port's bus and behind an NXS Hub before the aliases.
DEFAULT_I2C_ADDRESS = 0x30
DEFAULT_NODE_ID = CyphalDefaults.DEFAULT_NODE_ID
#: The per-subject decimation gates, by the pod's subject bucket (1 onward).
DECIMATION_SUBJECTS = ("acceleration", "angular_velocity", "magnetic_field", "temperature",
                       "pressure", "scalar")
_RESET_SETTLE_MS = 2000
#: How long a wait for samples holds the client before another thread's call gets its turn.
_SLICE_S = 0.01
#: The store file of the images I²C pods run from RAM, by serial: the map names an image in RAM by
#: its IDENTITY's key, so the host keeps the image's own name beside the key.
TRANSIENT_NAMES = "transient-images.json"


def _transient_names() -> dict:
    """The records by serial; a file or an entry of another shape is no record, and the next upload writes one."""
    from nxs import store
    try:
        names = json.loads((store.state_dir() / TRANSIENT_NAMES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {serial: kept for serial, kept in names.items() if isinstance(kept, dict)} if isinstance(names, dict) else {}


def _text(raw: bytes) -> str:
    return raw.decode("ascii", "replace")


#: A parameter's kind by `ParamKind`, as the tool names it; a transport that serves none reads None.
_KIND_NAMES = {value: name.lower() for value, name in NxsDriverImage.ParamKind._NAMES.items()}


def _param_dict(index: int, info: "_ParamInfo") -> dict:
    """One parameter descriptor as the tool reads it."""
    return {"idx": index, "name": _text(info.name),
            "type": "enum" if info.param_type == 0 else "range",
            "kind": _KIND_NAMES.get(int(info.kind)),
            "default": int(info.default_value), "current": int(info.current),
            "values": [int(v) for v in info.values[:info.num_values]], "unit": _text(info.unit)}


def _output_dict(index: int, info: "_OutputInfo") -> dict:
    """One output descriptor as the tool reads it."""
    from nxs.image import FIELD_TYPE_NAMES

    return {"idx": index, "name": _text(info.name),
            "type": FIELD_TYPE_NAMES.get(info.field_type, f"type{info.field_type}"),
            "byte_order": "big" if info.byte_order == 0 else "little",
            "semantic": int(info.semantic), "byte_off": int(info.byte_offset),
            "count": int(info.count), "scale": float(info.scale), "offset": float(info.offset),
            "unit": _text(info.unit)}


def _bus_path(bus) -> str:
    """The device node of an I²C bus given as a number, a digit string or a path."""
    if bus is None:
        raise ValueError("an I2C client needs a bus: an int bus number or a device path")
    if isinstance(bus, str) and not bus.isdigit():
        if not bus.startswith("/"):
            raise ValueError(f"I2C bus '{bus}': expected an integer, 'N', or a device path "
                             f"like /dev/i2c-N")
        return bus
    return f"/dev/i2c-{int(bus)}"


def _commission_node(record, node_addr, topics) -> None:
    """The node id and the topic ids given into the commission `record`, each one not given kept."""
    if node_addr is not None:
        # 0xFFFF reverts to the compiled default: the device keeps what it is given.
        record.node_id = (CyphalDefaults.DEFAULT_NODE_ID if int(node_addr) == 0xFFFF
                          else int(node_addr))
    for i, name in enumerate(COMMISSION_TOPICS):
        if topics and name in topics:
            record.topic_ids[i] = int(topics[name])


class Pod(PodClock, PodCalibration, NxsClient, SupportsRecovery, SupportsTimeSync, SupportsIdentify, SupportsSocketPeek,
           SupportsFaultCounters, SupportsBitTiming, SupportsCanTermination, SupportsSampleFifo,
           SupportsCalibration, SupportsCommissioning, ModelPartition, ModuleSchedule):
    """The tool's client of one pod, over the library (`nxs_pod_*`): the
    same operation set on every transport, with `describe` naming what the
    wire cannot carry, a module's model (`ModelPartition`) and an NXS
    Module's schedule (`ModuleSchedule`). A refusal the pod answered raises
    DeviceRefused with the pod's own errno; a dead link raises OSError, a
    silent pod TimeoutError."""

    def __init__(self, handle: int, bus: Optional[Bus] = None, owned: bool = True,
                 describe: str = "", address: Optional[int] = None, on: Optional[Bus] = None):
        super().__init__()
        self._handle = handle
        self._lib = Turns(handle)
        self._bus = bus
        self._on = on or bus
        self._address = address
        self._owned = owned
        self._describe = describe
        self._last_failure: Optional[str] = None
        self._loaded = ("", "")  # the name and the served key of the image this client loaded into RAM
        self._poll_hz = 0
        self._stream = 0

    # ── opening ───────────────────────────────────────────
    @classmethod
    def open_i2c(cls, bus, address: int = DEFAULT_I2C_ADDRESS, **_ignored) -> "Pod":
        """The pod at `address` on `bus` (a number or a device path); the
        bus handle is the client's own and closes with it."""
        path = _bus_path(bus)
        handle_bus = Bus.open(path)
        err = ctypes.c_int(0)
        handle = _load().nxs_device_open_i2c(handle_bus._live(), address, ctypes.byref(err))
        if not handle:
            handle_bus.close()
            raise OSError(err.value, os.strerror(err.value), f"NXS Pod at {address:#04x} on {path}")
        return cls(handle, bus=handle_bus, describe=f"i2c {path}@{address:#04x}", address=address)

    @classmethod
    def on_bus(cls, bus: Bus, address: int) -> "Pod":
        """The pod at `address` on an open bus the caller keeps."""
        err = ctypes.c_int(0)
        handle = _load().nxs_device_open_i2c(bus._live(), address, ctypes.byref(err))
        if not handle:
            raise OSError(err.value, os.strerror(err.value), f"NXS Pod at {address:#04x}")
        return cls(handle, describe=f"i2c @{address:#04x}", address=address, on=bus)

    @classmethod
    def open_can(cls, can_iface: str = "can0", can_mtu: int = DEFAULT_CAN_MTU, local_node_id: int = HOST_NODE_ID,
                 remote_node_id: int = DEFAULT_NODE_ID, **_ignored) -> "Pod":
        return cls._open_cyphal("can", can_iface, can_mtu, local_node_id, remote_node_id)

    @classmethod
    def open_serial(cls, port: str, baud: int = DEFAULT_BAUD, local_node_id: int = HOST_NODE_ID,
                    remote_node_id: int = DEFAULT_NODE_ID, **_ignored) -> "Pod":
        return cls._open_cyphal("serial", port, baud, local_node_id, remote_node_id)

    @classmethod
    def _open_cyphal(cls, kind: str, where: str, rate: int, local_node_id: int, remote_node_id: int) -> "Pod":
        """The pod at node `remote_node_id` over Cyphal on `kind` ("can" or "serial"), opened at the interface
        or port `where` at `rate` (the CAN MTU or the baud); OSError naming `where` when none opens."""
        lib = _load()
        opener = {"can": lib.nxs_device_open_can, "serial": lib.nxs_device_open_serial}[kind]
        err = ctypes.c_int(0)
        handle = opener(where.encode(), rate, local_node_id, remote_node_id, ctypes.byref(err))
        if not handle:
            raise OSError(err.value, os.strerror(err.value), where)
        return cls(handle, describe=f"cyphal-{kind} {where} node {remote_node_id}")

    def _live(self) -> int:
        return live(self._handle, "the NXS Pod")

    def _check(self, rc: int, what: str = "") -> None:
        if rc == 0:
            return
        if rc == -EREFUSED:
            refusal = self._lib.refusal
            raise DeviceRefused(refusal.device_errno, refusal.reason.decode())
        if self._bus is not None and self._bus._failure is not None:
            raise self._bus._failure
        text = os.strerror(-rc) + (f" ({what})" if what else "")
        if rc == -errno.EILSEQ:
            raise OSError(-rc, f"a row read came back inconsistent ({what}): run again, and check that no other program drives the bus")
        if rc == -errno.ETIMEDOUT:
            raise TimeoutError(f"the NXS Pod did not answer: {text}")
        raise OSError(-rc, text)

    @property
    def caps(self) -> int:
        return self._lib.nxs_device_caps(self._live())

    @property
    def address(self) -> Optional[int]:
        """The pod door's I²C address, None on Cyphal."""
        return self._address

    def describe(self) -> str:
        return self._describe

    # ── liveness ──────────────────────────────────────────
    def probe(self) -> bool:
        rc = self._lib.nxs_device_probe(self._live())
        if rc < 0:
            self._last_failure = os.strerror(-rc)
            return False
        self._last_failure = None
        return rc == 1

    def probe_failure_detail(self) -> Optional[str]:
        return self._last_failure

    def link_dropped(self) -> bool:
        return self._lib.nxs_device_link_dropped(self._live()) == 1

    def disconnect_message(self) -> str:
        if self._describe.startswith("cyphal-serial"):
            return ("serial link dropped mid-session — the USB device disconnected. "
                    + LINK_DROP_ADVICE)
        return super().disconnect_message()

    def _identity(self) -> _Identity:
        out = _Identity()
        self._check(self._lib.nxs_device_read_identity(self._live(), ctypes.byref(out)), "identity")
        return out

    def release(self) -> Optional[int]:
        return self._identity().release or None

    def read_serial(self) -> Optional[bytes]:
        try:
            return bytes.fromhex(self._identity().serial.decode())
        except (OSError, TimeoutError, ValueError):
            return None

    def read_fw_version(self) -> Optional[str]:
        try:
            identity = self._identity()
        except (OSError, TimeoutError):
            return None
        describe = identity.fw_describe.decode()
        return describe or f"{identity.fw_major}.{identity.fw_minor}"

    def read_fw_version_pair(self) -> Optional[tuple]:
        try:
            identity = self._identity()
        except (OSError, TimeoutError):
            return None
        return int(identity.fw_major), int(identity.fw_minor)

    def read_fw_confirmed(self) -> Optional[bool]:
        confirmed = self._identity().fw_confirmed
        return None if confirmed < 0 else confirmed != 0

    def identify(self) -> None:
        self._check(self._lib.nxs_device_identify(self._live()), "identify")

    # ── the personality VM ─────────────────────────────────────
    def _read_state(self) -> _State:
        out = _State()
        self._check(self._lib.nxs_device_read_state(self._live(), ctypes.byref(out)), "state")
        return out

    def _name(self) -> str:
        """The running personality's name: an image in RAM serves its IDENTITY's key, and the record of the
        last load under that key names it, over this client's own load; one no record names reads unnamed."""
        name = self._read_state().personality_name.decode()
        if not name or self._address is None or running_socket(self) is not None:
            return name
        loaded, key = self._loaded
        serial = self.read_serial()
        kept = _transient_names().get(serial.hex()) if serial else None
        if kept and kept.get("compatible") == (key if name == loaded else name):
            return str(kept["name"])
        return name if name == loaded else ""

    def _served_name(self) -> str:
        """The name the pod serves another client for the image it runs, "" where it serves none."""
        if self._on is None or self._address is None:
            return ""
        err = ctypes.c_int(0)
        handle = self._lib.nxs_device_open_i2c(self._on._live(), self._address, ctypes.byref(err))
        if not handle:
            return ""
        try:
            state = _State()
            rc = self._lib.nxs_device_read_state(handle, ctypes.byref(state))
            return state.personality_name.decode() if rc == 0 else ""
        finally:
            self._lib.nxs_device_close(handle)

    def upload_image(self, image: bytes) -> None:
        self._check(self._lib.nxs_device_upload(self._live(), bytes(image), len(image)), "upload")
        if self._address is None:
            return                  # Cyphal serves the running image's name itself
        name = self._read_state().personality_name.decode()
        if not name or running_socket(self) is not None:
            return
        served = self._served_name()
        self._loaded = (name, served)
        serial = self.read_serial()
        if not served or not serial:
            return                  # an image no IDENTITY names, which this client alone names
        from nxs import store
        names = _transient_names()
        names[serial.hex()] = {"compatible": served, "name": name}
        try:
            store.write_store_file(store.state_dir() / TRANSIENT_NAMES, json.dumps(names))
        except OSError:
            pass                    # the older record stays: it names the image where its key is this one's

    def vm_run(self) -> None:
        self._check(self._lib.nxs_device_vm_run(self._live()), "run")

    def vm_stop(self) -> None:
        self._check(self._lib.nxs_device_vm_stop(self._live()), "stop")

    def vm_reset(self) -> None:
        self._check(self._lib.nxs_device_vm_reset(self._live(), _RESET_SETTLE_MS), "reset")

    def read_personality_name(self) -> str:
        return self._name()

    def read_sample_size(self) -> int:
        return int(self._read_state().sample_size)

    def read_sample_count(self) -> int:
        return int(self._read_state().sample_count)

    def read_status(self) -> int:
        return int(self._read_state().status)

    def read_vm_state(self) -> int:
        return int(self._read_state().vm_state)

    def read_error_code(self) -> int:
        return int(self._read_state().error_code)

    def read_runner_state(self) -> int:
        return int(self._read_state().runner_state)

    def read_probe_retries(self) -> int:
        return int(self._read_state().probe_retries)

    def read_descriptor_epoch(self) -> int:
        return int(self._read_state().descriptor_epoch)

    # ── the store ─────────────────────────────────────────
    def save(self) -> None:
        self._check(self._lib.nxs_device_save(self._live()), "save")

    def delete(self, socket: int) -> None:
        self._check(self._lib.nxs_device_delete(self._live(), socket), f"delete socket {socket}")

    def clear_store(self) -> None:
        self._check(self._lib.nxs_device_clear_store(self._live()), "clear store")

    def read_socket(self, socket: int):
        """What store socket `socket` holds, None when empty; DeviceRefused(EBUSY)
        while a session holds the store. `state` (`SocketState`) and `crc`
        are None where the pod serves neither, a pod of `GetDriverInfo` 1.0.
        A FILE socket's `name` is its label and its `model` None. `held` is
        the sockets that hold an image or a file, None where the transport
        serves no count. `error_code` is the device's error code with the
        answer, in its numbering; I²C serves none and reads 0."""
        from nxs.image import MODEL_NAMES

        info = _SocketInfo()
        rc = self._lib.nxs_device_socket_info(self._live(), socket, ctypes.byref(info))
        if rc == -errno.ENOENT:
            return None
        if rc == -errno.EBUSY:
            raise DeviceRefused(errno.EBUSY, "a calibration procedure or firmware push holds "
                                             "the store")
        self._check(rc, f"read socket {socket}")
        return SimpleNamespace(name=info.name.decode(), num_params=info.num_params,
                               num_outputs=info.num_outputs, i2c_addr=info.i2c_addr,
                               model=MODEL_NAMES.get(info.model),
                               state=None if info.state == 0xFF else int(info.state),
                               crc=int(info.crc) or None,
                               held=None if info.held == 0xFF else int(info.held),
                               error_code=int(info.error_code))

    def read_personality_info(self, socket: int) -> bytes:
        out = (ctypes.c_uint8 * _TRAILER_MAX)()
        length = ctypes.c_size_t(0)
        self._check(self._lib.nxs_device_personality_info(self._live(), socket, out, _TRAILER_MAX,
                                                      ctypes.byref(length)), "personality info")
        return bytes(out[:length.value])

    # ── parameters and outputs ────────────────────────────
    def read_capabilities(self) -> List[dict]:
        """Every parameter the pod describes, by its u16 index up to the
        first the pod does not serve."""
        out: List[dict] = []
        for index in range(NxsMap.ROW_CAPACITY_MAX):
            param = self._param(index)
            if param is None:
                break
            out.append(param)
        return out

    def _param(self, index: int) -> Optional[dict]:
        """The parameter at `index`, None past the last."""
        info = _ParamInfo()
        rc = self._lib.nxs_device_param(self._live(), index, ctypes.byref(info))
        if rc == -errno.ENOENT:
            return None
        self._check(rc, f"parameter {index}")
        return _param_dict(index, info)

    def write_param(self, index: int, value: int) -> None:
        self._check(self._lib.nxs_device_set_param(self._live(), index, value), f"set parameter {index}")

    def set_param(self, name: str, value: int) -> None:
        for param in self.read_capabilities():
            if param["name"] == name:
                self.write_param(param["idx"], value)
                return
        raise KeyError(name)

    def read_outputs(self) -> Optional[List[dict]]:
        """The output descriptors, bracketed by the descriptor epoch: []
        when the pod serves none, None when the set kept changing."""
        for _attempt in range(3):
            epoch = self.read_descriptor_epoch()
            if epoch == 0:
                return []
            outs: List[dict] = []
            for index in range(255):
                info = _OutputInfo()
                rc = self._lib.nxs_device_output(self._live(), index, ctypes.byref(info))
                if rc == -errno.ENOENT:
                    break
                self._check(rc, f"output {index}")
                outs.append(_output_dict(index, info))
            if self.read_descriptor_epoch() == epoch:
                return outs
        return None

    def _descriptor_token(self) -> int:
        return self.read_descriptor_epoch()

    # ── the stream ────────────────────────────────────────
    @staticmethod
    def _subject_index(subject) -> int:
        if subject is None:
            return 0
        if subject not in DECIMATION_SUBJECTS:
            raise ValueError(f"unknown decimation subject {subject!r}")
        return DECIMATION_SUBJECTS.index(subject) + 1

    def read_decimation(self, subject=None) -> int:
        value = ctypes.c_uint16(0)
        self._check(self._lib.nxs_device_decimation(self._live(), self._subject_index(subject),
                                                ctypes.byref(value)), "decimation")
        return value.value

    def write_decimation(self, value: int, subject=None) -> None:
        self._check(self._lib.nxs_device_set_decimation(self._live(), self._subject_index(subject),
                                                    int(value)), "decimation")

    def read_sample_fifo_depth(self) -> int:
        depth = ctypes.c_uint32(0)
        in_effect = ctypes.c_uint32(0)
        self._check(self._lib.nxs_device_sample_fifo_depth(self._live(), ctypes.byref(depth),
                                                       ctypes.byref(in_effect)), "fifo depth")
        return depth.value

    def write_sample_fifo_depth(self, records: int) -> None:
        validate_sample_fifo_depth(records)
        self._check(self._lib.nxs_device_set_sample_fifo_depth(self._live(), int(records)),
                    "fifo depth")

    def set_output_rate(self, hz) -> None:
        super().set_output_rate(hz)
        self._poll_hz = int(round(hz))

    def _arm_stream(self, every_nth: int) -> None:
        opts = _StreamOpts(poll_hz=self._poll_hz, every_nth=max(1, int(every_nth)))
        err = ctypes.c_int(0)
        with self._lib.turn():
            if self._stream:
                return
            stream = self._lib.nxs_stream_open(self._live(), ctypes.byref(opts), ctypes.byref(err))
            if err.value == EREFUSED:
                self._lib.keep_refusal()
            if not stream:
                self._check(-err.value, "stream")
            self._stream = stream

    def _disarm_stream(self) -> None:
        with self._lib.turn():
            stream, self._stream = self._stream, 0
            if stream:
                self._lib.nxs_stream_close(stream)

    def _next_raw(self, timeout: float) -> Optional[RawSample]:
        self._arm_stream(1)
        sample = _Sample()
        deadline = time.monotonic() + timeout
        rc = -errno.ETIMEDOUT
        while rc == -errno.ETIMEDOUT:
            left = max(0.0, deadline - time.monotonic())
            with self._lib.turn():
                if not self._stream:
                    return None         # its owner stopped it while this thread waited
                rc = self._lib.nxs_stream_next(self._stream, int(min(left, _SLICE_S) * 1e9), ctypes.byref(sample))
                hold_ns = self._lib.nxs_stream_hold_ns(self._stream)
            if rc == -errno.ETIMEDOUT and left <= _SLICE_S:
                return None
        self._check(rc, "sample")
        return (int(sample.seq), bytes(sample.data[:sample.len]), int(sample.timestamp_us),
                int(sample.host_ns), int(hold_ns))

    @property
    def lost_samples(self) -> Optional[int]:
        with self._lib.turn():
            lost = self._lib.nxs_stream_lost(self._stream) if self._stream else -1
        return None if lost < 0 else int(lost)

    # ── commissioning ─────────────────────────────────────
    def _commission_record(self) -> _Commission:
        out = _Commission()
        self._check(self._lib.nxs_device_commission_read(self._live(), ctypes.byref(out)),
                    "identity record")
        return out

    def read_identity(self) -> dict:
        record = self._commission_record()
        return {"node_addr": int(record.node_id),
                "topics": {name: int(record.topic_ids[i]) for i, name in enumerate(COMMISSION_TOPICS)}}

    def commission(self, node_addr=None, topics=None, can_bitrate=None, can_term=None) -> None:
        validate_commission(node_addr, topics)
        if can_bitrate is not None:
            validate_can_bitrate(*can_bitrate)
        if can_term is not None:
            validate_can_term(can_term)
        # What is not given keeps the pod's value: the record persists whole.
        record = self._commission_record()
        _commission_node(record, node_addr, topics)
        if can_bitrate is not None:
            record.can_bitrate, record.can_data_bitrate = int(can_bitrate[0]), int(can_bitrate[1])
        record.can_term = 0xFF if can_term is None else (0 if can_term == 0xFFFF else int(can_term))
        self._check(self._lib.nxs_device_commission(self._live(), ctypes.byref(record)), "commission")

    def read_can_term(self) -> int:
        on = ctypes.c_uint8(0)
        self._check(self._lib.nxs_device_can_term(self._live(), ctypes.byref(on)), "can term")
        return int(on.value)

    def write_can_term(self, value: int) -> None:
        validate_can_term(value)
        self._check(self._lib.nxs_device_set_can_term(self._live(), 0 if value == 0xFFFF else int(value)),
                    "can term")

    def read_can_bitrate(self) -> tuple:
        record = self._commission_record()
        if record.can_bitrate == 0:
            return CyphalDefaults.CAN_BITRATE_DEFAULT, CyphalDefaults.CAN_BITRATE_DATA_DEFAULT
        return int(record.can_bitrate), int(record.can_data_bitrate)

    def write_can_bitrate(self, nominal: int, data: int) -> None:
        self.commission(can_bitrate=(nominal, data))

    # ── firmware ──────────────────────────────────────────
    def push_image(self, bin_path: str, chunk_size: int = 32, progress_cb=None) -> int:
        with open(bin_path, "rb") as fh:
            data = fh.read()

        def c_progress(_ctx, done, total):
            if progress_cb is not None:
                progress_cb(int(done), int(total))

        cb = _PROGRESS_FN(c_progress)
        self._check(self._lib.nxs_device_push_firmware(self._live(), data, len(data), cb, None),
                    "firmware push")
        return len(data)

    def confirm_fw(self) -> None:
        self._check(self._lib.nxs_device_confirm_firmware(self._live()), "confirm firmware")

    def read_xfer_state(self) -> Tuple[int, int, int]:
        out = _XferState()
        self._check(self._lib.nxs_device_xfer_state(self._live(), ctypes.byref(out)), "transfer state")
        return int(out.phase), int(out.type), int(out.error)

    def read_session(self) -> Optional[int]:
        """The session an I²C pod holds, `NxsMap.Session`; None over Cyphal."""
        return self.read_xfer_state()[1] if self._address is not None else None

    def xfer_abort(self) -> None:
        self._check(self._lib.nxs_device_xfer_abort(self._live()), "transfer abort")

    def recover(self) -> int:
        self._check(self._lib.nxs_device_recover(self._live()), "recover")
        return 0

    def reboot(self) -> None:
        self._check(self._lib.nxs_device_reboot(self._live()), "reboot")

    # ── diagnostics ───────────────────────────────────────
    def _diag(self) -> _Diag:
        out = _Diag()
        self._check(self._lib.nxs_device_read_diag(self._live(), ctypes.byref(out)), "diagnostics")
        return out

    def read_io_err_count(self) -> int:
        return int(self._diag().vm_io_errors)

    def read_probe_failed_count(self) -> int:
        return int(self._diag().probe_failures)

    def read_drdy_coalesced_count(self) -> int:
        return int(self._diag().drdy_coalesced)

    def read_ingress_reject_count(self) -> int:
        return int(self._diag().ingress_rejects)

    def read_cmd_queue_overflow_count(self) -> int:
        return int(self._diag().cmd_queue_overflows)

    def _diag_cell(self, counter: str, absent: Optional[int] = None) -> int:
        """One `DIAG` cell by its `DiagCounter` name; `absent` where the
        transport serves no such cell (a pod without a pod bus heals none)."""
        from nxs._generated_constants import NxsMap

        out = ctypes.c_uint32()
        rc = self._lib.nxs_device_read_diag_counter(self._live(), int(getattr(NxsMap.DiagCounter, counter)),
                                                ctypes.byref(out))
        if rc == -errno.ENOTSUP and absent is not None:
            return absent
        self._check(rc, "diagnostics")
        return int(out.value)

    def read_io_errno(self) -> int:
        return self._diag_cell("VM_IO_ERRNO")

    def read_bus_heal_count(self) -> int:
        return self._diag_cell("BUS_HEALS", absent=0)

    def read_bus_heal_errno(self) -> int:
        return self._diag_cell("BUS_HEAL_ERRNO", absent=0)

    # ── the map's doors ───────────────────────────────────
    def door(self, address: int):
        """The door of the NXS map at `address` on this client's bus: the
        pod's camera door, or its pod door at the client's own address. A
        client the schedule handed over has none."""
        from nxs.personality._libnxs_map import Door

        if self._on is None:
            raise RuntimeError("a door is reached over the bus this client runs on")
        return Door(self._on, address)

    # ── lifetime ──────────────────────────────────────────
    def close(self) -> None:
        """Close the pod; one the schedule handed over is the schedule's to close."""
        # One hold: a reader on another thread would start the stream again in between.
        with self._lib.turn():
            self._disarm_stream()
            if self._owned:
                self._lib.close()
            else:
                self._lib.leave()
            self._handle = 0
        self._on = None
        if self._bus is not None:
            self._bus.close()
            self._bus = None

    def __enter__(self) -> "Pod":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


class I2cPod(Pod, SupportsCameraRun):
    """The pod over I²C: the NXS map at its pod door, which also runs cam personalities."""


class CyphalPod(Pod, SupportsEgressDecimation):
    """The pod over Cyphal: its samples are pushed under the decimation gate."""
