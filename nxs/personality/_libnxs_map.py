# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""One door of the NXS Device Interface, over libnxs-pod (`nxs_door_*`, `nxs_device.h`):
the header and its region table, the description read through the paged
window once per epoch, the rows and their cells, the mode table, and a
commit by rows with the windows of the manual's commit. One door serves
at each address: a pod's pod door and camera door, an NXS Camera's one."""

from __future__ import annotations

import ctypes
import errno
import os
import struct
from typing import (Any, Callable, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple,
                    Union)

from nxs.personality import _libnxs_device as _device
from nxs.version import reads_release, release_text, spoken_layouts
from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs._libnxs import Bus, _Param, live
from nxs.personality._libnxs_device import _load
from nxs.records.parameters import Parameter

MapReg = NxsMap.MapReg
MapState = NxsMap.MapState
ParamId = NxsMap.ParamId
ParamKind = NxsDriverImage.ParamKind
RegionType = NxsMap.RegionType

#: errno EINVAL in the device's libc, what a refused commit reads in `ERROR`.
ERRNO_EINVAL = 22
#: The header's cells a host reads, in one latched read of `MAP_LATCH_SIZE` bytes.
HEADER = struct.Struct("<BBBBBB4xBBBBHHHHBBBxBB2xBBBBBBBxIIH")
REGION = struct.Struct("<BBHH2x")
assert HEADER.size == MapReg.COMMIT
assert REGION.size == NxsMap.REGION_ENTRY_SIZE
_CELL = struct.Struct("<I")
#: The arrays of the `CELLS` region in their order from its base.
CELL_ARRAYS = ("live", "min", "max", "step", "staged")
#: The kinds a commit takes: every kind of the enum.
COMMIT_KINDS = (ParamKind.APPLY, ParamKind.RUN, ParamKind.GATE)
#: The four values `STATE` takes; a read outside them is the device's fault, since the host reads an idle wire.
STATES = frozenset(int(s) for s in (MapState.INERT, MapState.READY, MapState.BUSY, MapState.FAULT))
#: The tries of a probe of the pod door: a pod that boots answers nothing
#: for a moment, and three tries tell a booting pod from none.
POD_PROBES = 3
#: The owning personality's place in a row's flags: the lowest bit of the owner field.
OWNER_SHIFT = (NxsMap.ROW_FLAG_OWNER & -NxsMap.ROW_FLAG_OWNER).bit_length() - 1
#: The region types every door lists.
REQUIRED_REGIONS = (RegionType.CELLS, RegionType.DESCRIPTION, RegionType.DEVICE)
#: A region's base is a multiple of this.
REGION_ALIGN = 0x100
#: `RUN_MS` with nothing staged, in ms: the contract's floor a device ends an empty set's commit in.
EMPTY_RUN_MS = NxsMap.EMPTY_SET_RUN_MS
#: Personalities a door serves at most: the owner field's values.
PERSONALITIES_MAX = (NxsMap.ROW_FLAG_OWNER >> OWNER_SHIFT) + 1
#: Linux's number for a kernel door driver that offers no node; a Mac's errno module lacks the name.
ENOPKG = getattr(errno, "ENOPKG", 65)
#: The step that lets this user ask the kernel door driver: the camera buses' group.
JOIN_I2C = 'sudo usermod -aG i2c "$USER", then log in again'
_USER_REFUSED = ("{door} commits through its kernel driver, and /dev/nxs-door refuses this user", JOIN_I2C)
#: A commit the host's kernel door driver refused, by its errno: the line, `{door}` naming the door, and the step.
_DRIVER_REFUSALS: Dict[int, Tuple[str, Optional[str]]] = {
    errno.EPROTONOSUPPORT: ("{door} is bound to a kernel driver that does not serve this device", None),
    errno.EACCES: _USER_REFUSED,
    errno.EPERM: _USER_REFUSED,
    ENOPKG: ("{door}: the kernel door driver on this host offers no /dev/nxs-door", "nxs install"),
}


class RunTimes(NamedTuple):
    """`RUN_MS` as a door painted it across the commits of one kind that
    ended READY: the shortest, the longest and the last."""
    least: int
    most: int
    last: int


class MapRefused(OSError):
    """What a door answers instead of what a client asks of it: no layout
    this tool speaks, or a commit it ended without taking. The message
    names the fact."""


class MapInert(MapRefused):
    """The door reads INERT: no run has configured its hardware, and a
    `COMMIT` written now is ignored."""


class MapStale(MapRefused):
    """The door's `DESCRIPTOR_EPOCH` moved since its rows were read: the
    indices may name other rows, so the client reads the description again."""


class _CommitEnd(ctypes.Structure):
    _fields_ = [("state", ctypes.c_uint8), ("error", ctypes.c_uint8), ("run_ms", ctypes.c_uint16),
                ("held_ms", ctypes.c_uint32)]


class _Region(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint8), ("flags", ctypes.c_uint8), ("base", ctypes.c_uint16),
                ("size", ctypes.c_uint16)]


class _DoorHeader(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint8) for name in (
        "door", "module_kind", "state", "error", "fw_major", "fw_minor", "fw_patch", "apply_count",
        "fault_count", "personality_count", "region_count", "descriptor_epoch")] + [
        ("param_count", ctypes.c_uint16), ("row_capacity", ctypes.c_uint16), ("run_ms", ctypes.c_uint16),
        ("release", ctypes.c_uint32), ("desc_size", ctypes.c_uint32),
        ("regions", _Region * NxsMap.REGION_TABLE_MAX)]


assert ctypes.sizeof(_DoorHeader) == 124


def _declare_door(lib: ctypes.CDLL) -> None:
    u8p = ctypes.POINTER(ctypes.c_uint8)
    lib.nxs_door_open.restype = ctypes.c_void_p
    lib.nxs_door_open.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_door_close.restype = None
    lib.nxs_door_close.argtypes = [ctypes.c_void_p]
    for name, args in (("nxs_door_probe", [ctypes.c_void_p, ctypes.POINTER(_DoorHeader)]),
                       ("nxs_door_description", [ctypes.c_void_p, u8p, ctypes.c_size_t,
                                                 ctypes.POINTER(ctypes.c_size_t)]),
                       ("nxs_door_read", [ctypes.c_void_p, ctypes.c_uint16, u8p, ctypes.c_size_t]),
                       ("nxs_door_write", [ctypes.c_void_p, ctypes.c_uint16, u8p, ctypes.c_size_t]),
                       ("nxs_door_commit", [ctypes.c_void_p, ctypes.POINTER(_Param), ctypes.c_size_t,
                                            ctypes.POINTER(_CommitEnd)]),
                       ("nxs_door_discard", [ctypes.c_void_p])):
        fn = getattr(lib, name)
        fn.restype = ctypes.c_int
        fn.argtypes = args


_device._DECLARERS.append(_declare_door)
if _device._lib is not None:
    _declare_door(_device._lib)


def identity_fact(map_id: int, release: int) -> Optional[str]:
    """Why a door of this identity and release is none this tool speaks,
    None when it is one: `MAP_ID` reads `MAP_ID_VALUE` and `RELEASE` the
    tool's MAJOR, at any MINOR."""
    if map_id == NxsMap.MAP_ID_VALUE and reads_release(release):
        return None
    if map_id == NxsMap.MAP_ID_VALUE:
        return f"id {map_id:#04x} of release {release_text(release)}, {spoken_layouts()}"
    return f"id {map_id:#04x}, and a door of the NXS Device Interface reads id {NxsMap.MAP_ID_VALUE:#04x}"


