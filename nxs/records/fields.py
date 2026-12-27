"""The trailer's shared vocabulary: the record ids, the struct layouts, and the primitives every record is written and read through."""

from __future__ import annotations

import struct
import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap, NxsDriverImage, Personality
from nxs.ints import parse_int

TrailerRecord = NxsDriverImage.TrailerRecord
MAX_TRAILER_SIZE = NxsDriverImage.MAX_TRAILER_SIZE
#: The record types no compiler writes and every decoder skips (SHIPPED,
#: the shipped points); their numbers stay reserved.
RETIRED_RECORDS = frozenset(TrailerRecord.RETIRED)

IDENTITY = TrailerRecord.IDENTITY
PROGRAM = TrailerRecord.PROGRAM
TRIGGERS = TrailerRecord.TRIGGERS
CAMERA_MAP = TrailerRecord.CAMERA_MAP
PARAMS = TrailerRecord.PARAMS
ROW_VALUES = TrailerRecord.ROW_VALUES
OUTPUTS = TrailerRecord.OUTPUTS
PORTS = TrailerRecord.PORTS
PRESENTATION = TrailerRecord.PRESENTATION
MODEL = TrailerRecord.MODEL

#: The enum parameters a cam personality dispatches on, by the name its
#: behaviour class declares them under; the wire carries their indices.
MODE_PARAM = "mode"
TRIGGER_PARAM = "trigger"
#: The trigger preset every head has, the `TriggerCode` registry's FREERUN:
#: no trigger, the sensor runs at its frame period.
FREERUN = Personality.TriggerCode._NAMES[Personality.TriggerCode.FREERUN].lower()
#: The run parameters a cam personality stages in physical units and
#: the values it records for the host, by name: the line period and the
#: frame period a run starts the sensor at, the frame length in lines it
#: achieved, and the action a run performs.
ACTION_PARAM = "action"
LINE_TIME_PARAM = "line_time"          # ns
FRAME_PERIOD_PARAM = "frame_period"    # ns
FRAME_LENGTH_PARAM = "frame_length"    # lines, what the run achieved
#: The run value a cam personality's run stores what its head adds to a trigger pulse's low time in,
#: at the mode and the line it ran: the camera's read-only `TRIGGER_OFFSET_NS` row names it.
TRIGGER_OFFSET_PARAM = "trigger_offset"  # ns
#: The run parameters the camera map stages for an apply, written under the group hold with
#: the staged frame length; the gain is in the capture stack's unit, `GAIN_FACTOR` units per decibel.
EXPOSURE_PARAM = "exposure"            # lines
GAIN_PARAM = "gain"                    # the capture stack's gain unit
#: The run parameter a pod stages for a configure from the part its probe read, a `SensorPart`
#: value (COLOUR or MONO): the program selects the part's settings by it, and keeps its default
#: while the part reads UNKNOWN.
PART_PARAM = "part"
#: The `SensorPart` code of each part a facts file names: a probe's decode word, and the value
#: the pod stages into `PART_PARAM`.
PARTS: Dict[str, int] = {"color": int(Personality.SensorPart.COLOUR), "mono": int(Personality.SensorPart.MONO)}
#: What a run does by its name, `CamAction` (constants/personality.yaml): the whole program, a
#: standby, a start from standby, the timing program under standby, the apply under the group
#: hold, or the trigger conversion.
ACTIONS: Dict[str, int] = {name.lower(): code for code, name in Personality.CamAction._NAMES.items()}

#: The kernel control vocabulary: every row a law family emits, by wire
#: id. The table the kernel driver interprets is fixed to this set; the
#: family names the register each row's register takes in decoded facts
#: (`FamilyRecords.decode_facts`).
CONTROL_IDS: Dict[str, int] = {
    "group-hold": 1, "gain": 2, "exposure": 3, "frame-length": 4,
    "line-length": 5, "standby": 6, "start": 7, "trigger": 8, "vint-en": 9,
    "sync-sel": 10, "test-pattern": 11, "black-level": 12,
}
_CONTROL_NAMES = {v: k for k, v in CONTROL_IDS.items()}
#: The register a decoded facts file polls for the alive check when the
#: identity register is not it and the family names none.
_ALIVE_REGISTER = "ALIVE"

