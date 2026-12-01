"""The records a sensor declares about itself: its identity, its modes, its triggers, run parameters, status probes and control rows."""

from __future__ import annotations

import dataclasses
import struct
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap, Personality
from nxs.personality.records_cam import CamFacts
from nxs.records.fields import (CONTROL_IDS, MAX_NAME, MODE_PARAM, PART_PARAM, PARTS, TRIGGER_PARAM, RecordError,
                                _CONTROL_NAMES, _CONTROL_ROW, _MODES_HEAD, layout_struct, _MODE_FLAG_DEFAULT,
                                _MODE_FLAG_TRIGGERABLE, _MODE_HEAD, _NONE_U16, _NONE_U8, _TIMING_SLOTS, _TRIGGERS_HEAD,
                                _fixed, _number, _read_text, _register, _register_spec, _text, _u, _unpack,
                                data_type_name, mode_data_type, sample_bits, to_int)
from nxs.records.identity import IdentityHead, decode_identity_head, encode_identity_head

_STATUS_FLAG_INT = 0x01
_STATUS_FLAG_WARN_NONZERO = 0x02
_STATUS_FLAG_MASK = 0x04
_STATUS_FLAG_EXPECT = 0x08
_HEAD = NxsMap.CameraHeadField
#: A cam personality's CAMERA_HEAD record, the `CameraHeadField` layout: register and value widths,
#: the identity register, its width and value, the alive register, the default mode, the flags.
_CAMERA_HEAD = layout_struct(NxsMap.CAMERA_HEAD_SIZE, (
    (_HEAD.REG_BITS, "B"), (_HEAD.VAL_BITS, "B"), (_HEAD.DEVICE_ID_REG, "H"),
    (_HEAD.DEVICE_ID_WIDTH, "B"), (_HEAD.DEVICE_ID, "H"), (_HEAD.ALIVE_REG, "H"),
    (_HEAD.DEFAULT_MODE, "B"), (_HEAD.FLAGS, "B")))


def mode_values(cam: CamFacts) -> Dict[str, int]:
    """Mode name -> the `mode` enum value the image dispatches on: the
    mode's index in the facts' `program_modes()`."""
    return {name: i for i, name in enumerate(cam.program_modes())}

def trigger_values(cam: CamFacts) -> Dict[str, int]:
    """Trigger preset name -> the `trigger` enum value that selects its
    conversion. The presets are the `trigger:` entries carrying `trigmode`.
    A preset of the registry (`TriggerCode`: freerun, fast, sequential)
    takes its code, so a driver names the conversion from the row alone;
    any other takes the next value past the registry, in declaration
    order."""
    trig = cam.raw("trigger") or {}
    presets = [str(k) for k, v in trig.items()
               if isinstance(v, dict) and "trigmode" in v]
    registry = {name.lower(): int(code) for code, name in Personality.TriggerCode._NAMES.items()}
    values: Dict[str, int] = {}
    free = len(registry)
    for name in presets:
        if name in registry:
            values[name] = registry[name]
        else:
            values[name] = free
            free += 1
    return values

@dataclasses.dataclass(frozen=True)
class ParamMap:
    """How a personality's parameters are staged: the `mode` and `trigger`
    parameters' indices in the image's parameter table (None when the
    personality declares none) with the value behind each mode or
    conversion name."""

    mode_index: Optional[int]
    modes: Dict[str, int]
    trigger_index: Optional[int]
    triggers: Dict[str, int]

def _param_index(params, name: str) -> Optional[int]:
    """The index of the parameter called `name` in a compiled parameter table
    (`CompiledDriver.params`, or a list of names), None when absent."""
    for i, param in enumerate(params or []):
        if (param if isinstance(param, str) else param.name) == name:
            return i
    return None

def _param_values(params, name: str) -> Optional[List[int]]:
    for param in params or []:
        if not isinstance(param, str) and param.name == name:
            return [int(v) for v in param.values]
    return None

