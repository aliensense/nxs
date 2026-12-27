"""The NXS image container: the header, the program section as bytes, the trailer records and the
body. Layout: 16-byte header (magic, major, minor, model, flags, name_len, num_params, num_outputs,
probe_len: where configure begins, probe_strength: what a passed probe proves, 2 reserved
bytes that read 0), name, bytecode section (plain, or nonce + ciphertext when sealed),
probe block, parameters, output fields, bus_config trailer, descriptor trailer. A function, a neural
or a calibration image then carries zeros up to the next multiple of `BODY_ALIGN` and its body to the
file's end, which its `BODY` record measures. Integers little-endian."""

import dataclasses
import struct
import zlib
from typing import Any, List, Optional, Tuple

from nxs._generated_constants import NxsMap, NxsDriverImage
from nxs.image_model import FIELD_TYPES, CompiledDriver, CompileError

ExecutionModel = NxsDriverImage.ExecutionModel
TrailerRecord = NxsDriverImage.TrailerRecord
ProbeStrength = NxsDriverImage.ProbeStrength

NXS_MAGIC = b"NXS\x00"
NXS_MAJOR = NxsDriverImage.NXS_MAJOR
NXS_MINOR = NxsDriverImage.NXS_MINOR
NXS_MINOR_FIRST = NxsDriverImage.NXS_MINOR_FIRST

_HEADER = struct.Struct("<4sBBBBBBBHB2s")
HEADER_SIZE = _HEADER.size
#: The 9-byte header of format 1.0, with no kind, flags or probe length. It and the 13-byte one of 1.1
#: and 1.2 lie below `NXS_MINOR_FIRST`: refused as another major's, read only to name the rebuild.
V1_0_HEADER_SIZE = 9

IMAGE_FLAG_SEALED = NxsDriverImage.IMAGE_FLAG_SEALED
IMAGE_FLAG_AUTO = NxsDriverImage.IMAGE_FLAG_AUTO
IMAGE_FLAG_KEY_CHECK = NxsDriverImage.IMAGE_FLAG_KEY_CHECK
KEY_CHECK_MINOR = NxsDriverImage.KEY_CHECK_MINOR
SEAL_NONCE_SIZE = NxsDriverImage.SEAL_NONCE_SIZE
SEAL_CHECK_SIZE = NxsDriverImage.SEAL_CHECK_SIZE
MAX_TRAILER_SIZE = NxsDriverImage.MAX_TRAILER_SIZE
_TRAILER_RECORD_HEADER = struct.Struct("<BH")

#: The execution model's name, as the tool prints it.
MODEL_NAMES = {ExecutionModel.LOOP: 'loop', ExecutionModel.ENTRIES: 'entries', ExecutionModel.SCHEDULE: 'schedule',
               ExecutionModel.FUNCTION: 'function', ExecutionModel.NEURAL: 'neural',
               ExecutionModel.CALIBRATION: 'calibration'}
#: The models whose image carries a body after its trailer, and the most bytes each whole image takes.
BODY_CAPS = {ExecutionModel.FUNCTION: NxsDriverImage.MAX_FUNCTION_IMAGE_SIZE,
             ExecutionModel.NEURAL: NxsDriverImage.MAX_NEURAL_IMAGE_SIZE,
             ExecutionModel.CALIBRATION: NxsDriverImage.MAX_CALIBRATION_IMAGE_SIZE}
BODY_ALIGN = NxsDriverImage.BODY_ALIGN
#: The `BODY` record: the body's length, then its CRC-32 (`BodyField`).
_BODY_RECORD = struct.Struct("<II")
assert _BODY_RECORD.size == NxsMap.BODY_RECORD_SIZE
CALIBRATION_BODY_SIZE = NxsMap.CALIBRATION_BODY_SIZE

#: The hint every format refusal carries; a caller that knows the personality puts its name in.
REBUILD_HINT = "rebuild it: nxs <nxs-pod> run upload <name>"

# Field type codes: the firmware forwards them verbatim, so every decoder maps through FIELD_TYPE_NAMES.
FIELD_TYPE_NAMES = dict(enumerate(FIELD_TYPES))