PIXEL_PHASES = ("rggb", "grbg", "gbrg", "bggr")
_SYNC_ROLES = ("master", "slave")

#: The payload cap a record's names inherit from their length fields.
MAX_NAME = 32
_NONE_U16 = 0xFFFF
_NONE_U8 = 0xFF

_MODE_FLAG_DEFAULT = 0x01
_MODE_FLAG_TRIGGERABLE = 0x02
#: Bit 0x04 of a mode's flags is reserved: an earlier format named the serializer CSI block's writer there.
_PROGRAM_FLAGS = ("timing_start", "trigger_switch", "fast_trigger",
                  "sync_switch", "restart", "start", "stop_ms", "hmax_live")
#: A MODES row's timing slots, in presence-bit order, by the struct format
#: of each ("s" is a length-prefixed string, "q" a x1000 fixed-point number,
#: "c" a num/den pair). The family names the facts key each slot carries
#: (`FamilyRecords.mode_timing`); a decoder reads every slot an image sets
#: past, so a row's name and trigger input follow whatever family wrote it.
_TIMING_SLOTS = ("H", "I", "I", "I", "I", "I", "c", "I", "H", "q", "s", "B")


def layout_struct(size: int, fields: Sequence[Tuple[int, str]]) -> struct.Struct:
    """A little-endian record of `size` bytes whose fields sit at the offsets
    a layout enum of constants/nxs_map.yaml names, each (offset, struct
    code) in offset order. The bytes between fields and past the last are
    padding, so a codec packs and unpacks the fields where the map file puts
    them. ValueError for a field before the end of the one ahead of it, or a
    record past `size`."""
    fmt, end = "<", 0
    for offset, code in fields:
        if offset < end:
            raise ValueError(f"a field at {offset} overlaps the field ending at {end}")
        fmt += "x" * (offset - end) + code
        end = offset + struct.calcsize("<" + code)
    if end > size:
        raise ValueError(f"fields end at {end}, past the record's {size} bytes")

    return struct.Struct(fmt + "x" * (size - end))


_MODES_HEAD = struct.Struct("<BB")
_MODE_HEAD = struct.Struct("<BHHBBHBBBBH")
_TRIGGERS_HEAD = struct.Struct("<BB")
_CONTROL_ROW = struct.Struct("<BHBBBIIII")
#: The LAWS record's head: the id of the family that writes the record. The
#: family's own payload follows it to the record's end (`FamilyRecords`).
_LAWS_HEAD = struct.Struct("<B")
_CAPTURE_HEAD = struct.Struct("<IIBIiiIiHHIIIIIIIB")
#: A capture row: width u16, height u16, bit depth u8, pixel phase u8, line
#: length u32, max fps x1000 u32, min exposure us u32, embedded-data lines
#: u8. A trailer written before the last field carried 15-byte rows; the
#: decoder takes the row size from the record's length.
_CAPTURE_ENTRY = struct.Struct("<HHBBIIIB")
_CAPTURE_ENTRY_V1 = struct.Struct("<HHBBIII")
#: The CAMERA_MAP record, the camera law a pod converts its PARAMS rows
#: with: mode count u8, gain factor u16 (capture units per decibel), the
#: run-value indices in `_CAMERA_MAP_PARAM_NAMES` order (0xFF absent), the
#: law head (gain min / max / step in capture units u16, frame length max
#: u32, exposure min u32, exposure margin u16, in lines), one law row per
#: pod mode (line time ns u32, frame length floor u32), then one
#: `ModeEntry` row per pod mode (width u16, height u16, a reserved u8 0,
#: lanes u8, rate u16, the CSI-2 data type code u8, flags u8, max fps
#: x1000 u32, mode value u8, pixel phase u8: the `PIXEL_PHASES` index, 0xFF
#: none), then
#: the three bounds (`_CAMERA_MAP_BOUND`).
_CAMERA_MAP_HEAD = struct.Struct("<BH")
_CAMERA_MAP_PARAMS = struct.Struct("<12B")
_CAMERA_MAP_LAW = struct.Struct("<HHHIIH")
_CAMERA_MAP_LAW_MODE = struct.Struct("<II")
_CAMERA_MAP_MODE = struct.Struct("<HHBBHBBIBB")
#: The bounds that close a CAMERA_MAP record: the longest a run of each
#: commit kind takes, `ParamKind` order (APPLY, RUN, GATE), u16 ms
#: each. The pod paints each plus its own lateness at both doors, and ends a
#: run that reaches its bound; a record without them takes the pod's default
#: bounds, `CameraLaw::DEFAULT_BOUND_MS`.
_CAMERA_MAP_BOUND = struct.Struct("<HHH")
#: The part probe that closes a CAMERA_MAP record after the bounds: a code
#: count u8, 0 for a personality with no probe, and nothing more then. A
#: probe goes on with the register it reads (addr u16, width u8, order u8,
#: mask u32), the register that wakes the head for the read (addr u16,
#: 0xFFFF none, width u8, order u8, the value written before the read u32,
#: the one written after it u32, the settle after each write in ms u16),
#: then per code its value u32 and its `SensorPart` u8. The pod reads the
#: part at boot and in the first configure, and serves it in the `PART` row.
_CAMERA_MAP_PART_COUNT = struct.Struct("<B")
_CAMERA_MAP_PART_REG = struct.Struct("<HBBI")
_CAMERA_MAP_PART_WAKE = struct.Struct("<HBBIIH")
_CAMERA_MAP_PART_CODE = struct.Struct("<IB")
_MODE_ENTRY_FIELDS = ("width", "height", "reserved", "lanes", "rate_mbps", "data_type", "flags",
                      "max_fps_milli", "value", "phase")