def check_params(cam: CamFacts, params) -> None:
    """Refuse a compiled parameter table whose `mode` values do not cover
    the facts file's pod modes exactly, whose `trigger` values name a
    preset the facts file lacks, or whose `part` parameter takes another value
    than a part's code or has no probe to stage it from; a single-mode part
    may declare no `mode`."""
    _check_part(cam, params)
    modes = mode_values(cam)
    declared = _param_values(params, MODE_PARAM)
    if declared is None and _param_index(params, MODE_PARAM) is not None:
        return                      # names only: indices are known, values are not
    if declared is None:
        if len(modes) != 1:
            raise RecordError(
                f"{cam.name}: the personality declares no {MODE_PARAM!r} "
                f"parameter but the facts file offers {len(modes)} modes; "
                f"declare_parameter({MODE_PARAM!r}, values={sorted(modes.values())}) "
                f"and select() over them")
    elif sorted(declared) != sorted(modes.values()):
        wanted = ", ".join(f"{v}={n}" for n, v in modes.items())
        raise RecordError(
            f"{cam.name}: {MODE_PARAM!r} values {sorted(declared)} must "
            f"be the facts file's modes in order ({wanted})")
    triggers = trigger_values(cam)
    declared = _param_values(params, TRIGGER_PARAM)
    if declared is not None:
        unknown = sorted(set(declared) - set(triggers.values()))
        if unknown:
            wanted = ", ".join(f"{v}={n}" for n, v in triggers.items())
            raise RecordError(
                f"{cam.name}: {TRIGGER_PARAM!r} values {unknown} name no "
                f"trigger preset (presets in order: {wanted or 'none'})")

def _check_part(cam: CamFacts, params) -> None:
    """Refuse a `part` parameter the pod cannot stage: the pod stages the part
    its probe read, a `SensorPart` code, so the parameter takes those codes
    and the facts file declares the probe (its `part` section)."""
    declared = _param_values(params, PART_PARAM)
    if declared is None:
        return
    others = sorted(set(declared) - set(PARTS.values()))
    if others:
        staged = ", ".join(f"{code} for {word}" for word, code in PARTS.items())
        raise RecordError(f"{cam.name}: {PART_PARAM!r} values {others} name no part; the NXS Pod "
                          f"stages {staged}")
    if not cam.raw("part"):
        raise RecordError(
            f"{cam.name}: the personality declares {PART_PARAM!r} and the facts file names "
            f"no part probe to stage it from; declare the facts file's `part` section")


def _encode_status(cam: CamFacts) -> Optional[bytes]:
    """The STATUS record, None when the facts file declares no probe."""
    probes = cam.raw("status") or []
    if not probes:
        return None
    buf = bytearray(struct.pack("<B", _u(len(probes), 8, "status probes")))
    for probe in probes:
        buf += _encode_probe(cam, probe)
    return bytes(buf)

def _encode_probe(cam: CamFacts, probe) -> bytes:
    """One status probe of the STATUS record: its name, its register, its
    flags, the mask and the expected value it states, and its decode table."""
    name = str(probe["name"])
    try:
        addr, width, order = _register_spec(cam, str(probe["reg"]))
    except KeyError:
        raise RecordError(f"{cam.name}: probe {name!r} reads an undeclared "
                          f"register {probe['reg']!r}") from None
    buf = bytearray(_text(name, MAX_NAME, f"probe {name}"))
    buf += struct.pack("<HBBB", _u(addr, 16, f"{name} addr"),
                       _u(width, 8, f"{name} width"), order, _status_flags(probe))
    if "mask" in probe:
        buf += struct.pack("<I", _u(to_int(probe["mask"]), 32, f"{name} mask"))
    if "expect" in probe:
        buf += struct.pack("<I", _u(to_int(probe["expect"]), 32, f"{name} expect"))
    decode = probe.get("decode") or {}
    buf += struct.pack("<B", _u(len(decode), 8, f"{name} decode entries"))
    for value, text in decode.items():
        buf += struct.pack("<I", _u(to_int(value), 32, f"{name} decode value"))
        buf += _text(str(text), MAX_NAME, f"{name} decode text")
    return bytes(buf)

def _status_flags(probe) -> int:
    """A status probe's flags byte: how its value prints and what follows it."""
    return ((_STATUS_FLAG_INT if str(probe.get("format", "")) == "int" else 0)
            | (_STATUS_FLAG_WARN_NONZERO if probe.get("warn_nonzero") else 0)
            | (_STATUS_FLAG_MASK if "mask" in probe else 0)
            | (_STATUS_FLAG_EXPECT if "expect" in probe else 0))

def _reg(cam: CamFacts, name: str) -> int:
    """The address of the declared register `name`; KeyError when absent."""
    return to_int(cam.registers[name]["addr"])