def decode_header(raw: bytes) -> Dict[str, Any]:
    """The header from one latched read of its `MAP_LATCH_SIZE` bytes, the
    region table's `REGION_COUNT` entries under `regions` and the door's
    `ProbeVerdict` under `probe`."""
    (map_id, door, state, error, fw_major, fw_minor, apply_count, fault_count, output_count, sample_size,
     sample_count, run_ms, param_count, row_capacity, personality_count, region_count, module_kind,
     vm_state, runner_state, epoch, fw_patch, click_addr, vm_error,
     probe_retries, status, calibration_epoch, release, desc_size, desc_page) = HEADER.unpack_from(raw)
    count = min(region_count, NxsMap.REGION_TABLE_MAX)
    regions = [dict(zip(("type", "flags", "base", "size"),
                        REGION.unpack_from(raw, MapReg.REGION_TABLE + REGION.size * i)))
               for i in range(count)]
    return {"id": map_id, "door": door, "release": release, "state": state, "error": error,
            "fw": (fw_major, fw_minor), "fw_patch": fw_patch, "param_count": param_count,
            "row_capacity": row_capacity, "personality_count": personality_count,
            "region_count": region_count, "apply_count": apply_count, "fault_count": fault_count,
            "output_count": output_count, "sample_size": sample_size, "sample_count": sample_count,
            "run_ms": run_ms, "module_kind": module_kind,
            "epoch": epoch, "desc_size": desc_size, "desc_page": desc_page, "regions": regions,
            "vm_state": vm_state, "runner_state": runner_state,
            "click_addr": click_addr, "vm_error": vm_error,
            "probe_retries": probe_retries, "status": status, "calibration_epoch": calibration_epoch,
            "probe": raw[MapReg.PROBE]}


