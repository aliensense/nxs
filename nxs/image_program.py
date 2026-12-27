# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The program section of an NXS personality image: `dump` writes a CompiledDriver's header,
name, bytecode, probe block, parameters, output fields and bus configs, then its descriptor
trailer and a body image's pad and body, and `load` reads them back. What an image is, its kind, is
`nxs.image_model`'s. The image's header layout, its trailer, its body rule and its format checks are
`nxs.image`'s."""

import struct
from typing import List

from nxs._generated_constants import NxsDriverImage
from nxs.image import (BODY_CAPS, FIELD_TYPE_NAMES, _HEADER, HEADER_SIZE, IMAGE_FLAG_KEY_CHECK, IMAGE_FLAG_SEALED,
                       MAX_BUS_PROFILES, MAX_OUTPUTS, MAX_PARAMS, MAX_PARAM_VALUES, MAX_PATCH_SITES, MAX_TRAILER_SIZE,
                       MODEL_NAMES, NAME_CHARS_MAX, NXS_MAGIC, NXS_MAJOR, NXS_MINOR, NXS_MINOR_FIRST,
                       PARAM_UNIT_CHARS_MAX, REBUILD_HINT, SEAL_CHECK_SIZE, SEAL_NONCE_SIZE, UNIT_CHARS_MAX,
                       VM_HOST_PROGRAM_SIZE, VM_MAX_PROGRAM_SIZE, ExecutionModel, ProbeStrength, TrailerRecord, admit,
                       body_offset, body_record, check_body, format_refusal, parse_trailer, read_body, trailer_bytes,
                       trailer_size)
from nxs.image_model import (FIELD_TYPES, CompileError, CompiledDriver, ParamDescriptor, PatchEntry,
                             field_width, resolve_field_offsets)

#: The records a schedule image alone carries, each a subsystem's drawing or a device's built-in block.
_SCHEDULE_RECORDS = (TrailerRecord.DRAWING, TrailerRecord.BUILT_IN)


def _record_refusal(model: int, trailer) -> str:
    """Why an image of `model` cannot carry the records `trailer`: a DRAWING or a BUILT_IN record on any
    image but a schedule; empty where it can."""
    held = {int(t) for t, _payload in trailer}
    for record in _SCHEDULE_RECORDS:
        if model != ExecutionModel.SCHEDULE and record in held:
            name = TrailerRecord._NAMES[record]
            return (f"a {MODEL_NAMES.get(model, model)} image carries a {name} record, and a {name} record "
                    f"rides a schedule image alone")

    return ""


_ParamKind = NxsDriverImage.ParamKind
#: A parameter's kind by the name the DSL gives it: `ParamKind` in lower case.
_PARAM_KINDS = {name.lower(): number for number, name in _ParamKind._NAMES.items()}
_BusKind = NxsDriverImage.BusKind

_FIELD_TYPE_MAP = {name: code for code, name in enumerate(FIELD_TYPES)}

_BUS_KIND_NAMES = {_BusKind.I2C: 'i2c', _BusKind.SPI: 'spi', _BusKind.UART: 'uart'}
_BUS_KIND_NAME_TO_INT = {v: k for k, v in _BUS_KIND_NAMES.items()}

# Register-access switch codes shared with the firmware.
_AutoInc = NxsDriverImage.AutoInc
_Pec = NxsDriverImage.Pec
_AUTO_INC_TO_INT = {'implicit': _AutoInc.IMPLICIT, 'msb': _AutoInc.MSB,
                    'none': _AutoInc.NONE}
_AUTO_INC_NAMES = {v: k for k, v in _AUTO_INC_TO_INT.items()}
_PEC_TO_INT = {'none': _Pec.NONE, 'crc8': _Pec.CRC8}
_PEC_NAMES = {v: k for k, v in _PEC_TO_INT.items()}
_BYTE_ORDER_TO_INT = {'big': 0, 'little': 1}
_BYTE_ORDER_NAMES = {v: k for k, v in _BYTE_ORDER_TO_INT.items()}


def _u32(value, what: str) -> int:
    """`value` as an unsigned 32-bit cell, CompileError past one."""
    v = int(value)
    if not 0 <= v <= 0xFFFFFFFF:
        raise CompileError(f"{what} {v} does not fit the image's unsigned 32-bit cell")
    return v


def _code_name(names: dict, code: int, what: str) -> str:
    """Map a wire switch code to its name, failing on an unknown value so a
    corrupt image can't silently decode to a default the firmware rejects."""
    if code not in names:
        raise ValueError(f"invalid bus_config {what} code: 0x{code:02X}")
    return names[code]