def _alive_register(cam: CamFacts) -> Optional[int]:
    """The register the alive poll reads: the one the family names
    (`FamilyRecords.alive_register`) where the facts declare it, else the
    facts' own alive register, else the identity register; None when none
    is declared."""
    meta = cam.raw("meta") or {}
    program = cam.raw("program") or {}
    named = cam.records.alive_register if cam.records is not None else None
    if named is not None:
        return _reg(cam, named) if named in cam.registers else None
    if program.get("alive_reg"):
        return _reg(cam, str(program["alive_reg"]))
    if meta.get("device_id_reg") is not None:
        return to_int(meta["device_id_reg"])
    return None

def _encode_identity(cam: CamFacts) -> bytes:
    """The IDENTITY record of a cam personality, the one every image
    carries: the head's address under the facts file's compatible."""
    meta = cam.raw("meta") or {}
    if meta.get("i2c_addr") is None:
        raise RecordError(f"{cam.name}: meta.i2c_addr names no address, and the identity record carries "
                          f"the head's")
    head = IdentityHead(address=_u(meta["i2c_addr"], 7, "meta.i2c_addr"), compatible=cam.compatible)
    return encode_identity_head(head, f"{cam.name} identity")


def _encode_camera_head(cam: CamFacts, modes: List[str]) -> bytes:
    """The CAMERA_HEAD record of a cam personality: how the head answers on
    its bus, its default mode and its trigger facts."""
    meta = cam.raw("meta") or {}
    default = str(cam.raw("default_mode"))
    if default not in modes:
        raise RecordError(f"{cam.name}: default_mode {default!r} is not "
                          f"a mode the NXS Pod runs")
    id_reg = meta.get("device_id_reg")
    alive = _alive_register(cam)
    flags = _head_flags(cam)
    return _CAMERA_HEAD.pack(
        _u(meta.get("reg_bits", 16), 8, "meta.reg_bits"),
        _u(meta.get("val_bits", 8), 8, "meta.val_bits"),
        _NONE_U16 if id_reg is None else _u(id_reg, 16, "meta.device_id_reg"),
        _u(meta.get("device_id_width", 1), 8, "meta.device_id_width"),
        0 if id_reg is None else _u(meta.get("device_id", 0), 16, "meta.device_id"),
        _NONE_U16 if alive is None else _u(alive, 16, "alive register"),
        modes.index(default), flags)

def _head_flags(cam: CamFacts) -> int:
    """The CAMERA_HEAD flags: the head takes a trigger, and under fast
    trigger the pulse's low time is the exposure."""
    sync = cam.raw("sync") or {}
    timing = (cam.raw("trigger") or {}).get("timing") or {}
    flags = 0
    if sync.get("takes_trigger"):
        flags |= NxsMap.CAMERA_FLAG_TAKES_TRIGGER
    if timing.get("pulse_width_is_exposure"):
        flags |= NxsMap.CAMERA_FLAG_PULSE_EXPOSURE
    return flags

def _encode_modes(cam: CamFacts, modes: List[str], params=None) -> bytes:
    """The MODES record; each mode's timing slots carry the facts keys the
    family names for them (`FamilyRecords.mode_timing`)."""
    default = str(cam.raw("default_mode"))
    names = cam.records.mode_timing if cam.records is not None else ()
    index = _param_index(params, MODE_PARAM)
    buf = bytearray(_MODES_HEAD.pack(
        _NONE_U8 if index is None else _u(index, 8, "mode parameter index"),
        _u(len(modes), 8, "mode count")))
    for value, name in enumerate(modes):
        buf += _encode_mode(cam, value, name, name == default, names)
    return bytes(buf)

def _encode_mode(cam: CamFacts, value: int, name: str, is_default: bool, names) -> bytes:
    """One row of the MODES record: the mode's head, its timing slots, its
    name and its trigger input."""
    mode = cam.modes[name]
    geo = mode["geometry"]
    mipi = mode["mipi"]
    trigger_input = mipi.get("trigger_input")
    flags = ((_MODE_FLAG_DEFAULT if is_default else 0)
             | (_MODE_FLAG_TRIGGERABLE if trigger_input else 0))
    sensor_mode = mode.get("sensor_mode")
    present, body = _encode_timing(mode.get("timing") or {}, names, name)
    head = _MODE_HEAD.pack(
        value,
        _u(geo["width"], 16, f"{name} width"),
        _u(geo["height"], 16, f"{name} height"),
        0,
        _u(geo["lanes"], 8, f"{name} lanes"),
        _u(geo["rate_mbps"], 16, f"{name} rate_mbps"),
        mode_data_type(str(mipi["data_type"]), f"{cam.name} modes: {name}", geo["bit_depth"]),
        flags,
        _u(mipi.get("embedded_lines", 0), 8, f"{name} embedded_lines"),
        _NONE_U8 if sensor_mode is None else _u(sensor_mode, 8, f"{name} sensor_mode"),
        present)
    return (head + body + _text(name, MAX_NAME, "mode name")
            + _text(trigger_input or "", MAX_NAME, f"{name} trigger_input"))