def header_fact(header: Mapping[str, Any]) -> Optional[str]:
    """Why a header's cells break the interface, None when they hold: the
    door, the counts and the capacity. A driver door with no personality
    running counts 0 personalities. A `MODULE_KIND` this tool does not
    know is a device's own class."""
    if header["door"] not in (NxsMap.Door.MAIN, NxsMap.Door.DRIVER):
        return f"DOOR {header['door']}, and a door reads 1 or 2"
    fact = _counts_fact(header)
    if fact is not None:
        return fact
    if header["state"] not in STATES:
        return f"STATE {header['state']}, outside the four"
    missing = [RegionType._NAMES[t] for t in REQUIRED_REGIONS
               if not any(r["type"] == t for r in header["regions"])]
    if missing:
        return f"a region table without {', '.join(missing)}"
    return None


def _counts_fact(header: Mapping[str, Any]) -> Optional[str]:
    """Why a header's capacity and counts break the interface, None when
    they hold: the rows, the parameters within them, the personalities
    the door serves and the region table's entries."""
    if not 1 <= header["row_capacity"] <= NxsMap.ROW_CAPACITY_MAX:
        return f"ROW_CAPACITY {header['row_capacity']}, outside 1 to {NxsMap.ROW_CAPACITY_MAX}"
    if header["param_count"] > header["row_capacity"]:
        return f"PARAM_COUNT {header['param_count']} past ROW_CAPACITY {header['row_capacity']}"
    least = 0 if header["door"] == NxsMap.Door.DRIVER else 1
    if not least <= header["personality_count"] <= PERSONALITIES_MAX:
        return f"PERSONALITY_COUNT {header['personality_count']}, outside {least} to {PERSONALITIES_MAX}"
    if header["region_count"] > NxsMap.REGION_TABLE_MAX:
        return f"REGION_COUNT {header['region_count']}, past {NxsMap.REGION_TABLE_MAX}"
    return None


def regions_fact(header: Mapping[str, Any]) -> Optional[str]:
    """Why a header's region table breaks the interface, None when it
    holds: a type listed twice, a base off the 256-byte grid, a region in
    the header or past the map, two regions that overlap, a `CELLS` region
    of another size than 20 × `ROW_CAPACITY` or a `DESCRIPTION` window of
    another than `DESC_PAGE_SIZE`."""
    listed = [r for r in header["regions"] if r["type"] != RegionType.NONE]
    facts = (_twice_fact(listed), *map(_placement_fact, listed), _overlap_fact(listed),
             _sizes_fact(listed, header["row_capacity"]))
    return next((fact for fact in facts if fact is not None), None)