def mode_entry(width: int, height: int, lanes: int, rate_mbps: int, data_type: int, flags: int, max_fps_milli: int,
               value: int, phase: int) -> bytes:
    """One `ModeEntry` row of a CAMERA_MAP record, its reserved byte 0: the row `mode_entries` decodes."""
    return _CAMERA_MAP_MODE.pack(width, height, 0, lanes, rate_mbps, data_type, flags, max_fps_milli, value, phase)


def mode_entries(rows: bytes) -> List[Dict[str, Any]]:
    """The `ModeEntry` rows of a CAMERA_MAP record decoded, one dict per
    mode in the record's order: `width`, `height`, `lanes`, `rate_mbps`,
    `data_type` (the CSI-2 code), `flags`, `max_fps_milli`, `value`,
    `phase`, and the code's `bit_depth` (its sample bits) and `pixel_bits`
    (`Csi2DataType`), None for a code the table does not name. The reserved
    byte is read past. Every reader of a served mode row decodes it here."""
    size = _CAMERA_MAP_MODE.size
    entries = []
    for at in range(0, len(rows) - len(rows) % size, size):
        entry = dict(zip(_MODE_ENTRY_FIELDS, _CAMERA_MAP_MODE.unpack_from(rows, at)))
        del entry["reserved"]
        entry["bit_depth"] = sample_bits(entry["data_type"])
        entry["pixel_bits"] = pixel_bits(entry["data_type"])
        entries.append(entry)
    return entries
_CAMERA_MAP_PARAM_NAMES = (ACTION_PARAM, EXPOSURE_PARAM, FRAME_LENGTH_PARAM, GAIN_PARAM,
                           TRIGGER_PARAM, "test_pattern", LINE_TIME_PARAM, MODE_PARAM,
                           FRAME_PERIOD_PARAM, "black_level", "flips", PART_PARAM)