def _encode_timing(timing, names, name: str) -> Tuple[int, bytes]:
    """A mode's declared timing facts as `(presence mask, slots)`: each slot
    the family names a key for, in bit order, where the mode states it."""
    present = 0
    body = bytearray()
    for bit, fmt in enumerate(_TIMING_SLOTS):
        key = names[bit] if bit < len(names) else None
        if key is None or timing.get(key) is None:
            continue
        present |= 1 << bit
        body += _encode_timing_field(fmt, timing[key], f"{name} timing.{key}")
    return present, bytes(body)

def _encode_timing_field(fmt: str, value: Any, what: str) -> bytes:
    if fmt == "s":
        return _text(str(value), MAX_NAME, what)
    if fmt == "q":
        return struct.pack("<I", _fixed(value, what))
    if fmt == "c":
        num, den = value
        return struct.pack("<HH", _u(num, 16, f"{what} num"), _u(den, 16, f"{what} den"))
    bits = {"B": 8, "H": 16, "I": 32}[fmt]
    return struct.pack("<" + fmt, _u(value, bits, what))

def _decode_timing_field(fmt: str, data: bytes, pos: int, what: str) -> Tuple[Any, int]:
    if fmt == "s":
        return _read_text(data, pos)
    if fmt == "q":
        fixed, pos = _unpack("I", data, pos, what)
        return _number(fixed), pos
    if fmt == "c":
        num, pos = _unpack("H", data, pos, what)
        den, pos = _unpack("H", data, pos, what)
        return [num, den], pos
    return _unpack(fmt, data, pos, what)

def _encode_triggers(cam: CamFacts, params=None) -> bytes:
    index = _param_index(params, TRIGGER_PARAM)
    declared = _param_values(params, TRIGGER_PARAM)
    presets = trigger_values(cam)
    if index is None:
        offered: List[Tuple[str, int]] = []
    else:
        offered = [(name, value) for name, value in presets.items()
                   if value in set(declared or [])]
    buf = bytearray(_TRIGGERS_HEAD.pack(
        _NONE_U8 if index is None else _u(index, 8, "trigger parameter index"),
        _u(len(offered), 8, "trigger count")))
    for name, value in offered:
        buf += struct.pack("<B", value) + _text(name, MAX_NAME, "trigger preset")
    return bytes(buf)

def _encode_controls(cam: CamFacts) -> bytes:
    rows = cam.controls
    buf = bytearray(struct.pack("<B", _u(len(rows), 8, "control count")))
    for name, reg, form, params in rows:
        if name not in CONTROL_IDS:
            raise RecordError(
                f"{cam.name}: control {name!r} is outside the kernel "
                f"control vocabulary ({', '.join(CONTROL_IDS)})")
        if len(params) > 4:
            raise RecordError(f"{cam.name}: control {name!r} carries "
                              f"{len(params)} parameters, the row holds 4")
        addr, width, order = _register_spec(cam, reg)
        padded = [int(p) for p in params] + [0] * (4 - len(params))
        buf += _CONTROL_ROW.pack(CONTROL_IDS[name], _u(addr, 16, f"{reg} addr"),
                                 _u(width, 8, f"{reg} width"), order,
                                 _u(form, 8, f"{name} form"),
                                 *(_u(p, 32, f"{name} parameter") for p in padded))
    return bytes(buf)