def _code_int(mapping: dict, name: str, what: str) -> int:
    """Map a switch name to its wire code, failing on an unknown name with a
    clear message rather than a bare KeyError."""
    if name not in mapping:
        raise ValueError(f"invalid bus_config {what}: {name!r}")
    return mapping[name]


def _text(value: str, limit: int, what: str) -> bytes:
    """`value` as ASCII, refused past `limit` characters: the pod keeps no
    more, and a name it clamped would match nothing by name."""
    try:
        raw = str(value).encode("ascii")
    except UnicodeEncodeError:
        raise CompileError(f"{what} {value!r} is not ASCII") from None
    if len(raw) > limit:
        raise CompileError(f"{what} {value!r} takes at most {limit} characters, "
                           f"the NXS Pod keeps no more")
    return raw


def dump(compiled: CompiledDriver) -> bytes:
    """Serialize a CompiledDriver into the NXS binary format. Raises CompileError
    when a descriptor cap (`MAX_PARAMS`, `MAX_PARAM_VALUES`, `MAX_PATCH_SITES`,
    `MAX_TRAILER_SIZE`) or the program / image size limit is exceeded. A sealed
    section passes through as it was read: this tool never encrypts. A function,
    a neural or a calibration image carries `compiled.body` after its trailer,
    and dump alone writes its `BODY` record, where the trailer holds one, else
    last, and the zero pad before the body."""
    # A schedule runs on the host executor and takes its program budget; a
    # pod's slot holds the rest.
    schedule = compiled.model == ExecutionModel.SCHEDULE
    _check_program(compiled, schedule)
    trailer = _with_body_record(compiled)

    buf = bytearray(_header(compiled))
    buf += _bytecode_section(compiled)
    buf += _probe_block(compiled)

    # Parameter descriptors
    for param in compiled.params:
        _write_param(buf, param, compiled.patch_map)

    # Output fields. A `scale_param` name resolves to its parameter index here;
    # the firmware multiplies the base scale by that parameter's live value.
    param_index = {p.name: i for i, p in enumerate(compiled.params)}
    for field in resolve_field_offsets(compiled.output_fields):
        _write_output_field(buf, field, param_index)

    # The bus_config trailer's count byte is always present (0 = none, the firmware keeps DTS
    # defaults), so the descriptor trailer after it has a fixed start.
    _write_bus_config(buf, getattr(compiled, 'bus_config', None) or [])

    # Descriptor trailer: host-owned records the firmware stores opaquely.
    buf += trailer_bytes(trailer, compiled.name)
    if compiled.model in BODY_CAPS:
        buf += bytes(body_offset(len(buf)) - len(buf)) + compiled.body

    code = len(compiled.bytecode)
    return admit(bytes(buf), compiled.name, compiled.model,
                 f" ({code} B bytecode + {len(buf) - code} B header/metadata)")


def _with_body_record(compiled: CompiledDriver):
    """The trailer `dump` writes: a body image's with its `BODY` record computed from its body, in the
    place a record read back holds, else last. CompileError for a body `nxs.image.check_body` refuses,
    two `BODY` records and a body image's trailer past `MAX_TRAILER_SIZE`."""
    trailer = list(compiled.trailer)
    check_body(compiled)
    if compiled.model not in BODY_CAPS:
        return trailer
    name = MODEL_NAMES[compiled.model]
    record = (TrailerRecord.BODY, body_record(compiled.body))
    held = [i for i, (rec_type, _payload) in enumerate(trailer) if int(rec_type) == TrailerRecord.BODY]
    if len(held) > 1:
        raise CompileError(f"{compiled.name}: a {name} image carries {len(held)} BODY records, and it carries one")
    if held:
        trailer[held[0]] = record
    else:
        trailer.append(record)
    size = len(trailer_bytes(trailer, compiled.name))
    if size > MAX_TRAILER_SIZE:
        raise CompileError(f"{compiled.name}: a {size} B descriptor trailer, past the {MAX_TRAILER_SIZE} B a {name} "
                           f"image's trailer takes")
    return trailer


def _check_program(compiled: CompiledDriver, schedule: bool) -> None:
    """Refuse a parameter count past `MAX_PARAMS`, a program past the budget of
    its model, a model this tool does not know, and a DRAWING or a BUILT_IN
    record off a schedule."""
    if len(compiled.params) > MAX_PARAMS:
        raise CompileError(
            f"{compiled.name}: {len(compiled.params)} parameters exceeds the "
            f"{MAX_PARAMS}-parameter image limit")
    program_cap = VM_HOST_PROGRAM_SIZE if schedule else VM_MAX_PROGRAM_SIZE
    if len(compiled.bytecode) > program_cap:
        raise CompileError(
            f"{compiled.name}: {len(compiled.bytecode)} B of bytecode "
            f"exceeds the {program_cap} B VM program limit")
    if compiled.model not in MODEL_NAMES:
        raise ValueError(f"{compiled.name}: unknown execution model {compiled.model!r}")
    refusal = _record_refusal(compiled.model, compiled.trailer or ())
    if refusal:
        raise CompileError(f"{compiled.name}: {refusal}")