assert _CAMERA_MAP_PARAMS.size == len(_CAMERA_MAP_PARAM_NAMES)
assert _CAMERA_MAP_MODE.size == NxsMap.MODE_ENTRY_SIZE
_CAPTURE_FLAG_CLOCK_NONCONTINUOUS = 0x01
_PROGRAM_HEAD = struct.Struct("<BHHHBB")
_PROGRAM_REPAIR = struct.Struct("<HBBI")
_PROGRAM_TAIL = struct.Struct("<HHHHHHHHHHHHHHHH")
#: The AD-depth block that may follow the tail: the register the family
#: writes it to (addr u16, width u8, order u8), the chromacity u8, the
#: clock the init table is set for u32, the code count u8, then (bit depth
#: u8, code u8) per output depth. Its presence is the record's length.
_PROGRAM_ADBIT = struct.Struct("<HBBBIB")
_PROGRAM_ADBIT_CODE = struct.Struct("<BB")
#: The black-level block that may follow the AD-depth block: the register
#: the family writes it to (addr u16, width u8, order u8), the value count
#: u8, then (bit depth u8, value u32) per output depth. Its presence is the
#: record's length too.
_PROGRAM_BLKLEVEL = struct.Struct("<HBBB")
_PROGRAM_BLKLEVEL_VALUE = struct.Struct("<BI")
_CHROMACITIES = ("color", "mono")


class ContractError(ValueError):
    """Base error for contract violations between layers."""


class RecordError(ContractError):
    """A facts file fact the trailer cannot carry, or a trailer this codec
    cannot read; the message names which."""


def to_int(value: Any) -> int:
    """A facts file integer as the schema admits it: an integer as is, a
    string by the shared spelling rule (`0x1010`, `4112`, `010`)."""
    if isinstance(value, bool):
        raise ContractError(f"expected an integer, got {value!r}")
    if isinstance(value, int):
        return value
    return parse_int(value)

def data_type_code(name: str) -> int:
    """The CSI-2 data type code a mode row carries for the data type
    `name` (`Csi2DataType`); RecordError for a name the table does not hold."""
    codes = {text: code for code, text in NxsMap.Csi2DataType._NAMES.items()}
    if name not in codes:
        *first, last = codes
        raise RecordError(f"data type {name}: a mode row carries {', '.join(first)} or {last}")
    return codes[name]

def data_type_name(code: int) -> str:
    """The data type a mode row's CSI-2 code names, the code in hex
    (`0x30`) for one the `Csi2DataType` table does not name."""
    return NxsMap.Csi2DataType._NAMES.get(code, f"0x{code:02X}")

def sample_bits(code: int) -> Optional[int]:
    """The bits of one sample of the CSI-2 data type `code`, a mode's
    depth; None for a code the `Csi2DataType` table does not name."""
    return NxsMap.Csi2DataType.SAMPLE_BITS.get(code)

def pixel_bits(code: int) -> Optional[int]:
    """The bits one pixel of the CSI-2 data type `code` takes on the wire,
    what a lane rate divides by; None for a code the table does not name."""
    return NxsMap.Csi2DataType.PIXEL_BITS.get(code)

def depth_of(code: int, what: str) -> int:
    """The sample depth of the CSI-2 data type `code`, for a reader that
    needs it; RecordError naming `what` and the code for a code the
    `Csi2DataType` table does not name."""
    depth = sample_bits(code)
    if depth is None:
        raise RecordError(f"{what}: data type 0x{code:02X} names no sample depth "
                          f"(the Csi2DataType table does not name it)")
    return depth

def mode_cells(rows: bytes, rate_mbps: int, lanes: int, where: str) -> List[Tuple[int, int, int, int, int, int]]:
    """A passive node's `aliensense,modes` cells, one tuple per mode of the head mode table `rows` in its order.

    Each tuple is the width, the height, the bit depth, the pixel phase (the
    camera map's code, 0xff for none), `rate_mbps` and `lanes`. RecordError
    names `where` and the mode's value for a data type code the
    `Csi2DataType` table does not name."""
    return [(m["width"], m["height"], depth_of(m["data_type"], f"{where} mode {m['value']}"), m["phase"],
             rate_mbps, lanes) for m in mode_entries(rows)]

def mode_data_type(name: str, mode: str, bit_depth: Any) -> int:
    """The CSI-2 code a mode row carries for mode `mode`, which streams the
    data type `name` at the facts' `bit_depth`. RecordError for a name the
    table does not hold, or a depth that is not the code's sample depth."""
    code = data_type_code(name)
    depth = sample_bits(code)
    if int(bit_depth) != depth:
        raise RecordError(f"{mode}: bit_depth {int(bit_depth)} is not the sample depth of "
                          f"{name}, {depth} bits")
    return code