MAX_BUS_PROFILES = NxsDriverImage.MAX_BUS_PROFILES
MAX_OUTPUTS = NxsDriverImage.MAX_OUTPUTS
MAX_PARAMS = NxsDriverImage.MAX_PARAMS
MAX_PARAM_VALUES = NxsDriverImage.MAX_PARAM_VALUES
MAX_PATCH_SITES = NxsDriverImage.MAX_PATCH_SITES
VM_MAX_PROGRAM_SIZE = NxsDriverImage.VM_MAX_PROGRAM_SIZE
VM_HOST_PROGRAM_SIZE = NxsDriverImage.VM_HOST_PROGRAM_SIZE
MAX_DRIVER_IMAGE_SIZE = NxsDriverImage.MAX_DRIVER_IMAGE_SIZE
MAX_SCHEDULE_IMAGE_SIZE = NxsDriverImage.MAX_SCHEDULE_IMAGE_SIZE
#: A LOOP or an ENTRIES image keeps its trailer within `MAX_TRAILER_SIZE` by its own cap: `admit` holds it.
assert MAX_DRIVER_IMAGE_SIZE <= MAX_TRAILER_SIZE

#: Characters a name keeps on the unit: its 16-byte field holds the NUL
#: (the firmware's `MAX_PARAM_NAME` and `MAX_DRIVER_NAME`).
NAME_CHARS_MAX = 15
#: Characters an output field's unit keeps: its row's `UNIT` field in the
#: OUTPUTS record, which the map serves.
UNIT_CHARS_MAX = NxsMap.ROW_UNIT_LEN
#: Characters a parameter's unit keeps: its row's `UNIT` field, which both
#: maps serve.
PARAM_UNIT_CHARS_MAX = NxsMap.ROW_UNIT_LEN


def image_cap(model: int) -> int:
    """The most bytes a whole image of `model` takes: a store slot for a LOOP or an ENTRIES image, an
    NXS Module's slot for a schedule, and its own cap for an image that carries a body."""
    if model == ExecutionModel.SCHEDULE:
        return MAX_SCHEDULE_IMAGE_SIZE
    return BODY_CAPS.get(model, MAX_DRIVER_IMAGE_SIZE)


def admit(data: bytes, name: str, model: int = ExecutionModel.LOOP, detail: str = "") -> bytes:
    """`data` admitted before any byte is sent, compiled or precompiled: the whole image within its
    model's cap (`image_cap`; store slots fill the NVS partition exactly). A LOOP or an ENTRIES image's
    cap holds its trailer to `MAX_TRAILER_SIZE`, and a schedule's trailer takes its whole image; a body
    image's trailer is held to `MAX_TRAILER_SIZE` where it is written. CompileError names the cap."""
    cap = image_cap(model)
    if len(data) > cap:
        raise CompileError(f"{name}: {len(data)} B image exceeds the {cap} B image limit{detail}")
    return data


def body_record(body: bytes) -> bytes:
    """The payload of the `BODY` record of `body`: its length and its CRC-32."""
    return _BODY_RECORD.pack(len(body), zlib.crc32(body))