def _decode_identity(payload: bytes, camera: Optional[bytes]) -> Dict[str, Any]:
    """A cam personality's IDENTITY and CAMERA_HEAD records as the facts.
    RecordError for a trailer that carries no CAMERA_HEAD, or one of
    another length."""
    head = decode_identity_head(payload)
    if camera is None or len(camera) != _CAMERA_HEAD.size:
        raise RecordError("the trailer carries no CAMERA_HEAD record of a camera's "
                          f"{_CAMERA_HEAD.size} B")
    (reg_bits, val_bits, id_reg, id_width, device_id, alive,
     default, flags) = _CAMERA_HEAD.unpack_from(camera)
    return {"i2c_addr": head.address, "reg_bits": reg_bits, "val_bits": val_bits,
            "takes_trigger": bool(flags & NxsMap.CAMERA_FLAG_TAKES_TRIGGER),
            "pulse_width_is_exposure": bool(flags & NxsMap.CAMERA_FLAG_PULSE_EXPOSURE),
            "device_id_reg": None if id_reg == _NONE_U16 else id_reg,
            "device_id_width": id_width, "device_id": device_id,
            "alive_reg": None if alive == _NONE_U16 else alive,
            "default_mode": default, "name": head.name, "compatible": head.compatible,
            "product": head.product}

def _decode_triggers(payload: bytes) -> Tuple[Optional[int], Dict[str, int]]:
    if len(payload) < _TRIGGERS_HEAD.size:
        raise RecordError("TRIGGERS record truncated")
    index, count = _TRIGGERS_HEAD.unpack_from(payload)
    pos = _TRIGGERS_HEAD.size
    triggers: Dict[str, int] = {}
    for _ in range(count):
        if pos >= len(payload):
            raise RecordError("TRIGGERS record truncated")
        value = payload[pos]
        name, pos = _read_text(payload, pos + 1)
        triggers[name] = value
    return (None if index == _NONE_U8 else index), triggers

def _decode_modes(payload: bytes, names: Sequence[Optional[str]] = (),
                  retired: FrozenSet[str] = frozenset()) -> Tuple[Optional[int], List[Dict[str, Any]]]:
    """The MODES record's rows; a row's timing keeps the slots `names` names
    (`FamilyRecords.mode_timing`) and those not `retired`, and every other
    slot the row sets is read past."""
    if len(payload) < _MODES_HEAD.size:
        raise RecordError("MODES record truncated")
    index, count = _MODES_HEAD.unpack_from(payload)
    pos = _MODES_HEAD.size
    modes = []
    for _ in range(count):
        mode, pos = _decode_mode(payload, pos, names, retired)
        modes.append(mode)
    return (None if index == _NONE_U8 else index), modes

def _decode_mode(payload: bytes, pos: int, names: Sequence[Optional[str]],
                 retired: FrozenSet[str]) -> Tuple[Dict[str, Any], int]:
    """One row of the MODES record at `pos`. Returns `(mode, new_pos)`."""
    if pos + _MODE_HEAD.size > len(payload):
        raise RecordError("MODES record truncated")
    (value, width, height, _reserved, lanes, rate, dtype, flags, embedded,
     sensor_mode, present) = _MODE_HEAD.unpack_from(payload, pos)
    timing, pos = _decode_timing(payload, pos + _MODE_HEAD.size, present, names, retired)
    name, pos = _read_text(payload, pos)
    trigger_input, pos = _read_text(payload, pos)
    return {"value": value, "name": name, "width": width,
            "height": height, "bit_depth": sample_bits(dtype), "lanes": lanes,
            "rate_mbps": rate, "timing": timing,
            "data_type": data_type_name(dtype),
            "default": bool(flags & _MODE_FLAG_DEFAULT),
            "triggerable": bool(flags & _MODE_FLAG_TRIGGERABLE),
            "embedded_lines": embedded,
            "sensor_mode": None if sensor_mode == _NONE_U8 else sensor_mode,
            "trigger_input": trigger_input or None}, pos

def _decode_timing(payload: bytes, pos: int, present: int, names: Sequence[Optional[str]],
                   retired: FrozenSet[str]) -> Tuple[Dict[str, Any], int]:
    """The timing slots a MODES row's presence mask sets, at `pos`, under
    the keys `names` gives them. Returns `(timing, new_pos)`."""
    timing: Dict[str, Any] = {}
    for bit, fmt in enumerate(_TIMING_SLOTS):
        if present & (1 << bit):
            slot, pos = _decode_timing_field(fmt, payload, pos, "MODES")
            key = names[bit] if bit < len(names) else None
            # A slot the family retired is an operating point the bench
            # overlay keeps; the shipped facts are the rest.
            if key is not None and key not in retired:
                timing[key] = slot
    return timing, pos