def _header(compiled: CompiledDriver) -> bytes:
    """The image header and the personality name after it, refusing a sealed
    image without its nonce and a probe outside the program."""
    name_bytes = _text(compiled.name, NAME_CHARS_MAX, "the personality name")

    # The header's minor is the format minor of the wheel that built the
    # image; an image read back keeps the one it carries.
    required_minor = (NXS_MINOR if compiled.required_minor is None
                      else int(compiled.required_minor))
    if compiled.sealed and len(compiled.seal_nonce) != SEAL_NONCE_SIZE:
        raise ValueError(
            f"{compiled.name}: a sealed image carries a "
            f"{SEAL_NONCE_SIZE}-byte nonce, got {len(compiled.seal_nonce)}")
    if compiled.sealed and compiled.flags & IMAGE_FLAG_KEY_CHECK and len(compiled.seal_check) != SEAL_CHECK_SIZE:
        raise ValueError(f"{compiled.name}: a sealed image that carries its key's check value carries "
                         f"{SEAL_CHECK_SIZE} bytes of it, got {len(compiled.seal_check)}")

    probe_len = int(compiled.probe_len)
    if not 0 <= probe_len <= len(compiled.bytecode):
        raise CompileError(
            f"{compiled.name}: probe length {probe_len} lies outside the "
            f"{len(compiled.bytecode)} B program")

    probe_strength = int(compiled.probe_strength)
    if probe_strength not in ProbeStrength._NAMES:
        raise CompileError(f"{compiled.name}: probe strength {probe_strength} is no ProbeStrength")

    return _HEADER.pack(NXS_MAGIC, NXS_MAJOR, required_minor,
                        int(compiled.model), int(compiled.flags) & 0xFF,
                        len(name_bytes), len(compiled.params),
                        len(compiled.output_fields), probe_len, probe_strength, bytes(2)) + name_bytes


def _bytecode_section(compiled: CompiledDriver) -> bytes:
    """The bytecode with its length before it: the nonce, then the key's check value where the flags carry
    it, precede the length only when sealed."""
    nonce = compiled.seal_nonce if compiled.sealed else b""
    check = compiled.seal_check if compiled.sealed and compiled.flags & IMAGE_FLAG_KEY_CHECK else b""

    return nonce + check + struct.pack("<H", len(compiled.bytecode)) + compiled.bytecode


def _probe_block(compiled: CompiledDriver) -> bytes:
    """The WHO_AM_I anchor and the candidate I²C addresses; empty for a stream personality."""
    wai_reg = getattr(compiled, 'who_am_i_reg', 0) or 0
    wai_values = list(getattr(compiled, 'who_am_i_values', []) or [])[:16]
    i2c_addrs = list(getattr(compiled, 'i2c_addrs', []) or [])[:8]

    return (struct.pack("<BB", wai_reg, len(wai_values)) + bytes(v & 0xFF for v in wai_values)
            + struct.pack("<B", len(i2c_addrs)) + bytes(a & 0x7F for a in i2c_addrs))


def model_refusal(model: int) -> str:
    """Why a model byte is refused: a retired byte is an earlier tool's image, another a later tool's."""
    if model in ExecutionModel.RETIRED:
        return (f"image declares execution model {model}, one an earlier nxs compiled: "
                f"recompile the personality, or install the assets of this nxs")
    return f"image declares execution model {model}, one this nxs does not know: update nxs"


def load(data: bytes) -> CompiledDriver:
    """Deserialize an NXS binary image into a CompiledDriver. A sealed bytecode section stays
    opaque: `bytecode` holds the ciphertext and `sealed` is True. A function, a neural or a calibration
    image's body is `body`. An image cut short anywhere, a body that breaks a rule of
    `nxs.image.read_body`, and a DRAWING or a BUILT_IN record off a schedule, is a ValueError."""
    try:
        compiled, start, end = _deserialize(data)
    except (struct.error, IndexError) as exc:
        raise ValueError(f"image truncated ({exc})") from None
    refusal = _record_refusal(compiled.model, compiled.trailer)
    if refusal:
        raise ValueError(f"image: {refusal}")
    compiled.body = read_body(data, start, end, compiled.trailer)

    return compiled