def _twice_fact(listed: Sequence[Mapping[str, int]]) -> Optional[str]:
    """The lowest region type the table lists twice, None when each is once."""
    types = [r["type"] for r in listed]
    twice = sorted({t for t in types if types.count(t) > 1})
    if twice:
        return f"region type {twice[0]} listed twice"
    return None


def _placement_fact(region: Mapping[str, int]) -> Optional[str]:
    """Why one region's place breaks the interface, None when it holds: an
    empty region, a base off the 256-byte grid, in the header or past the map."""
    base, size = region["base"], region["size"]
    if size == 0 or base % REGION_ALIGN or base < NxsMap.MAP_LATCH_SIZE or base + size > NxsMap.MAP_SIZE:
        name = RegionType._NAMES.get(region["type"], f"type {region['type']}")
        return f"{name} at {base:#06x} of {size} bytes, off the grid or outside the map"
    return None


def _overlap_fact(listed: Sequence[Mapping[str, int]]) -> Optional[str]:
    """The first region of the table that overlaps one listed before it,
    named with that one; None when no two overlap."""
    for i, a in enumerate(listed):
        for b in listed[:i]:
            if a["base"] < b["base"] + b["size"] and b["base"] < a["base"] + a["size"]:
                return (f"{RegionType._NAMES.get(a['type'], a['type'])} overlaps "
                        f"{RegionType._NAMES.get(b['type'], b['type'])}")
    return None


def _sizes_fact(listed: Sequence[Mapping[str, int]], row_capacity: int) -> Optional[str]:
    """Why the `CELLS` region or the `DESCRIPTION` window is of another size
    than the interface's, None when each listed one holds."""
    cells = next((r for r in listed if r["type"] == RegionType.CELLS), None)
    if cells is not None and cells["size"] != NxsMap.CELLS_ARRAYS * 4 * row_capacity:
        return f"CELLS of {cells['size']} bytes, and 20 × ROW_CAPACITY is {20 * row_capacity}"
    window = next((r for r in listed if r["type"] == RegionType.DESCRIPTION), None)
    if window is not None and window["size"] != NxsMap.DESC_PAGE_SIZE:
        return f"DESCRIPTION of {window['size']} bytes, and the window is {NxsMap.DESC_PAGE_SIZE}"
    return None


def split_trailers(description: bytes, count: int) -> List[List[Tuple[int, bytes]]]:
    """The `count` trailers of a description, each its `(type, bytes)`
    records. ValueError for a description that does not split into them
    exactly."""
    from nxs.image import parse_trailer, trailer_size

    trailers, at = [], 0
    for i in range(count):
        size = trailer_size(description[at:])
        if size is None or at + size > len(description):
            raise ValueError(f"trailer {i} runs past the {len(description)}-byte description")
        trailers.append(parse_trailer(description[at:at + size]))
        at += size
    if at != len(description):
        raise ValueError(f"{count} trailers take {at} bytes of the {len(description)}-byte description")
    return trailers


def pod_answers(pod) -> bool:
    """Whether a pod answers at its pod door, by `POD_PROBES` probes."""
    return any(pod.probe() for _ in range(POD_PROBES))


def signed(row: Parameter, cell: int) -> int:
    """A u32 cell as the row's value: two's complement for a signed row."""
    return cell - (1 << 32) if row.is_signed and cell & 0x80000000 else cell


def driver_door_serves(addr: int) -> bool:
    """Whether a camera door serves a header byte at `addr`: a cell the
    contract flags for it. Every other header byte reads 0 there."""
    return any(start <= addr < start + width for start, width in MapReg.DRIVER_DOOR_SPANS)


def without_owner(rows: bytes) -> bytes:
    """Served rows as their record holds them: a pod writes the owning
    personality into each row's flags as it serves the row."""
    out = bytearray(rows)
    for at in range(NxsMap.RowField.FLAGS, len(out), NxsMap.ROW_SIZE):
        out[at] &= ~NxsMap.ROW_FLAG_OWNER & 0xFF
    return bytes(out)