def _mode_entry(m: Dict[str, Any]) -> Dict[str, Any]:
    # A facts mode states its depth, which a code the table does not name leaves unknown.
    if m["bit_depth"] is None:
        raise RecordError(f"MODES {m['name']}: data type {m['data_type']} names no sample depth "
                          f"(the Csi2DataType table does not name it)")
    mipi: Dict[str, Any] = {"data_type": m["data_type"],
                            "embedded_lines": m["embedded_lines"]}
    if m["trigger_input"]:
        mipi["trigger_input"] = m["trigger_input"]
    entry: Dict[str, Any] = {
        "geometry": {"width": m["width"], "height": m["height"],
                     "bit_depth": m["bit_depth"], "lanes": m["lanes"],
                     "rate_mbps": m["rate_mbps"]},
        "mipi": mipi}
    if m["timing"]:
        entry["timing"] = dict(m["timing"])
    if m["sensor_mode"] is not None:
        entry["sensor_mode"] = m["sensor_mode"]
    return entry

def _decode_status(payload: bytes, registers: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The status probes back in the yaml's shape. A probe's register joins
    `registers` under the name already holding that address, width and
    order, else as `STATUS_<NAME>`."""
    if not payload:
        raise RecordError("STATUS record empty")
    count = payload[0]
    pos = 1
    probes: List[Dict[str, Any]] = []
    for _ in range(count):
        probe, pos = _decode_probe(payload, pos, registers)
        probes.append(probe)
    return probes

def _decode_probe(payload: bytes, pos: int, registers: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """One status probe of the STATUS record at `pos`. Returns `(probe, new_pos)`."""
    name, pos = _read_text(payload, pos)
    addr, pos = _unpack("H", payload, pos, "STATUS")
    width, pos = _unpack("B", payload, pos, "STATUS")
    order, pos = _unpack("B", payload, pos, "STATUS")
    flags, pos = _unpack("B", payload, pos, "STATUS")
    probe: Dict[str, Any] = {"name": name, "reg": _status_register(registers, name, _register(addr, width, order))}
    pos = _decode_probe_flags(payload, pos, flags, probe)
    entries, pos = _unpack("B", payload, pos, "STATUS")
    if entries:
        decode: Dict[int, str] = {}
        for _ in range(entries):
            value, pos = _unpack("I", payload, pos, "STATUS")
            decode[int(value)], pos = _read_text(payload, pos)
        probe["decode"] = decode
    return probe, pos

def _status_register(registers: Dict[str, Any], name: str, spec: Dict[str, Any]) -> str:
    """The register a status probe reads: the name already holding its
    address, width and order, else `STATUS_<NAME>` joining `registers`."""
    reg = next((known for known, held in registers.items() if held == spec), None)
    if reg is None:
        reg = f"STATUS_{name.upper()}"
        registers[reg] = spec
    return reg

def _decode_probe_flags(payload: bytes, pos: int, flags: int, probe: Dict[str, Any]) -> int:
    """What a status probe's flags state, into `probe`: the mask and the
    expected value at `pos`, the integer print and the non-zero warning.
    Returns the new position."""
    if flags & _STATUS_FLAG_MASK:
        probe["mask"], pos = _unpack("I", payload, pos, "STATUS")
    if flags & _STATUS_FLAG_EXPECT:
        probe["expect"], pos = _unpack("I", payload, pos, "STATUS")
    if flags & _STATUS_FLAG_INT:
        probe["format"] = "int"
    if flags & _STATUS_FLAG_WARN_NONZERO:
        probe["warn_nonzero"] = True
    return pos

def _decode_controls(payload: bytes):
    if not payload:
        raise RecordError("CONTROLS record empty")
    count = payload[0]
    pos = 1
    rows = []
    for _ in range(count):
        if pos + _CONTROL_ROW.size > len(payload):
            raise RecordError("CONTROLS record truncated")
        cid, addr, width, order, form, p0, p1, p2, p3 = _CONTROL_ROW.unpack_from(payload, pos)
        pos += _CONTROL_ROW.size
        name = _CONTROL_NAMES.get(cid)
        if name is None:
            raise RecordError(f"CONTROLS names control id {cid}, which this tool "
                              f"does not know")
        rows.append((name, addr, width, order, form, (p0, p1, p2, p3)))
    return rows