def _deserialize(data: bytes):
    """`(compiled, start, end)`: the image's fields and where its trailer starts and ends."""
    (minor, model, flags, name_len, num_params, num_outputs, probe_len,
     probe_strength) = _read_header(data)
    pos = HEADER_SIZE

    # Name
    name = data[pos:pos + name_len].decode('ascii')
    pos += name_len

    seal_nonce, seal_check, bytecode, pos = _read_bytecode(data, pos, flags, probe_len)

    # Probe block
    wai_reg = data[pos]; pos += 1
    num_wai = data[pos]; pos += 1
    who_am_i_values = list(data[pos:pos + num_wai]); pos += num_wai
    num_addrs = data[pos]; pos += 1
    i2c_addrs = list(data[pos:pos + num_addrs]); pos += num_addrs

    # Parameters
    params = []
    patch_map = []
    for _ in range(num_params):
        param, patches, pos = _read_param(data, pos)
        params.append(param)
        patch_map.extend(patches)

    # Output fields
    output_fields = []
    for _ in range(num_outputs):
        field, pos = _read_output_field(data, pos)
        output_fields.append(field)

    # bus_config trailer (count byte always present), then the descriptor
    # trailer.
    bus_config, pos = _read_bus_config(data, pos)
    start = pos
    trailer, end = _read_trailer(data, pos)

    cd = CompiledDriver(
        bytecode=bytecode,
        # Fields carry explicit byte offsets (gaps are legal), so the
        # sample extent is the furthest field end, not a width sum.
        sample_size=max(
            (int(f['byte_off']) + field_width(f) for f in output_fields),
            default=0,
        ),
        name=name,
        config={p.name: p.current for p in params},
        output_fields=output_fields,
        params=params,
        patch_map=patch_map,
        model=model,
        flags=flags,
        seal_nonce=seal_nonce,
        seal_check=seal_check,
        required_minor=minor,
        trailer=trailer,
        probe_len=probe_len,
        probe_strength=probe_strength,
    )
    # Probe fields are set as attributes rather than ctor args.
    cd.who_am_i_reg = wai_reg
    cd.who_am_i_values = who_am_i_values
    cd.i2c_addrs = i2c_addrs
    cd.bus_config = bus_config
    return cd, start, end


def _refuse_layout(data: bytes) -> None:
    """Refuse bytes that are no image of this layout: a bad magic, a layout
    below this one's first minor, or a header cut short."""
    if data[:4] != NXS_MAGIC:
        raise ValueError(f"Bad magic: {data[:4]!r}")
    # The layouts below this one's first minor share this major and have headers of their own.
    if len(data) >= 6 and data[4] == NXS_MAJOR and data[5] < NXS_MINOR_FIRST:
        raise ValueError(format_refusal(data[4], data[5]))
    if len(data) < HEADER_SIZE:
        raise ValueError("image header truncated")


def _read_header(data: bytes):
    """The header's fields after the magic and the major, `(minor, model,
    flags, name_len, num_params, num_outputs, probe_len, probe_strength)`,
    refusing a header this tool does not read."""
    _refuse_layout(data)
    (_magic, major, minor, model, flags, name_len, num_params,
     num_outputs, probe_len, probe_strength, reserved) = _HEADER.unpack_from(data, 0)
    # Major gates the wire layout. Minor, the building wheel's format minor, gates the load on the
    # firmware alone, so any same-major image is inspectable.
    if major != NXS_MAJOR:
        raise ValueError(format_refusal(major, minor))
    if model not in MODEL_NAMES:
        raise ValueError(model_refusal(model))
    if num_outputs > MAX_OUTPUTS:
        raise ValueError(
            f"image declares {num_outputs} output fields (max {MAX_OUTPUTS})")
    if probe_strength not in ProbeStrength._NAMES:
        raise ValueError(f"image declares probe strength {probe_strength}, past ProbeStrength — "
                         f"{REBUILD_HINT}")
    if reserved != bytes(2):
        raise ValueError(f"image sets its reserved header bytes to {reserved.hex()}; they read 0 — {REBUILD_HINT}")
    return minor, model, flags, name_len, num_params, num_outputs, probe_len, probe_strength