def find_row(rows: Sequence[Parameter], row: Union[int, str]) -> Optional[int]:
    """The index of a row: by its standard id for an int, by its name for a
    str. A head names its rows as it likes, so a standard parameter is found by
    its id; a custom row has its name alone."""
    if isinstance(row, str):
        return next((i for i, r in enumerate(rows) if r.name == row), None)
    return next((i for i, r in enumerate(rows) if r.id == int(row)), None)


class Door:
    """One door of the NXS Device Interface at one I²C address on an open
    bus, through the library's door: a 2-byte pointer, one transaction a
    time, since the host sends nothing while the device runs a commit. The
    door reads the header and its region table once (`verify`), the
    description once per `DESCRIPTOR_EPOCH`, and addresses every region
    from the table."""

    def __init__(self, bus: Bus, address: int) -> None:
        self._bus = bus
        self._address = int(address)
        err = ctypes.c_int(0)
        self._handle = _load().nxs_door_open(bus._live(), self._address, ctypes.byref(err))
        if not self._handle:
            raise OSError(err.value, os.strerror(err.value), f"door at {self._address:#04x}")
        self._last_commit_ms = 0
        self._last_run_ms = 0
        self._last_commit_written = True
        self._known: Optional[Dict[str, Any]] = None
        self._name = "door"
        self._kinds: Set[int] = set()
        self._run_ms_by_kind: Dict[int, RunTimes] = {}
        self._description: Optional[bytes] = None
        self._described_at = -1

    @property
    def address(self) -> int:
        return self._address

    @property
    def last_run_ms(self) -> int:
        """`RUN_MS` as the door painted it for the last commit's rows."""
        return self._last_run_ms

    @property
    def last_commit_ms(self) -> int:
        """How long the last commit held the bus, in milliseconds."""
        return self._last_commit_ms

    @property
    def last_commit_written(self) -> bool:
        """Whether the last commit wrote `COMMIT`: False for one a busy engine refused before staging."""
        return self._last_commit_written

    @property
    def run_ms_applied(self) -> Dict[int, RunTimes]:
        """`RUN_MS` by kind across every commit of that kind that ended READY with a row applied."""
        return dict(self._run_ms_by_kind)

    @property
    def kinds_applied(self) -> FrozenSet[int]:
        """The kinds of the commits that ended READY with a row applied."""
        return frozenset(self._kinds)

    def close(self) -> None:
        if self._handle:
            _load().nxs_door_close(self._handle)
            self._handle = 0

    def __enter__(self) -> "Door":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _live(self) -> int:
        return live(self._handle, "the door")

    def _check(self, rc: int, what: str) -> None:
        if rc == 0:
            return
        if self._bus._failure is not None:
            raise self._bus._failure
        raise OSError(-rc, os.strerror(-rc), f"{what} @{self._address:#04x}")

    def _refuse(self, fact: str) -> MapRefused:
        return MapRefused(f"the {self._name} @{self._address:#04x} reads {fact}")

    def probe(self) -> Dict[str, Any]:
        """The header through the library's probe, which checks the
        identity, the release and the region table. It binds the door's
        commits to the epoch it read only on a door no description read
        has bound. MapRefused names a fact that breaks the interface."""
        header = _DoorHeader()
        rc = _load().nxs_door_probe(self._live(), ctypes.byref(header))
        if rc in (-errno.EPROTO, -errno.EBADMSG):
            raw = self.header()
            self._name = "camera door" if raw["door"] == NxsMap.Door.DRIVER else "door"
            if (refused := self.identity_refusal(raw)) is not None:
                raise MapRefused(refused)
            raise self._refuse(header_fact(raw) or regions_fact(raw) or "a header this nxs does not read")
        self._check(rc, "probe")
        self._name = "camera door" if header.door == NxsMap.Door.DRIVER else "door"
        return self.header()

    def identity_refusal(self, head: Mapping[str, Any],
                         strap: Optional[Callable[[], Optional[int]]] = None) -> Optional[str]:
        """Why a door whose header reads `head` is none this tool speaks,
        None when it is one. The camera door of a release 1.2 NXS Pod, as
        the library's layout classifier tells it, is the firmware step's
        refusal where no declaration names the NXS Pod (`firmware_refusal`):
        the door reads no declaration and computes no address. `strap`,
        asked at that door alone, gives the address that camera door
        straps where the caller's port set gives it
        (`pod_source.camera_door_at`); without it the refusal names the
        address this door answers at."""
        from nxs.personality.device_errors import WRONG_DOOR, firmware_refusal

        fact = identity_fact(head["id"], head["release"])
        if fact is None:
            return None
        if self.wrong_door():
            refused = firmware_refusal(WRONG_DOOR, door=strap() if strap else None, reached=self._address)
            return f"{refused.fact}\n  - {refused.step}"
        return str(self._refuse(fact))

    def wrong_door(self) -> bool:
        """Whether the library's layout classifier tells the camera door of
        a release 1.2 NXS Pod at this address. The classifier reads through
        a 1-byte pointer and writes nothing."""
        from nxs.personality._libnxs_abi import _Identity
        from nxs.personality.device_errors import WRONG_DOOR

        lib = _load()
        err = ctypes.c_int(0)
        pod = lib.nxs_device_open_i2c(self._bus._live(), self._address, ctypes.byref(err))
        if not pod:
            return False
        try:
            verdict = lib.nxs_device_read_identity(pod, ctypes.byref(_Identity()))
        finally:
            lib.nxs_device_close(pod)
        return verdict == WRONG_DOOR

    def verify(self) -> Dict[str, Any]:
        """Refuse a door this tool does not speak, once per client: the
        probe's header. MapRefused names the fact."""
        if self._known is None:
            self._known = self.probe()
        return self._known

    def read(self, reg: int, length: int = 1) -> bytes:
        """`length` bytes from `reg`, one transaction."""
        out = (ctypes.c_uint8 * max(1, length))()
        self._check(_load().nxs_door_read(self._live(), int(reg), out, length), f"read {int(reg):#06x}")
        return bytes(out[:length])

    def write(self, reg: int, data: bytes) -> None:
        """`data` from `reg` on, in one transaction."""
        buf = (ctypes.c_uint8 * max(1, len(data)))(*data)
        self._check(_load().nxs_door_write(self._live(), int(reg), buf, len(data)),
                    f"write {int(reg):#06x}")

    def u8(self, reg: int) -> int:
        return self.read(reg, 1)[0]

    def u16(self, reg: int) -> int:
        return int.from_bytes(self.read(reg, 2), "little")

    def state(self) -> int:
        return self.u8(MapReg.STATE)

    def header(self) -> Dict[str, Any]:
        """The header in one latched read (`decode_header`)."""
        return decode_header(self.read(MapReg.MAP_ID, NxsMap.MAP_LATCH_SIZE))

    def region(self, kind: int) -> Optional[Dict[str, int]]:
        """The region table's entry of a type, None for a type the door lists not."""
        return next((r for r in self.verify()["regions"] if r["type"] == int(kind)), None)

    def cell_reg(self, array: str, row: int) -> int:
        """The address of row `row`'s cell in `array`, one of `CELL_ARRAYS`."""
        known = self.verify()
        cells = self.region(RegionType.CELLS)
        return cells["base"] + 4 * (known["row_capacity"] * CELL_ARRAYS.index(array) + int(row))

    def description(self) -> bytes:
        """The description, `DESC_SIZE` bytes through the window, read
        again only when `DESCRIPTOR_EPOCH` moved. A read again takes the
        header of its epoch too, so `PERSONALITY_COUNT` splits the bytes it
        came with. MapStale when the epoch moves under every one of three
        reads."""
        self.verify()
        epoch = self.u8(MapReg.DESCRIPTOR_EPOCH)
        if self._description is not None and epoch == self._described_at:
            return self._description
        self._known, self._description = self.read_description()
        self._described_at = self._known["epoch"]
        return self._description

    def read_description(self) -> Tuple[Dict[str, Any], bytes]:
        """The header and the description it frames, read through the
        window by the library and never served from the cache. MapStale
        when the epoch moves under every one of three reads."""
        for _ in range(3):
            # The header before the read and the epoch after it frame the
            # library's read: equal epochs say the bytes are that header's.
            known = self.probe()
            size = known["desc_size"]
            out = (ctypes.c_uint8 * max(1, size))()
            length = ctypes.c_size_t(0)
            rc = _load().nxs_door_description(self._live(), out, size, ctypes.byref(length))
            if rc in (-errno.ESTALE, -errno.ENOSPC):
                continue
            self._check(rc, "description")
            if self.u8(MapReg.DESCRIPTOR_EPOCH) != known["epoch"]:
                continue
            return known, bytes(out[:length.value])
        raise MapStale(f"the {self._name} @{self._address:#04x} changed its description under "
                       f"three reads")

    def trailers(self) -> List[List[Tuple[int, bytes]]]:
        """The description's trailers, one per personality in order, each
        its `(type, bytes)` records. MapRefused for a description that does
        not split into `PERSONALITY_COUNT` trailers."""
        try:
            return split_trailers(self.description(), self.verify()["personality_count"])
        except ValueError as exc:
            raise self._refuse(f"a description that does not read: {exc}") from None

    def raw_rows(self) -> bytes:
        """The `PARAMS` records of every trailer, back to back, as served."""
        from nxs.records.fields import PARAMS

        return b"".join(bytes(p) for records in self.trailers() for t, p in records if int(t) == PARAMS)

    def rows(self) -> List[Parameter]:
        """The rows the door serves in index order, each list row's values
        from its ROW_VALUES record."""
        from nxs.personality.records import param_rows

        return [row for records in self.trailers() for row in param_rows(records)]

    def owners(self) -> List[int]:
        """The owning personality of each served row, its trailer's index."""
        raw = self.raw_rows()
        flags = NxsMap.RowField.FLAGS
        return [raw[i + flags] >> OWNER_SHIFT for i in range(0, len(raw), NxsMap.ROW_SIZE)]

    def cells(self, rows: Sequence[Parameter]) -> List[Dict[str, int]]:
        """`live`, `min`, `max` and `step` of each row in `rows`, a signed row's
        values in two's complement decoded."""
        n = len(rows)
        if n == 0:
            return []
        arrays = {name: self.read(self.cell_reg(name, 0), 4 * n) for name in CELL_ARRAYS[:4]}
        return [{name: signed(row, _CELL.unpack_from(raw, 4 * i)[0]) if name != "step"
                 else _CELL.unpack_from(raw, 4 * i)[0] for name, raw in arrays.items()}
                for i, row in enumerate(rows)]

    def mode_table(self) -> List[Dict[str, Any]]:
        """The camera personality's modes from its `CAMERA_MAP` record, none
        without one: each mode's `bit_depth` the sample depth of its data
        type code, None for a code the `Csi2DataType` table does not name."""
        from nxs.personality.records import camera_map_mode_rows
        from nxs.records.fields import mode_entries

        raw = next((camera_map_mode_rows(records) for records in self.trailers()
                    if camera_map_mode_rows(records)), b"")
        return [{"width": m["width"], "height": m["height"], "bit_depth": m["bit_depth"],
                 "pixel_bits": m["pixel_bits"], "lanes": m["lanes"], "rate_mbps": m["rate_mbps"],
                 "data_type": m["data_type"], "flags": m["flags"], "fps_max_milli": m["max_fps_milli"],
                 "value": m["value"], "pixel_phase": m["phase"]} for m in mode_entries(raw)]

    def commit(self, staged: Mapping[int, int], kind: int) -> Tuple[int, int]:
        """One commit as the manual's six steps run it, by the library:
        `STATE`, `RUN_MS` and the epoch read, a commit in flight waited out
        once for the bound left `RUN_MS` reads while BUSY, the `STAGED`
        cells written, adjacent rows in one transaction, `RUN_MS` read,
        `COMMIT` 1 written, the bus silent for `RUN_MS`, then `STATE` read
        once. `staged` maps a row index to its value in the row's unit, and
        `kind` is the kind every staged row shares, kept for the check's
        bookkeeping. Returns `(state, error)` where the commit ended. BUSY
        is an engine still BUSY past `RUN_MS`, or one BUSY at the first
        read with no commit of this host in flight, where
        `last_commit_written` reads False. MapInert for an INERT door,
        MapStale for an epoch that moved since the door read it, MapRefused
        for a commit the door never took, a `STATE` outside the four, or a
        commit the host's kernel door driver refused (its line and step)."""
        self.verify()
        params = (_Param * max(1, len(staged)))()
        for i, (index, value) in enumerate(staged.items()):
            params[i].index = int(index)
            params[i].value = int(value) & 0xFFFFFFFF
        end = _CommitEnd()
        rc = _load().nxs_door_commit(self._live(), params, len(staged), ctypes.byref(end))
        self._last_commit_ms = int(end.held_ms)
        self._last_run_ms = int(end.run_ms)
        # The library zeroes `end` for a commit that wrote no COMMIT, so a
        # BUSY one that did reads BUSY there.
        self._last_commit_written = rc != -errno.EBUSY or int(end.state) == MapState.BUSY
        if rc == -errno.EBUSY:
            return MapState.BUSY, 0
        self._refuse_commit(rc, end)
        if staged and end.state == MapState.READY:
            self._note_run_ms(int(kind), int(end.run_ms))
        return int(end.state), int(end.error)

    def _refuse_commit(self, rc: int, end: _CommitEnd) -> None:
        """Raise what a commit's answer `rc` refuses with, every answer but
        0 and BUSY: the door's refusal, the kernel door driver's, or the
        bus's error."""
        door = f"the {self._name} @{self._address:#04x}"
        if rc == -errno.ENODATA:
            raise MapInert(f"{door} is INERT: no run has configured its hardware")
        if rc == -errno.ESTALE:
            # The library refuses every commit until the description reads
            # again: the cache goes, so the next description() reads it.
            self._known = None
            self._description = None
            raise MapStale(f"{door} moved its DESCRIPTOR_EPOCH since its rows were read")
        if rc == -errno.EPROTO:
            raise MapRefused(f"{door} ended {MapState._NAMES.get(int(end.state))} with its count where it "
                             f"stood: it never took the commit")
        if rc == -errno.EBADMSG:
            raise MapRefused(f"{door} answered a STATE outside the four")
        refused = driver_refusal(rc, door)
        if refused is not None:
            raise MapRefused(refused)
        self._check(rc, "commit")

    def _note_run_ms(self, kind: int, painted: int) -> None:
        """Count a kind a commit ran READY and the `RUN_MS` it painted."""
        self._kinds.add(kind)
        seen = self._run_ms_by_kind.get(kind)
        self._run_ms_by_kind[kind] = (RunTimes(painted, painted, painted) if seen is None else
                                      RunTimes(min(seen.least, painted), max(seen.most, painted), painted))

    def discard(self) -> None:
        """`COMMIT` 2: the staged set cleared, nothing else changed."""
        self._check(_load().nxs_door_discard(self._live()), "discard")

    def served(self, pid: int) -> Optional[int]:
        """The `LIVE` cell of the first row of standard id `pid`, None for a
        door that serves none: the mode in effect, the stream state, the
        part of a camera's sensor."""
        try:
            return self.live(pid)[0]
        except LookupError:
            return None

    def live(self, row: Union[int, str]) -> Tuple[int, Parameter]:
        """The value a row reads in effect and the row: by its standard id
        for an int, by its name for a str. LookupError for a row the door
        does not serve."""
        rows = self.rows()
        index = find_row(rows, row)
        if index is None:
            raise LookupError(f"no row {row} at the {self._name} @{self._address:#04x}")
        return self.cells(rows[:index + 1])[index]["live"], rows[index]


def driver_refusal(rc: int, door: str) -> Optional[str]:
    """The line of a commit at `door` that the host's kernel door driver
    refused with `rc`, then its step; None for any other answer."""
    said = _DRIVER_REFUSALS.get(-rc)
    if said is None:
        return None
    line, step = said
    return line.format(door=door) + (f"\n  - {step}" if step else "")