def body_offset(end: int) -> int:
    """Where the body starts in an image whose trailer ends at `end`: the next multiple of `BODY_ALIGN`."""
    return -(-end // BODY_ALIGN) * BODY_ALIGN


def check_body(compiled: CompiledDriver) -> None:
    """The body rule `dump` holds: CompileError for a body on another model, a body image with a program
    or sealed, an empty body and a calibration body that is not `CALIBRATION_BODY_SIZE`."""
    name = MODEL_NAMES[compiled.model]
    if compiled.model not in BODY_CAPS:
        if compiled.body:
            raise CompileError(f"{compiled.name}: a {name} image carries a body, and a body rides a function, a "
                               f"neural or a calibration image alone")
        return
    if compiled.bytecode or compiled.sealed:
        raise CompileError(f"{compiled.name}: a {name} image carries an empty program and is never sealed")
    if not compiled.body:
        raise CompileError(f"{compiled.name}: a {name} image carries a body, and this one is empty")
    if compiled.model == ExecutionModel.CALIBRATION and len(compiled.body) != CALIBRATION_BODY_SIZE:
        raise CompileError(f"{compiled.name}: a {len(compiled.body)} B calibration body, and a calibration body is "
                           f"{CALIBRATION_BODY_SIZE} B")


def read_body(data: bytes, start: int, end: int, records) -> bytes:
    """The body of the image `data` whose trailer runs from `start` to `end` and holds `records`, b""
    for a model with none. The rules and their order are the device parser's, except that a file cut inside
    its pad with a pad byte set is refused by that byte, where the parser refuses its length. ValueError
    names a BODY record on another model, and a body image without exactly one 8-byte BODY record, sealed,
    with a program or a trailer past `MAX_TRAILER_SIZE`. It names an empty body, a calibration body that is not
    `CALIBRATION_BODY_SIZE`, an image past its model's cap, a pad byte that is not 0, a body that ends
    short of the record's length or runs past it, and a CRC-32 that is not the record's."""
    model, flags = data[6], data[7]
    held = [bytes(payload) for rec_type, payload in records if int(rec_type) == TrailerRecord.BODY]
    name = MODEL_NAMES.get(model, f"model {model}")
    if model not in BODY_CAPS:
        if held:
            raise ValueError(f"a {name} image carries a BODY record, and a BODY record rides a function, a "
                             f"neural or a calibration image alone")
        return b""
    if end - start > MAX_TRAILER_SIZE:
        raise ValueError(f"a {name} image's trailer runs past {MAX_TRAILER_SIZE} B")
    if len(held) != 1:
        raise ValueError(f"a {name} image carries {len(held)} BODY records, and it carries one")
    if len(held[0]) != _BODY_RECORD.size:
        raise ValueError(f"a {name} image's BODY record holds {len(held[0])} B, and it holds "
                         f"{_BODY_RECORD.size}")
    if flags & IMAGE_FLAG_SEALED:
        raise ValueError(f"a {name} image is sealed, and a body image never is")
    program = _bytecode_len(data)
    if program:
        raise ValueError(f"a {name} image carries a {program} B program, and its program is empty")

    return _body_after(data, end, name, *_BODY_RECORD.unpack(held[0]))


def _body_after(data: bytes, end: int, name: str, length: int, crc: int) -> bytes:
    """The body of the `name` image `data` after its trailer, which ends at `end` and holds a BODY record
    of `length` and `crc`. ValueError names an empty body, a calibration body that is not
    `CALIBRATION_BODY_SIZE`, an image past its model's cap, a pad byte that is not 0, a body that ends
    short of `length` or runs past it, and a CRC-32 that is not `crc`."""
    model = data[6]
    if length == 0:
        raise ValueError(f"a {name} image's BODY record states an empty body")
    if model == ExecutionModel.CALIBRATION and length != CALIBRATION_BODY_SIZE:
        raise ValueError(f"a calibration image's BODY record states {length} B, and a calibration body is "
                         f"{CALIBRATION_BODY_SIZE}")
    if len(data) > BODY_CAPS[model]:
        raise ValueError(f"a {len(data)} B {name} image, past the {BODY_CAPS[model]} B a {name} image takes")
    body_start = body_offset(end)
    if any(data[end:body_start]):
        raise ValueError(f"a {name} image sets a pad byte between its trailer and its body; they read 0")
    if len(data) - body_start != length:
        raise ValueError(f"a {name} image's BODY record states {length} B, and "
                         f"{max(len(data) - body_start, 0)} B follow the trailer's pad")
    body = bytes(data[body_start:])
    if zlib.crc32(body) != crc:
        raise ValueError(f"a {name} image's body has CRC-32 0x{zlib.crc32(body):08x}, and its BODY record "
                         f"states 0x{crc:08x}")
    return body


@dataclasses.dataclass(frozen=True)
class Image:
    """An image as the container holds it: its `HEADER_SIZE` header bytes, its sections in image
    order, each bytes to the kernel, its trailer's `(type, bytes)` records, and the body a function, a
    neural or a calibration image carries after them. The layout carries one section, the program
    section from the name to the bus profiles, and no table of lengths, so the container measures it
    by its framing."""

    header: Any
    sections: Tuple[Any, ...]
    trailer: Tuple[Tuple[int, bytes], ...]
    body: bytes = b""


#: The body bytes of a bus profile after its kind byte and its 4-byte rate, by kind.
_BUS_BODY = {NxsDriverImage.BusKind.I2C: 5, NxsDriverImage.BusKind.SPI: 5, NxsDriverImage.BusKind.UART: 3}
_ENUM, _RANGE = 0, 1


def deserialize(data: bytes) -> Image:
    """The image `data` holds: its header, its program section, its trailer records and its body.
    Bytes that are no image of this major's layout, an image cut short, a body that breaks a rule of
    `read_body` and a byte past the trailer of an image with no body are a ValueError, so `serialize`
    writes back every byte read."""
    major, minor, model, _flags = peek_format(data)
    if major != NXS_MAJOR or minor < NXS_MINOR_FIRST:
        raise ValueError(format_refusal(major, minor))
    try:
        end = _program_end(data)
    except (IndexError, struct.error):
        raise ValueError("image truncated inside its program section") from None
    size = trailer_size(data[end:])
    if size is None or end + size > len(data):
        raise ValueError("descriptor trailer truncated")
    records = tuple(parse_trailer(data[end:end + size]))
    body = read_body(data, end, end + size, records)
    if model not in BODY_CAPS and end + size < len(data):
        raise ValueError(f"{len(data) - end - size} B past the descriptor trailer")

    return Image(bytes(data[:HEADER_SIZE]), (bytes(data[HEADER_SIZE:end]),), records, body)


def serialize(image: Image) -> bytes:
    """The bytes of `image`: its header, its sections, its trailer, then a body image's zero pad and
    body. CompileError names the cap of an image past its model's and a trailer past its own."""
    header = bytes(image.header)
    if len(header) != HEADER_SIZE or header[:4] != NXS_MAGIC:
        raise ValueError(f"Not an NXS image header: {header!r}")
    data = header + b"".join(bytes(section) for section in image.sections) + trailer_bytes(image.trailer)
    if header[6] in BODY_CAPS:
        data = data.ljust(body_offset(len(data)), b"\0") + bytes(image.body)

    return admit(data, "image", header[6])


def _program_end(data: bytes) -> int:
    """Where the program section that follows the header ends: past its name, its program, its
    probe block, its parameters, its output fields and its bus profiles."""
    _magic, _major, _minor, _model, flags, name_len, params, outputs, *_rest = _HEADER.unpack_from(data)
    pos = _probe_end(data, _code_end(data, HEADER_SIZE + name_len, flags))
    for _ in range(params):
        pos = _param_end(data, pos)
    for _ in range(outputs):
        pos = _output_end(data, pos)
    buses = data[pos]
    pos += 1
    for _ in range(buses):
        pos = _bus_end(data, pos)

    return pos


def _bytecode_len(data: bytes) -> int:
    """The program's length, which follows the name and a sealed program's nonce."""
    flags, name_len = data[7], data[8]
    pos = HEADER_SIZE + name_len + (SEAL_NONCE_SIZE if flags & IMAGE_FLAG_SEALED else 0)

    return struct.unpack_from("<H", data, pos)[0]


def _code_end(data: bytes, pos: int, flags: int) -> int:
    """Past the program: the nonce of a sealed one and its key's check value, its 16-bit length, its bytes."""
    pos += SEAL_NONCE_SIZE if flags & IMAGE_FLAG_SEALED else 0
    pos += SEAL_CHECK_SIZE if flags & IMAGE_FLAG_SEALED and flags & IMAGE_FLAG_KEY_CHECK else 0

    return pos + 2 + struct.unpack_from("<H", data, pos)[0]


def _probe_end(data: bytes, pos: int) -> int:
    """Past the probe block: the anchor register, its counted values, the counted addresses."""
    pos += 2 + data[pos + 1]

    return pos + 1 + data[pos]


def _param_end(data: bytes, pos: int) -> int:
    """Past one parameter: its name, type, kind, default and current, its patch sites, its values
    (an enum's with each site's bytes for each value) and its unit."""
    pos += 1 + data[pos]
    kind = data[pos]
    if kind not in (_ENUM, _RANGE):
        raise ValueError(f"image declares parameter type {kind}, one this layout does not frame")
    pos += 10
    sites = data[pos]
    widths = sum(data[pos + 3 * site + 3] for site in range(sites))
    pos += 1 + 3 * sites
    values = data[pos]
    pos += 1 + 4 * values + (values * widths if kind == _ENUM else 0)

    return pos + 1 + data[pos]


def _output_end(data: bytes, pos: int) -> int:
    """Past one output field: its name, type, order and meaning, its unit, its scale and offset, its
    scale parameter and its byte offset, and a string's count."""
    pos += 1 + data[pos]
    string = FIELD_TYPE_NAMES.get(data[pos]) == "string"
    pos += 3

    return pos + 1 + data[pos] + 18 + (2 if string else 0)


def _bus_end(data: bytes, pos: int) -> int:
    """Past one bus profile: its kind, its rate and its kind's body."""
    if data[pos] not in _BUS_BODY:
        raise ValueError(f"image declares bus kind 0x{data[pos]:02X}, one this layout does not frame")

    return pos + 5 + _BUS_BODY[data[pos]]


def compose_graph(records, name: str, image_of=None) -> bytes:
    """A graph image named `name`: an empty program section of the SCHEDULE
    model, no parameters, and a trailer of the GRAPH `records` in record
    order. Each block's program is an image of the owner's store, which
    `image_of(name, crc)` serves where the solver holds it, so a step's
    entry and staged value are held to it. CompileError names a refusal,
    the records' own (`nxs.records.graph.graph_trailer`)."""
    from nxs.image_program import dump
    from nxs.records.fields import RecordError
    from nxs.records.graph import graph_trailer

    try:
        trailer = graph_trailer(records, name, image_of)
    except RecordError as exc:
        raise CompileError(str(exc)) from None
    return dump(CompiledDriver(bytecode=b"", sample_size=0, name=name,
                               model=ExecutionModel.SCHEDULE, trailer=trailer))


def trailer_bytes(records, name: str = "image") -> bytes:
    """The descriptor trailer on the wire: a count byte, then one
    `type u8, len u16, bytes` record per `(type, bytes)` entry. Raises
    CompileError past `MAX_SCHEDULE_IMAGE_SIZE` (count byte included), the
    most any image's trailer takes; `admit` holds the image to its model's cap."""
    records = list(records or [])
    if len(records) > 0xFF:
        raise CompileError(
            f"{name}: {len(records)} trailer records exceed the 255-record "
            f"count byte")
    buf = bytearray(struct.pack("<B", len(records)))
    for rec_type, payload in records:
        rec_type = int(rec_type)
        payload = bytes(payload)
        if not 1 <= rec_type <= 0xFF:
            raise ValueError(
                f"{name}: trailer record type {rec_type} is outside 1..255 "
                f"(0 is reserved)")
        if len(payload) > 0xFFFF:
            raise CompileError(
                f"{name}: trailer record type {rec_type} carries "
                f"{len(payload)} B, past the 16-bit length")
        buf += _TRAILER_RECORD_HEADER.pack(rec_type, len(payload))
        buf += payload
    if len(buf) > MAX_SCHEDULE_IMAGE_SIZE:
        raise CompileError(
            f"{name}: {len(buf)} B descriptor trailer exceeds the "
            f"{MAX_SCHEDULE_IMAGE_SIZE} B limit (count byte included)")
    return bytes(buf)


def trailer_size(data: bytes) -> Optional[int]:
    """Total byte count of the descriptor trailer whose first bytes are
    `data`, or None while `data` ends inside a record header or count byte.
    A prefix that already reads past `MAX_SCHEDULE_IMAGE_SIZE` raises ValueError."""
    if not data:
        return None
    count = data[0]
    pos = 1
    for _ in range(count):
        if pos + _TRAILER_RECORD_HEADER.size > len(data):
            return None
        _rec_type, length = _TRAILER_RECORD_HEADER.unpack_from(data, pos)
        pos += _TRAILER_RECORD_HEADER.size + length
        if pos > MAX_SCHEDULE_IMAGE_SIZE:
            raise ValueError(
                f"descriptor trailer declares {pos}+ B, past the "
                f"{MAX_SCHEDULE_IMAGE_SIZE} B limit")
    return pos


def parse_trailer(data: bytes) -> List[Tuple[int, bytes]]:
    """The `(type, bytes)` records of a complete descriptor trailer (the form
    `trailer_bytes` writes and the pod serves). Raises ValueError on a
    truncated trailer and on a record of type 0, which names no record."""
    size = trailer_size(data)
    if size is None or size > len(data):
        raise ValueError("descriptor trailer truncated")
    records = []
    pos = 1
    for index in range(data[0]):
        rec_type, length = _TRAILER_RECORD_HEADER.unpack_from(data, pos)
        if rec_type == 0:
            raise ValueError(f"descriptor trailer record {index + 1} has type 0, which names no record")
        pos += _TRAILER_RECORD_HEADER.size
        records.append((rec_type, bytes(data[pos:pos + length])))
        pos += length
    return records


def format_refusal(major: int, minor: int) -> Optional[str]:
    """The one-line reason this tool refuses an image of format
    `major.minor`, or None when it reads that format: its own major, from
    its first minor (`NXS_MINOR_FIRST`) to its own."""
    if major == NXS_MAJOR and NXS_MINOR_FIRST <= minor <= NXS_MINOR:
        return None
    layout = (f" (the v{major}.{minor} image layout)"
              if major == NXS_MAJOR and minor < NXS_MINOR_FIRST else "")
    return (f"image format {major}.{minor}{layout}, this tool builds "
            f"{NXS_MAJOR}.{NXS_MINOR} — {REBUILD_HINT}")


def peek_format(data: bytes) -> tuple:
    """`(major, minor, model, flags)` from an NXS header. A v1.0 header
    answers a loop and no flags, the only values that layout could carry,
    and a 1.1 or 1.2 header holds them where this one does; a truncated
    artifact is rejected here."""
    if (len(data) >= V1_0_HEADER_SIZE and data[:4] == NXS_MAGIC
            and data[4] == NXS_MAJOR and data[5] == 0):
        return data[4], data[5], ExecutionModel.LOOP, 0
    if len(data) < HEADER_SIZE or data[:4] != NXS_MAGIC:
        raise ValueError(f"Not an NXS image header: {data[:HEADER_SIZE]!r}")
    return data[4], data[5], data[6], data[7]