def _read_bytecode(data: bytes, pos: int, flags: int, probe_len: int):
    """The bytecode section at `pos`: plain, or the CTR nonce, the key's check value where the flags carry it,
    then the ciphertext when sealed. Returns `(seal_nonce, seal_check, bytecode, new_pos)`."""
    seal_nonce = seal_check = b""
    if flags & IMAGE_FLAG_SEALED:
        seal_nonce = bytes(data[pos:pos + SEAL_NONCE_SIZE])
        pos += SEAL_NONCE_SIZE
        if len(seal_nonce) != SEAL_NONCE_SIZE:
            raise ValueError("sealed image truncated inside its nonce")
        if flags & IMAGE_FLAG_KEY_CHECK:
            seal_check = bytes(data[pos:pos + SEAL_CHECK_SIZE])
            pos += SEAL_CHECK_SIZE
            if len(seal_check) != SEAL_CHECK_SIZE:
                raise ValueError("sealed image truncated inside its key's check value")
    bytecode_len = struct.unpack_from("<H", data, pos)[0]
    pos += 2
    bytecode = data[pos:pos + bytecode_len]
    pos += bytecode_len
    if probe_len > bytecode_len:
        raise ValueError(
            f"image declares a {probe_len} B probe in a {bytecode_len} B program")
    return seal_nonce, seal_check, bytecode, pos


def _read_trailer(data: bytes, pos: int):
    """Read the descriptor trailer at `pos`. Returns `(records, new_pos)`;
    a truncated trailer raises ValueError."""
    if pos >= len(data):
        raise ValueError("descriptor trailer missing (image truncated)")
    size = trailer_size(data[pos:])
    if size is None or pos + size > len(data):
        raise ValueError("descriptor trailer truncated")
    return parse_trailer(data[pos:pos + size]), pos + size


def _write_param(buf: bytearray, param: ParamDescriptor,
                 patch_map: List[PatchEntry]):
    """Write a parameter descriptor."""
    name_bytes = _text(param.name, NAME_CHARS_MAX, "parameter")
    buf += struct.pack("<B", len(name_bytes))
    buf += name_bytes

    buf += struct.pack("<B", _param_type_code(param))
    kind = _PARAM_KINDS.get(param.kind, _ParamKind.RUN)
    buf += struct.pack("<B", kind)
    buf += struct.pack("<II", int(param.default), int(param.current))

    sites = _patch_sites(param, patch_map)
    for patch in sites:
        _check_patch(param, patch)

    # num_sites (0 = no patch), then one (offset, size) header per site.
    buf += struct.pack("<B", len(sites))
    for patch in sites:
        buf += struct.pack("<HB", patch.offset, patch.size)

    _write_values(buf, param, sites)

    unit_bytes = _text(param.unit, PARAM_UNIT_CHARS_MAX, f"parameter {param.name}'s unit")
    buf += struct.pack("<B", len(unit_bytes))
    buf += unit_bytes


def _param_type_code(param: ParamDescriptor) -> int:
    """The wire code of a parameter's type: 0 for an enum, 1 for a range."""
    if param.param_type == "enum":
        return 0
    if param.param_type == "range":
        return 1
    raise ValueError(f"unknown param_type: {param.param_type!r}")


def _patch_sites(param: ParamDescriptor, patch_map: List[PatchEntry]) -> List[PatchEntry]:
    """This parameter's patch sites, ordered by offset for a deterministic wire
    layout. Apply parameters carry no patch: the value lives in current_value."""
    sites = ([] if param.kind == "apply"
             else sorted((p for p in patch_map if p.param_name == param.name),
                         key=lambda p: p.offset))
    if len(sites) > MAX_PATCH_SITES:
        raise CompileError(
            f"parameter {param.name!r}: {len(sites)} patch sites exceeds the "
            f"{MAX_PATCH_SITES}-site image limit")
    return sites


def _bytes_needed(value_map) -> int:
    """Minimum bytes to hold every value in the map."""
    widest = max((int(v) for v in value_map.values()), default=0)
    if widest <= 0xFF:
        return 1
    if widest <= 0xFFFF:
        return 2
    return 4


def _check_patch(param: ParamDescriptor, patch: PatchEntry) -> None:
    """Refuse a patch site whose values the firmware cannot write."""
    # Patch operands are unsigned and at most 4 bytes; an out-of-range value
    # would otherwise crash in struct.pack.
    for v in patch.value_map.values():
        if not 0 <= int(v) <= 0xFFFFFFFF:
            raise ValueError(
                f"parameter {param.name!r}: patch value {v} is outside the "
                f"uint32 range")
    # The patch width is declared at the write site; the firmware writes
    # exactly that many bytes, so every value must fit.
    if patch.size not in (1, 2, 4):
        raise ValueError(
            f"parameter {param.name!r}: patch size {patch.size} must be 1, 2, or 4")
    if _bytes_needed(patch.value_map) > patch.size:
        raise ValueError(
            f"parameter {param.name!r}: a patched value needs "
            f"{_bytes_needed(patch.value_map)} bytes but a site is "
            f"{patch.size}")