def trailer_crc(data: bytes) -> int:
    """The CRC-32 of a trailer's bytes: what a cache compares to know
    whether the pod's personality changed."""
    return zlib.crc32(bytes(data)) & 0xFFFFFFFF

def _u(value: Any, bits: int, what: str) -> int:
    v = int(value)
    if not 0 <= v < (1 << bits):
        raise RecordError(f"{what}: {v} does not fit {bits} bits")
    return v

def _u_none(value: Any, bits: int, what: str) -> int:
    """A graph row's field of `bits` bits that may name none: `GRAPH_NONE` for
    None, and RecordError for a value that is that byte."""
    if value is None:
        return NxsMap.GRAPH_NONE
    out = _u(value, bits, what)
    if out == NxsMap.GRAPH_NONE:
        raise RecordError(f"{what}: {NxsMap.GRAPH_NONE} stands for none")
    return out

def _row_name(value: Any, size: int, what: str, allow_empty: bool = False) -> bytes:
    """A name for a NUL-padded field of `size` bytes that keeps its last byte
    NUL: ASCII with no NUL of its own, 1 to `size - 1` characters, or none
    with `allow_empty`. A reader ends the name at its first NUL."""
    try:
        raw = str(value).encode("ascii")
    except UnicodeEncodeError:
        raise RecordError(f"{what}: {value!r} is not ASCII") from None
    if b"\0" in raw:
        raise RecordError(f"{what}: {value!r} carries a NUL")
    if (not raw and not allow_empty) or len(raw) >= size:
        raise RecordError(f"{what}: {value!r} takes 1 to {size - 1} characters")
    return raw

def _field_name(raw: bytes, what: str) -> str:
    """The name a NUL-padded field `raw` holds: its bytes to the first NUL, as the kernel's parse reads it
    (`copy_name`), the whole field where it holds none. RecordError for a byte of the name past ASCII."""
    try:
        return bytes(raw).split(b"\0", 1)[0].decode("ascii")
    except UnicodeDecodeError:
        raise RecordError(f"{what} carries a byte past ASCII") from None

def _printable(text: Any, what: str, limit: Optional[int] = None) -> bytes:
    """Text a host prints as it is: printable ASCII, `limit` characters at
    most where a field bounds it."""
    try:
        raw = str(text).encode("ascii")
    except UnicodeEncodeError:
        raise RecordError(f"{what}: {text!r} carries a character past ASCII") from None
    if any(c < 0x20 or c > 0x7E for c in raw):
        raise RecordError(f"{what}: {text!r} is not printable ASCII")
    if limit is not None and len(raw) > limit:
        raise RecordError(f"{what}: {text!r} is longer than {limit} characters")
    return raw

def _check_list(names: Sequence[str], limit: int, what: str, counted: str, twice: str) -> None:
    """Refuse more than `limit` rows, `<what>: <count> <counted> <limit> at
    most`, and a name given twice, `<what>: <the names> <twice>`."""
    if len(names) > limit:
        raise RecordError(f"{what}: {len(names)} {counted} {limit} at most")
    doubled = sorted({name for name in names if names.count(name) > 1})
    if doubled:
        raise RecordError(f"{what}: {', '.join(doubled)} {twice}")

def _check_graph_count(count: int, most: int, counted: str, what: str) -> None:
    """Refuse more than `most` rows of a graph record, `<what>: <count> <counted>, a graph carries <most> at
    most`, on write and in the graph records' reader (`nxs.records.graph`), as the kernel's parse does."""
    if count > most:
        raise RecordError(f"{what}: {count} {counted}, a graph carries {most} at most")

def _text(value: str, limit: int, what: str) -> bytes:
    raw = str(value).encode("ascii", errors="strict")
    if len(raw) > limit:
        raise RecordError(f"{what}: {value!r} is longer than {limit} characters")
    return struct.pack("<B", len(raw)) + raw