def _write_values(buf: bytearray, param: ParamDescriptor, sites: List[PatchEntry]) -> None:
    """Enum parameters carry their allowed set; range parameters carry [min, max].
    Only enum run parameters additionally carry per-value patch bytes."""
    if param.param_type in ("enum", "range"):
        if len(param.values) > MAX_PARAM_VALUES:
            raise CompileError(
                f"parameter {param.name!r}: {len(param.values)} values exceeds "
                f"the {MAX_PARAM_VALUES}-value image limit")
        buf += struct.pack("<B", len(param.values))
        for v in param.values:
            buf += struct.pack("<I", _u32(v, f"parameter {param.name!r} value"))
        if param.param_type == "enum":
            _write_patch_bytes(buf, param, sites)


def _write_patch_bytes(buf: bytearray, param: ParamDescriptor, sites: List[PatchEntry]) -> None:
    """Per-value patch bytes, site-major: all values for site 0, then site 1."""
    for patch in sites:
        for v in param.values:
            pv = patch.value_map.get(v, 0)
            if patch.size == 4:
                buf += struct.pack("<I", _u32(pv, f"parameter {param.name!r} patch value"))
            elif patch.size == 2:
                buf += struct.pack("<H", int(pv) & 0xFFFF)
            else:
                buf += struct.pack("<B", int(pv) & 0xFF)


def _read_param(data: bytes, pos: int):
    """Read a parameter descriptor. Returns (parameter, patches, new_pos)."""
    name_len = data[pos]; pos += 1
    name = data[pos:pos + name_len].decode('ascii'); pos += name_len

    param_type_byte = data[pos]; pos += 1
    if param_type_byte not in (0, 1):
        raise ValueError(f"invalid parameter type: {param_type_byte}")
    param_type = "enum" if param_type_byte == 0 else "range"
    kind_byte = data[pos]; pos += 1
    if kind_byte not in _ParamKind._NAMES:
        raise ValueError(f"invalid parameter kind: {kind_byte}")
    kind = _ParamKind._NAMES[kind_byte].lower()

    default_val, current_val = struct.unpack_from("<II", data, pos); pos += 8
    site_offsets, site_sizes, pos = _read_sites(data, pos, name)
    num_sites = len(site_sizes)

    values = []
    site_value_maps = [dict() for _ in range(num_sites)]
    if param_type in ("enum", "range"):
        values, pos = _read_values(data, pos, param_type)
        # Patch bytes: enum run parameters only; site-major, width per site.
        if param_type == "enum":
            pos = _read_patch_bytes(data, pos, values, site_sizes, site_value_maps)

    unit_len = data[pos]; pos += 1
    unit = data[pos:pos + unit_len].decode('ascii'); pos += unit_len

    param = ParamDescriptor(
        name=name, param_type=param_type, values=values,
        default=default_val, current=current_val, unit=unit, kind=kind,
    )

    patches = []
    for si in range(num_sites):
        if site_value_maps[si]:
            patches.append(PatchEntry(
                offset=site_offsets[si], param_name=name,
                value_map=site_value_maps[si], size=site_sizes[si],
            ))

    return param, patches, pos


def _read_sites(data: bytes, pos: int, name: str):
    """The patch site headers of parameter `name` at `pos`, the count first.
    Returns `(offsets, sizes, new_pos)`."""
    num_sites = data[pos]; pos += 1
    if num_sites > MAX_PATCH_SITES:
        raise ValueError(
            f"parameter {name!r}: {num_sites} patch sites exceeds the "
            f"{MAX_PATCH_SITES}-site limit")
    site_offsets = []
    site_sizes = []
    for _ in range(num_sites):
        off = struct.unpack_from("<H", data, pos)[0]; pos += 2
        sz = data[pos]; pos += 1
        if sz not in (1, 2, 4):
            raise ValueError(
                f"parameter {name!r}: on-wire patch size {sz} must be 1, 2, or 4")
        site_offsets.append(off)
        site_sizes.append(sz)
    return site_offsets, site_sizes, pos


def _read_values(data: bytes, pos: int, param_type: str):
    """A parameter's allowed values at `pos`, the count first: a range
    carries [min, max]. Returns `(values, new_pos)`."""
    num_values = data[pos]; pos += 1
    if param_type == "range" and num_values != 2:
        raise ValueError(
            f"range parameter must carry [min, max], got {num_values} values")
    values = []
    for _ in range(num_values):
        v = struct.unpack_from("<I", data, pos)[0]; pos += 4
        values.append(v)
    return values, pos


def _read_patch_bytes(data: bytes, pos: int, values, site_sizes, site_value_maps) -> int:
    """Each site's patch value per enum value at `pos`, into `site_value_maps`.
    Returns the new position."""
    for si in range(len(site_sizes)):
        for v in values:
            if site_sizes[si] == 4:
                pv = struct.unpack_from("<I", data, pos)[0]; pos += 4
            elif site_sizes[si] == 2:
                pv = struct.unpack_from("<H", data, pos)[0]; pos += 2
            else:
                pv = data[pos]; pos += 1
            site_value_maps[si][v] = pv
    return pos


def _write_output_field(buf: bytearray, field: dict, param_index=None):
    """Write an output field descriptor. After scale/offset comes a
    `scale_param_index` byte (0xFF = none), then `byte_off`; string fields
    carry a trailing `<H` count so the deserializer recovers `sample_size`."""
    name_bytes = _text(field['name'], NAME_CHARS_MAX, "output field")
    buf += struct.pack("<B", len(name_bytes))
    buf += name_bytes

    ftype = _FIELD_TYPE_MAP.get(field.get('type', 'int16'), 2)
    byte_order = 0 if field.get('byte_order', 'big') == 'big' else 1
    buf += struct.pack("<BBB", ftype, byte_order,
                       int(field.get('semantic', 0)))

    unit_bytes = _text(field.get('unit', ''), UNIT_CHARS_MAX, f"output field {field['name']}'s unit")
    buf += struct.pack("<B", len(unit_bytes))
    buf += unit_bytes

    buf += struct.pack("<dd",
                       float(field.get('scale', 1.0)),
                       float(field.get('offset', 0.0)))

    # scale_param_index: a `scale_param` name resolves through param_index, a
    # pre-resolved `scale_param_index` passes through, else 0xFF.
    scale_param = field.get('scale_param')
    if scale_param is not None and param_index is not None:
        scale_param_index = param_index.get(scale_param, 0xFF)
    else:
        scale_param_index = field.get('scale_param_index', 0xFF)
    buf += struct.pack("<B", scale_param_index & 0xFF)

    # Byte position of the field within the sample buffer.
    buf += struct.pack("<B", int(field['byte_off']) & 0xFF)

    if field.get('type') == 'string':
        buf += struct.pack("<H", int(field.get('count', 0)))


def _read_output_field(data: bytes, pos: int):
    """Read an output field descriptor. Returns (field_dict, new_pos).
    String fields carry a trailing `<H` count (see `_write_output_field`)."""
    name_len = data[pos]; pos += 1
    name = data[pos:pos + name_len].decode('ascii'); pos += name_len

    ftype_byte, byte_order_byte, semantic = (
        data[pos], data[pos + 1], data[pos + 2])
    pos += 3
    ftype = FIELD_TYPE_NAMES.get(ftype_byte, 'int16')
    byte_order = 'big' if byte_order_byte == 0 else 'little'

    unit_len = data[pos]; pos += 1
    unit = data[pos:pos + unit_len].decode('ascii'); pos += unit_len

    scale, offset = struct.unpack_from("<dd", data, pos); pos += 16
    scale_param_index = data[pos]; pos += 1
    byte_off = data[pos]; pos += 1

    field = {
        'name': name,
        'type': ftype,
        'byte_order': byte_order,
        'unit': unit,
        'scale': scale,
        'offset': offset,
        'semantic': semantic,
        'scale_param_index': scale_param_index,
        'byte_off': byte_off,
    }
    if ftype == 'string':
        field['count'] = struct.unpack_from("<H", data, pos)[0]
        pos += 2
    return field, pos


def _write_bus_config(buf: bytearray, bus_config) -> None:
    """Write the per-bus bus_config trailer: a count byte then one
    register-access / UART profile block per supported bus. A falsy
    bus_config writes a zero count (firmware keeps DTS defaults)."""
    profiles = bus_config or []
    if len(profiles) > MAX_BUS_PROFILES:
        raise CompileError(
            f"bus_config has {len(bus_config)} profiles (max {MAX_BUS_PROFILES})")
    buf += struct.pack("<B", len(profiles))
    for prof in profiles:
        kind = _bus_kind_code(prof)
        buf += struct.pack("<BI", kind, int(prof.get('max_hz', 0)))
        if kind == _BusKind.SPI:
            buf += struct.pack(
                "<BBBBB",
                int(prof.get('spi_mode', 0)),
                int(prof.get('addr_bytes', 1)),
                int(prof.get('rw_read_level', 1)),
                int(prof.get('dummy_bytes', 0)),
                _code_int(_AUTO_INC_TO_INT, prof.get('auto_inc', 'implicit'), 'auto_inc'))
        elif kind == _BusKind.I2C:
            buf += _i2c_body(prof)
        elif kind == _BusKind.UART:
            buf += struct.pack("<BBB",
                               int(prof.get('uart_parity',    0)),
                               int(prof.get('uart_stop_bits', 1)),
                               int(prof.get('uart_data_bits', 8)))