def _read_text(data: bytes, pos: int) -> Tuple[str, int]:
    if pos >= len(data):
        raise RecordError("trailer record truncated before a string")
    n = data[pos]
    end = pos + 1 + n
    if end > len(data):
        raise RecordError("trailer record truncated inside a string")
    return data[pos + 1:end].decode("ascii"), end

def _unpack(fmt: str, data: bytes, pos: int, what: str) -> Tuple[Any, int]:
    """One little-endian value of struct format `fmt` at `pos`."""
    st = struct.Struct("<" + fmt)
    if pos + st.size > len(data):
        raise RecordError(f"{what} record truncated")
    return st.unpack_from(data, pos)[0], pos + st.size

def _fixed(value: Any, what: str) -> int:
    """A number as x1000 fixed point."""
    return _u(round(float(value) * 1000), 32, what)

def _number(fixed: int):
    """A x1000 fixed-point value back to the number the yaml carried: an
    integer when it was one."""
    return fixed // 1000 if fixed % 1000 == 0 else fixed / 1000

def _table(entries, what: str) -> bytes:
    """A small table by name: count u8, then len u8 + name and value u16."""
    items = list(entries)
    buf = bytearray(struct.pack("<B", _u(len(items), 8, f"{what} entries")))
    for name, value in items:
        buf += _text(str(name), MAX_NAME, f"{what} key")
        buf += struct.pack("<H", _u(value, 16, f"{what} {name}"))
    return bytes(buf)

def _read_table(data: bytes, pos: int, what: str) -> Tuple[Dict[str, int], int]:
    if pos >= len(data):
        raise RecordError(f"{what} record truncated")
    count = data[pos]
    pos += 1
    table: Dict[str, int] = {}
    for _ in range(count):
        name, pos = _read_text(data, pos)
        table[name], pos = _unpack("H", data, pos, what)
    return table, pos

def _register_spec(cam, name: str) -> Tuple[int, int, int]:
    spec = cam.registers[name]
    order = 1 if str(spec.get("order", "le")) == "be" else 0
    return to_int(spec["addr"]), int(spec.get("width", 1)), order

def _register(addr: int, width: int, order: int) -> Dict[str, Any]:
    spec: Dict[str, Any] = {"addr": int(addr), "width": int(width)}
    if order:
        spec["order"] = "be"
    return spec

def control_register(control: str) -> str:
    """The name a decoded facts file gives a control row's register when
    the row's family names none of its own: the control's, `frame-length`
    as `FRAME_LENGTH`."""
    return control.replace("-", "_").upper()

def encode_presence(fields, values: Dict[str, Any], what: str) -> bytes:
    """A presence mask u16 and the fields `values` states, of `fields`, a
    `(key, bit, format)` row each in bit order: "q" a x1000 fixed-point
    number, else an unsigned struct format ("B", "H", "I"). A family's
    LAWS payload of plain numbers is this."""
    present, body = 0, bytearray()
    for key, bit, fmt in fields:
        value = values.get(key)
        if value is None:
            continue
        present |= 1 << bit
        if fmt == "q":
            body += struct.pack("<I", _fixed(value, f"{what} {key}"))
        else:
            body += struct.pack("<" + fmt, _u(value, {"B": 8, "H": 16, "I": 32}[fmt], f"{what} {key}"))
    return struct.pack("<H", present) + bytes(body)

def decode_presence(fields, payload: bytes, what: str) -> Dict[str, Any]:
    """The values `encode_presence` carried. The read stops at the first
    bit set that `fields` does not name, whose size it does not know, so a
    field appended behind the known bits reaches an older tool as bytes
    it ignores."""
    present, pos = _unpack("H", payload, 0, what)
    known = {bit: (key, fmt) for key, bit, fmt in fields}
    values: Dict[str, Any] = {}
    for bit in range(16):
        if not present & (1 << bit):
            continue
        if bit not in known:
            break
        key, fmt = known[bit]
        if fmt == "q":
            fixed, pos = _unpack("I", payload, pos, what)
            values[key] = _number(fixed)
        else:
            values[key], pos = _unpack(fmt, payload, pos, what)
    return values