def _bus_kind_code(prof) -> int:
    """A profile's bus kind as its wire code: a name maps, a code passes through."""
    kind = prof['kind']
    if isinstance(kind, str):
        kind = _BUS_KIND_NAME_TO_INT.get(kind)
        if kind is None:
            raise ValueError(f"unknown bus kind: {prof['kind']!r}")
    return kind


def _i2c_body(prof) -> bytes:
    """An I²C profile's register-access block after its header."""
    addr_bytes = int(prof.get('addr_bytes', 1))
    data_width = int(prof.get('data_width', 1))
    if addr_bytes not in (1, 2):
        raise ValueError(f"invalid bus_config addr_bytes: {addr_bytes}")
    if data_width not in (1, 2, 4):
        raise ValueError(f"invalid bus_config data_width: {data_width}")
    return struct.pack(
        "<BBBBB",
        _code_int(_AUTO_INC_TO_INT, prof.get('auto_inc', 'implicit'), 'auto_inc'),
        _code_int(_PEC_TO_INT, prof.get('pec', 'none'), 'pec'),
        addr_bytes,
        data_width,
        _code_int(_BYTE_ORDER_TO_INT, prof.get('byte_order', 'big'), 'byte_order'))


def _read_bus_config(data: bytes, pos: int):
    """Read the per-bus bus_config trailer. Returns `(list_or_None, new_pos)`;
    a zero count reads as None (the firmware keeps DTS defaults)."""
    if pos >= len(data):
        raise ValueError("bus_config trailer missing (image truncated)")
    num = data[pos]
    pos += 1
    if num > MAX_BUS_PROFILES:
        raise ValueError(
            f"bus_config declares {num} profiles (max {MAX_BUS_PROFILES})")
    profiles = []
    for _ in range(num):
        bc, pos = _read_profile(data, pos)
        profiles.append(bc)
    return (profiles or None), pos


def _read_profile(data: bytes, pos: int):
    """One bus profile at `pos`: its header, then its kind's block.
    Returns `(profile, new_pos)`."""
    if pos + 5 > len(data):
        raise ValueError("bus_config profile header truncated")
    kind = data[pos]
    pos += 1
    if kind not in _BUS_KIND_NAMES:
        raise ValueError(f"invalid bus_config kind: 0x{kind:02X}")
    max_hz = struct.unpack_from("<I", data, pos)[0]
    pos += 4
    bc = {'kind': _BUS_KIND_NAMES[kind], 'max_hz': max_hz}
    if kind == _BusKind.SPI:
        if pos + 5 > len(data):
            raise ValueError("bus_config spi body truncated")
        bc['spi_mode']      = data[pos]
        bc['addr_bytes']    = data[pos + 1]
        bc['rw_read_level'] = data[pos + 2]
        bc['dummy_bytes']   = data[pos + 3]
        bc['auto_inc']      = _code_name(_AUTO_INC_NAMES, data[pos + 4], 'auto_inc')
        pos += 5
    elif kind == _BusKind.I2C:
        pos = _read_i2c_body(data, pos, bc)
    elif kind == _BusKind.UART:
        if pos + 3 > len(data):
            raise ValueError("bus_config uart body truncated")
        bc['uart_parity']    = data[pos]
        bc['uart_stop_bits'] = data[pos + 1]
        bc['uart_data_bits'] = data[pos + 2]
        pos += 3
    return bc, pos


def _read_i2c_body(data: bytes, pos: int, bc: dict) -> int:
    """An I²C profile's register-access block at `pos`, into `bc`. Returns
    the new position."""
    if pos + 5 > len(data):
        raise ValueError("bus_config i2c body truncated")
    bc['auto_inc'] = _code_name(_AUTO_INC_NAMES, data[pos], 'auto_inc')
    bc['pec']      = _code_name(_PEC_NAMES, data[pos + 1], 'pec')
    if data[pos + 2] not in (1, 2):
        raise ValueError(f"invalid bus_config addr_bytes: {data[pos + 2]}")
    if data[pos + 3] not in (1, 2, 4):
        raise ValueError(f"invalid bus_config data_width: {data[pos + 3]}")
    bc['addr_bytes'] = data[pos + 2]
    bc['data_width'] = data[pos + 3]
    bc['byte_order'] = _code_name(_BYTE_ORDER_NAMES, data[pos + 4], 'byte_order')
    return pos + 5
