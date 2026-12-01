"""The records a law family contributes: the LAWS record that carries the family's own payload
(`FamilyRecords`), the standby-wrapped program it composes, and the capture table the kernel driver
reads."""

from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.personality.records_cam import CamFacts
from nxs.records.fields import (ACTION_PARAM, EXPOSURE_PARAM, FREERUN, FRAME_LENGTH_PARAM, FRAME_PERIOD_PARAM,
                                GAIN_PARAM, LINE_TIME_PARAM, MODE_PARAM, PARTS, PIXEL_PHASES, RecordError,
                                TRIGGER_OFFSET_PARAM, TRIGGER_PARAM, _CAPTURE_ENTRY, _CAPTURE_ENTRY_V1, _CAPTURE_FLAG_CLOCK_NONCONTINUOUS,
                                _CAPTURE_HEAD, _CHROMACITIES, _CAMERA_MAP_HEAD, _CAMERA_MAP_LAW, _CAMERA_MAP_LAW_MODE,
                                _CAMERA_MAP_MODE, _CAMERA_MAP_PARAMS, _CAMERA_MAP_PARAM_NAMES, _CAMERA_MAP_BOUND,
                                _CAMERA_MAP_PART_CODE, _CAMERA_MAP_PART_COUNT, _CAMERA_MAP_PART_REG,
                                _CAMERA_MAP_PART_WAKE, _LAWS_HEAD, _NONE_U8, _PROGRAM_ADBIT, _PROGRAM_ADBIT_CODE,
                                _PROGRAM_BLKLEVEL, _PROGRAM_BLKLEVEL_VALUE, _PROGRAM_FLAGS, _PROGRAM_HEAD,
                                _PROGRAM_REPAIR, _PROGRAM_TAIL, _SYNC_ROLES, _NONE_U16, _register, _register_spec, _u,
                                _unpack, data_type_name, mode_data_type, mode_entries, mode_entry, to_int)
from nxs.records.parameters import camera_rows, encode_presentation_rows, encode_rows, law_floors, rate_ceiling
from nxs.personality.records_sensor import _param_index, _param_values, trigger_values

#: The run values a pod's apply writes; a program that stages one stages
#: the others, with the action and the line time beside them.
_APPLY_VALUES = (EXPOSURE_PARAM, FRAME_LENGTH_PARAM, GAIN_PARAM)


def _encode_laws(cam: CamFacts) -> bytes:
    """The LAWS record: the id of the family that writes it, then the
    family's own payload (`FamilyRecords.encode_laws`)."""
    head = _LAWS_HEAD.pack(_u(cam.records.laws_id, 8, f"{cam.name} family id"))
    return head + cam.records.encode_laws(cam)

def _decode_laws(payload: bytes) -> Tuple[Optional[int], bytes]:
    """`(family id, the family's payload)` of a LAWS record; a trailer
    without the record names no family (None)."""
    if not payload:
        return None, b""
    (family,) = _LAWS_HEAD.unpack_from(payload)
    return family, bytes(payload[_LAWS_HEAD.size:])

def _program_register(cam: CamFacts, block: str) -> str:
    """The register a PROGRAM block writes, as the family names it
    (`FamilyRecords.program_registers`); RecordError for a block the
    family names no register for, or one the facts do not declare."""
    reg = (cam.records.program_registers if cam.records is not None else {}).get(block)
    if reg is None or reg not in cam.registers:
        raise RecordError(f"{cam.name}: program.{block} without the register its family "
                          f"writes it to ({reg or 'none named'})")
    return reg

def _encode_program(cam: CamFacts) -> bytes:
    program = cam.raw("program") or {}
    buf = bytearray(_program_head(cam, program))
    buf += _PROGRAM_TAIL.pack(*(_u(v, 16, "program settle") for v in _program_tail(program)))
    adbit = program.get("adbit") or {}
    init_inck = program.get("init_inck_hz")
    blklevel = program.get("blklevel") or {}
    if adbit or init_inck is not None or blklevel:
        buf += _adbit_block(cam, adbit, init_inck)
    if blklevel:
        buf += _blklevel_block(cam, blklevel)
    return bytes(buf)

def _program_flags(program: Dict[str, Any]) -> int:
    """The PROGRAM record's flags: a bit per settle block the program states."""
    flags = 0
    for bit, key in enumerate(_PROGRAM_FLAGS):
        if key in program and program[key] is not None:
            flags |= 1 << bit
    return flags

def _sync_role(cam: CamFacts, timing: Dict[str, Any]) -> str:
    """The sync role `timing_start` selects, empty for none; RecordError for
    a role outside `_SYNC_ROLES`."""
    role = str(timing.get("syncsel") or "")
    if role and role not in _SYNC_ROLES:
        raise RecordError(f"{cam.name}: timing_start.syncsel {role!r} is "
                          f"not one of {', '.join(_SYNC_ROLES)}")
    return role

def _program_head(cam: CamFacts, program: Dict[str, Any]) -> bytes:
    """The PROGRAM record's head: the flags, the `timing_start` settles, its
    sync role and its register repairs."""
    flags = _program_flags(program)
    timing = program.get("timing_start") or {}
    role = _sync_role(cam, timing)
    repairs = list((timing.get("repairs") or {}).items())
    buf = bytearray(_PROGRAM_HEAD.pack(
        flags,
        _u(timing.get("standby_ms", 0), 16, "timing_start.standby_ms"),
        _u(timing.get("release_ms", 0), 16, "timing_start.release_ms"),
        _u(timing.get("start_ms", 0), 16, "timing_start.start_ms"),
        _SYNC_ROLES.index(role) + 1 if role else 0,
        _u(len(repairs), 8, "timing_start.repairs")))
    for reg, value in repairs:
        addr, width, order = _register_spec(cam, str(reg))
        buf += _PROGRAM_REPAIR.pack(addr, width, order, _u(value, 32, f"repair {reg}"))
    return bytes(buf)

def _program_tail(program: Dict[str, Any]) -> List[int]:
    """The sixteen settles after the head: the three sleep sets, the restart,
    the start and the stop, 0 for each the program does not state."""
    tail: List[int] = []
    for key in ("trigger_switch", "fast_trigger", "sync_switch"):
        sleep_set = program.get(key) or {}
        tail += [int(sleep_set.get(k, 0)) for k in ("standby_ms", "release_ms", "start_ms")]
    restart = program.get("restart") or {}
    tail += [int(restart.get(k, 0)) for k in ("standby_ms", "stop_ms", "release_ms", "start_ms")]
    start = program.get("start") or {}
    tail += [int(start.get(k, 0)) for k in ("release_ms", "start_ms")]
    tail.append(int(program.get("stop_ms", 0)))
    return tail

def _adbit_block(cam: CamFacts, adbit: Dict[Any, Any], init_inck) -> bytes:
    """The AD-depth block: its register, the chromacity, the clock the init
    table is set for and a code per output depth."""
    addr, width, order = _register_spec(cam, _program_register(cam, "adbit"))
    chromacity = str((cam.raw("meta") or {}).get("chromacity", "color"))
    if chromacity not in _CHROMACITIES:
        raise RecordError(f"{cam.name}: meta.chromacity {chromacity!r} "
                          f"is not one of {', '.join(_CHROMACITIES)}")
    codes = sorted((_u(bits, 8, f"adbit depth {bits}"), _u(code, 8, f"adbit {bits}"))
                   for bits, code in adbit.items())
    buf = bytearray(_PROGRAM_ADBIT.pack(addr, width, order, _CHROMACITIES.index(chromacity),
                                        _u(init_inck or 0, 32, "init_inck_hz"),
                                        _u(len(codes), 8, "adbit")))
    for bits, code in codes:
        buf += _PROGRAM_ADBIT_CODE.pack(bits, code)
    return bytes(buf)

def _blklevel_block(cam: CamFacts, blklevel: Dict[Any, Any]) -> bytes:
    """The black-level block: its register and a value per output depth."""
    addr, width, order = _register_spec(cam, _program_register(cam, "blklevel"))
    values = sorted((_u(bits, 8, f"blklevel depth {bits}"),
                     _u(value, 32, f"blklevel {bits}"))
                    for bits, value in blklevel.items())
    buf = bytearray(_PROGRAM_BLKLEVEL.pack(addr, width, order, _u(len(values), 8, "blklevel")))
    for bits, value in values:
        buf += _PROGRAM_BLKLEVEL_VALUE.pack(bits, value)
    return bytes(buf)

def _encode_capture(cam: CamFacts) -> bytes:
    cap = cam.raw("capture")
    gain, hdr, exposure, framerate = (cap["gain"], cap["hdr_ratio"],
                                      cap["exposure"], cap["framerate"])
    # A row the pod program offers derives its line length and top rate
    # from the mode's timing, the NXS Hub's serializer tail counted when the
    # NXS Hub is in hand: the rows a pod serves are then the rows a host
    # with the NXS Hub derives (`CamFacts.capture`).
    table = cam.capture
    buf = bytearray(_CAPTURE_HEAD.pack(
        _u(cap["mclk_khz"], 32, "capture.mclk_khz"),
        _u(cap["pix_clk_hz"], 32, "capture.pix_clk_hz"),
        # The lane polarity is the host connector's, which the host package
        # states: a personality writes none.
        _NONE_U8,
        _u(gain["factor"], 32, "capture.gain.factor"), int(gain["min"]),
        int(gain["max"]), _u(gain["step"], 32, "capture.gain.step"),
        int(gain["default"]),
        _u(hdr["min"], 16, "capture.hdr_ratio.min"),
        _u(hdr["max"], 16, "capture.hdr_ratio.max"),
        _u(exposure["factor"], 32, "capture.exposure.factor"),
        _u(exposure["max_us"], 32, "capture.exposure.max_us"),
        _u(exposure["step"], 32, "capture.exposure.step"),
        _u(exposure["default_us"], 32, "capture.exposure.default_us"),
        _u(framerate["factor"], 32, "capture.framerate.factor"),
        _u(round(float(framerate["min_fps"]) * 1000), 32, "capture.framerate.min_fps"),
        _u(framerate["step"], 32, "capture.framerate.step"),
        _u(len(table), 8, "capture.table")))
    for entry in table:
        phase = str(entry["pixel_phase"])
        if phase not in PIXEL_PHASES:
            raise RecordError(f"{cam.name}: capture pixel_phase {phase!r}")
        buf += _CAPTURE_ENTRY.pack(
            _u(entry["width"], 16, "capture width"),
            _u(entry["height"], 16, "capture height"),
            _u(entry["bit_depth"], 8, "capture bit_depth"),
            PIXEL_PHASES.index(phase),
            _u(entry["line_length"], 32, "capture line_length"),
            _u(round(float(entry["max_fps"]) * 1000), 32, "capture max_fps"),
            _u(entry["min_exp_us"], 32, "capture min_exp_us"),
            _u(entry.get("embedded_lines", 0) or 0, 8, "capture embedded_lines"))
    # The flags byte rides only when a flag is set: a record without one
    # keeps the bytes it always had.
    if cap.get("clock_noncontinuous"):
        buf += struct.pack("<B", _CAPTURE_FLAG_CLOCK_NONCONTINUOUS)
    return bytes(buf)

def _decode_program(payload: bytes, registers: Dict[str, Any], meta: Dict[str, Any],
                    names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """The PROGRAM record back as the facts' `program`, its blocks'
    registers joining `registers` under the names the family gives them
    (`FamilyRecords.program_registers`, `names`)."""
    names = dict(names or {})
    if not payload:
        return {}
    if len(payload) < _PROGRAM_HEAD.size:
        raise RecordError("PROGRAM record truncated")
    (flags, standby_ms, release_ms, start_ms, role,
     repair_count) = _PROGRAM_HEAD.unpack_from(payload)
    repairs, pos = _decode_repairs(payload, _PROGRAM_HEAD.size, repair_count, registers)
    if pos + _PROGRAM_TAIL.size > len(payload):
        raise RecordError("PROGRAM record truncated")
    tail = list(_PROGRAM_TAIL.unpack_from(payload, pos))
    pos += _PROGRAM_TAIL.size
    program: Dict[str, Any] = {}
    if pos < len(payload):
        pos = _decode_adbit(payload, pos, registers, meta, names.get("adbit", "ADBIT"), program)
    if pos < len(payload):
        _decode_blklevel(payload, pos, registers, names.get("blklevel", "BLACK_LEVEL"), program)
    present = {key for bit, key in enumerate(_PROGRAM_FLAGS) if flags & (1 << bit)}
    if "timing_start" in present:
        program["timing_start"] = _timing_start_facts((standby_ms, release_ms, start_ms), repairs, role)
    _settle_facts(present, tail, program)
    return program

def _decode_repairs(payload: bytes, pos: int, count: int,
                    registers: Dict[str, Any]) -> Tuple[Dict[str, int], int]:
    """The `timing_start` repairs at `pos`, each register joining `registers`
    as `REPAIR<n>`. Returns `(repairs, new_pos)`."""
    repairs: Dict[str, int] = {}
    for i in range(count):
        if pos + _PROGRAM_REPAIR.size > len(payload):
            raise RecordError("PROGRAM record truncated inside its repairs")
        addr, width, order, value = _PROGRAM_REPAIR.unpack_from(payload, pos)
        pos += _PROGRAM_REPAIR.size
        name = f"REPAIR{i}"
        registers[name] = _register(addr, width, order)
        repairs[name] = value
    return repairs, pos

def _decode_adbit(payload: bytes, pos: int, registers: Dict[str, Any], meta: Dict[str, Any],
                  register: str, program: Dict[str, Any]) -> int:
    """The AD-depth block at `pos`: its register joins `registers` as
    `register`, the chromacity `meta`, the clock and the codes `program`.
    Returns the new position."""
    if pos + _PROGRAM_ADBIT.size > len(payload):
        raise RecordError("PROGRAM record truncated inside its AD-depth block")
    (addr, width, order, chromacity, init_inck,
     count) = _PROGRAM_ADBIT.unpack_from(payload, pos)
    pos += _PROGRAM_ADBIT.size
    if pos + count * _PROGRAM_ADBIT_CODE.size > len(payload):
        raise RecordError("PROGRAM record truncated inside its AD-depth codes")
    if chromacity >= len(_CHROMACITIES):
        raise RecordError(f"PROGRAM chromacity code {chromacity}")
    registers[register] = _register(addr, width, order)
    meta["chromacity"] = _CHROMACITIES[chromacity]
    if init_inck:
        program["init_inck_hz"] = int(init_inck)
    adbit: Dict[int, int] = {}
    for _ in range(count):
        bits, code = _PROGRAM_ADBIT_CODE.unpack_from(payload, pos)
        pos += _PROGRAM_ADBIT_CODE.size
        adbit[int(bits)] = int(code)
    if adbit:
        program["adbit"] = adbit
    return pos

def _decode_blklevel(payload: bytes, pos: int, registers: Dict[str, Any], register: str,
                     program: Dict[str, Any]) -> None:
    """The black-level block at `pos`: its register joins `registers` as
    `register`, the value per output depth `program`."""
    if pos + _PROGRAM_BLKLEVEL.size > len(payload):
        raise RecordError("PROGRAM record truncated inside its black-level block")
    addr, width, order, count = _PROGRAM_BLKLEVEL.unpack_from(payload, pos)
    pos += _PROGRAM_BLKLEVEL.size
    if pos + count * _PROGRAM_BLKLEVEL_VALUE.size > len(payload):
        raise RecordError("PROGRAM record truncated inside its black-level values")
    registers[register] = _register(addr, width, order)
    blklevel = {int(bits): int(value) for bits, value in
                _PROGRAM_BLKLEVEL_VALUE.iter_unpack(payload[pos:pos + count * _PROGRAM_BLKLEVEL_VALUE.size])}
    if blklevel:
        program["blklevel"] = blklevel

def _settles(keys, values) -> Dict[str, int]:
    """A settle block back: a zero settle is an absent one, the family sleeps 0 either way."""
    return {k: v for k, v in zip(keys, values) if v}

def _timing_start_facts(settles, repairs: Dict[str, int], role: int) -> Dict[str, Any]:
    """The `timing_start` block back: its settles, its repairs and its sync role."""
    timing: Dict[str, Any] = _settles(("standby_ms", "release_ms", "start_ms"), settles)
    if repairs:
        timing["repairs"] = repairs
    if role:
        timing["syncsel"] = _SYNC_ROLES[role - 1]
    return timing

def _settle_facts(present, tail: List[int], program: Dict[str, Any]) -> None:
    """The blocks after `timing_start` the flags state, from the tail, into `program`."""
    for i, key in enumerate(("trigger_switch", "fast_trigger", "sync_switch")):
        if key in present:
            program[key] = _settles(("standby_ms", "release_ms", "start_ms"),
                                    tail[3 * i:3 * i + 3])
    if "restart" in present:
        program["restart"] = _settles(("standby_ms", "stop_ms", "release_ms", "start_ms"),
                                      tail[9:13])
    if "start" in present:
        program["start"] = _settles(("release_ms", "start_ms"), tail[13:15])
    if "stop_ms" in present:
        program["stop_ms"] = tail[15]
    if "hmax_live" in present:
        program["hmax_live"] = True

def _decode_capture(payload: bytes) -> Dict[str, Any]:
    if len(payload) < _CAPTURE_HEAD.size:
        raise RecordError("CAPTURE record truncated")
    # The lane polarity byte is the host's to supply: a polarity an image
    # carries there is read past.
    (mclk, pix, _polarity, g_factor, g_min, g_max, g_step, g_default, h_min,
     h_max, e_factor, e_max, e_step, e_default, f_factor, f_min, f_step,
     count) = _CAPTURE_HEAD.unpack_from(payload)
    cap: Dict[str, Any] = {
        "mclk_khz": mclk, "pix_clk_hz": pix,
        "gain": {"factor": g_factor, "min": g_min, "max": g_max,
                 "step": g_step, "default": g_default},
        "hdr_ratio": {"min": h_min, "max": h_max},
        "exposure": {"factor": e_factor, "max_us": e_max, "step": e_step,
                     "default_us": e_default},
        "framerate": {"factor": f_factor, "min_fps": f_min / 1000, "step": f_step},
        "table": []}
    pos = _CAPTURE_HEAD.size
    # The row size is the record's: a trailer written before the
    # embedded-lines field carries 15-byte rows.
    body = len(payload) - pos
    entry = _CAPTURE_ENTRY
    if count and body == count * _CAPTURE_ENTRY_V1.size:
        entry = _CAPTURE_ENTRY_V1
    for _ in range(count):
        if pos + entry.size > len(payload):
            raise RecordError("CAPTURE record truncated inside its table")
        cap["table"].append(_capture_row(entry.unpack_from(payload, pos)))
        pos += entry.size
    if pos < len(payload) and payload[pos] & _CAPTURE_FLAG_CLOCK_NONCONTINUOUS:
        cap["clock_noncontinuous"] = True
    return cap

def _capture_row(fields) -> Dict[str, Any]:
    """One capture table row back from its fields; a row written before the
    embedded-lines field states none."""
    (width, height, bits, phase, line_length, fps1000, min_exp) = fields[:7]
    embedded = fields[7] if len(fields) > 7 else 0
    if phase >= len(PIXEL_PHASES):
        raise RecordError(f"CAPTURE pixel phase code {phase}")
    row = {"width": width, "height": height,
           "bit_depth": bits, "pixel_phase": PIXEL_PHASES[phase],
           "line_length": line_length,
           "max_fps": fps1000 / 1000, "min_exp_us": min_exp}
    if embedded:
        row["embedded_lines"] = int(embedded)
    return row

def _encode_camera(cam: CamFacts, params=None,
                   bound_ms=None) -> Optional[Tuple[bytes, bytes, bytes]]:
    """The CAMERA_MAP, PARAMS and PRESENTATION payloads of a cam personality:
    the law the pod converts a commit with and the mode table it serves,
    the public rows the camera map serves, and how they read. None when the
    family derives no apply law for the cam, or a pod's program
    stages no apply value (no `exposure`, `frame_length` or `gain`
    parameter), and no camera map is served. A program that stages one and lacks another run value of
    the apply (`action`, `line_time`, `exposure`, `frame_length`, `gain`)
    is refused by name: the pod converts a commit at the run's line time
    and runs it by the action, so its camera map would stay INERT. A
    native head's law names no register: the head converts in its own
    logic, so its record names no apply value. The trigger conversions
    served are the ones the program's `trigger` parameter declares, as the
    TRIGGERS record offers them. `bound_ms` is the compiled program's
    bound per commit kind (`CompiledDriver.run_bound_ms`), which closes the
    record, the RUN bound with the configure's read of the head's part
    (`_part_ms`) added; None writes zeros. A public parameter of the
    program is a custom row after the law's, and its `trigger_offset` run
    value the read-only trigger offset row (`camera_rows`)."""
    law = cam.law
    if law is None:
        return None
    indices = [_param_index(params, name) for name in _CAMERA_MAP_PARAM_NAMES]
    staging = dict(zip(_CAMERA_MAP_PARAM_NAMES, indices))
    what = f"{cam.name} camera map"
    if not _stages_an_apply(law, staging, what):
        return None
    modes = _program_modes(cam, law, what)
    presets = trigger_values(cam)
    declared = set(_param_values(params, TRIGGER_PARAM) or [])
    triggers = sorted(value for value in presets.values() if value in declared)
    default = str(cam.raw("default_mode"))
    offset = _param_index(params, TRIGGER_OFFSET_PARAM)
    rows = camera_rows(cam, law, staging, triggers,
                       presets.get(FREERUN, min(triggers) if triggers else 0),
                       modes.index(default), len(modes),
                       line_span=_param_values(params, LINE_TIME_PARAM),
                       trigger_names={value: name for name, value in presets.items()},
                       mode_names=modes,
                       custom=[(index, p) for index, p in enumerate(params or []) if p.public],
                       trigger_offset=None if offset is None else (offset, params[offset]))
    floors = law_floors(law, len(modes))
    buf = (_camera_map_law(law, modes, indices, floors, what)
           + _camera_map_modes(cam, law, modes, triggers, floors, default)
           + _camera_map_tail(cam, bound_ms, what))
    what = f"{cam.name} parameters"
    return bytes(buf), encode_rows(rows, what), encode_presentation_rows(rows, what)


def _stages_an_apply(law, staging: Dict[str, Optional[int]], what: str) -> bool:
    """Whether the program stages an apply value the camera map serves: a
    law that names no frame register, a native head's, always does. A
    program that stages one and lacks another run value of the apply is
    refused by name."""
    if law.frame_length is None:
        return True
    staged = [name for name in _APPLY_VALUES if staging[name] is not None]
    if not staged:
        return False
    missing = [name for name in (ACTION_PARAM, LINE_TIME_PARAM, *_APPLY_VALUES)
               if staging[name] is None]
    if missing:
        raise RecordError(
            f"{what}: the program stages {', '.join(staged)} and declares no "
            f"{', '.join(missing)}; the NXS Pod converts a commit at the run's line time "
            f"and runs the apply by the action, so declare_parameter() each of them")
    return True


def _program_modes(cam: CamFacts, law, what: str) -> List[str]:
    """The modes the program runs, each with its line time, under a gain
    factor the map can count in."""
    modes = cam.program_modes()
    if len(modes) > NxsMap.MODE_TABLE_MAX:
        raise RecordError(f"{what}: {len(modes)} modes, the camera map serves "
                          f"{NxsMap.MODE_TABLE_MAX}")
    if len(law.line_times_ns) != len(modes) or not all(law.line_times_ns):
        raise RecordError(f"{what}: the law states line times {law.line_times_ns} for "
                          f"{len(modes)} modes; every mode needs one")
    if law.gain_factor < 1:
        raise RecordError(f"{what}: gain factor {law.gain_factor}; the map counts capture "
                          f"units per decibel")
    return modes


def _camera_map_law(law, modes: List[str], indices: List[Optional[int]], floors, what: str) -> bytearray:
    """The record's head, the run-value indices, the law head and one law
    row per mode. A law with one floor per mode keeps each; any other shape
    is the one floor the apply bytecode clamps every mode to."""
    buf = bytearray(_CAMERA_MAP_HEAD.pack(len(modes),
                                          _u(law.gain_factor, 16, f"{what} gain factor")))
    buf += _CAMERA_MAP_PARAMS.pack(*(_NONE_U8 if i is None else _u(i, 8, f"{what} parameter index")
                                     for i in indices))
    buf += _CAMERA_MAP_LAW.pack(
        _u(law.gain_min, 16, f"{what} gain min"), _u(law.gain_max, 16, f"{what} gain max"),
        _u(law.gain_step, 16, f"{what} gain step"),
        _u(law.frame_length_max, 32, f"{what} frame length max"),
        _u(law.exposure_min, 32, f"{what} exposure min"),
        _u(law.exposure_margin, 16, f"{what} exposure margin"))
    for line_time_ns, floor in zip(law.line_times_ns, floors):
        buf += _CAMERA_MAP_LAW_MODE.pack(_u(line_time_ns, 32, f"{what} line time"),
                                         _u(floor, 32, f"{what} frame length floor"))
    return buf


def _camera_map_modes(cam: CamFacts, law, modes: List[str], triggers, floors, default: str) -> bytes:
    """The mode table, one row per mode. The Bayer order of each capture
    row comes by its geometry and depth: a host without a boot-time table
    reads the pixel format from the camera map."""
    what = f"{cam.name} camera map"
    capture = cam.raw("capture") or {}
    phases = {(int(row["width"]), int(row["height"]), int(row["bit_depth"])):
              PIXEL_PHASES.index(str(row["pixel_phase"]))
              for row in (capture.get("table") or [])
              if str(row.get("pixel_phase")) in PIXEL_PHASES}
    buf = b""
    for value, name in enumerate(modes):
        mode = cam.modes[name]
        geo, mipi = mode["geometry"], mode["mipi"]
        # The row states its stream by the code alone: the facts' depth is the code's sample depth.
        code = mode_data_type(str(mipi["data_type"]), f"{what}: {name}", geo["bit_depth"])
        phase = phases.get((int(geo["width"]), int(geo["height"]), int(geo["bit_depth"])), 0xFF)
        buf += mode_entry(
            _u(geo["width"], 16, f"{name} width"), _u(geo["height"], 16, f"{name} height"),
            _u(geo["lanes"], 8, f"{name} lanes"),
            _u(geo["rate_mbps"], 16, f"{name} rate_mbps"), code,
            _mode_flags(cam, mipi, name == default, triggers),
            _u(rate_ceiling(floors[value], law.line_times_ns[value]), 32, f"{name} max fps"),
            value, phase)
    return buf


def _mode_flags(cam: CamFacts, mipi, is_default: bool, triggers) -> int:
    """A mode row's flags: the default, and the trigger conversions where
    the sensor takes a trigger on that mode's input and the program offers
    a conversion."""
    sync = cam.raw("sync") or {}
    triggerable = bool(mipi.get("trigger_input")) and bool(sync.get("takes_trigger")) and bool(triggers)
    return ((NxsMap.MODE_FLAG_DEFAULT if is_default else 0)
            | (NxsMap.MODE_FLAG_TRIGGERABLE if triggerable else 0))


def _camera_map_tail(cam: CamFacts, bound_ms, what: str) -> bytes:
    """The three bounds, the RUN bound with the configure's read of the
    head's part added, then the part probe that closes the record."""
    bounds = list(bound_ms or (0, 0, 0))
    if bound_ms:
        bounds[1] += _part_ms(cam)
    return _CAMERA_MAP_BOUND.pack(*(_u(ms, 16, f"{what} bound") for ms in bounds)) + _encode_part(cam)

#: The longest one transfer of a part probe takes, a short register write or
#: read at the slowest pod bus rate, 100 kHz, rounded up with its margin.
_PART_TRANSFER_MS = 1


def _part_ms(cam: CamFacts) -> int:
    """How long a configure's read of the head's part takes, which the RUN
    bound carries: the read, and with a wake its two writes and their two
    settles; 0 for a facts file that declares no probe."""
    probe = cam.raw("part")
    if not probe:
        return 0
    wake = probe.get("wake")
    if not wake:
        return _PART_TRANSFER_MS

    return 3 * _PART_TRANSFER_MS + 2 * int(wake["settle_ms"])


def _encode_part(cam: CamFacts) -> bytes:
    """The part probe that closes the CAMERA_MAP record: the facts' `part`
    section, the register the pod reads the part from, its mask, the wake
    around the read and the part each code names; one zero byte for a
    facts file that declares none."""
    probe = cam.raw("part")
    if not probe:
        return _CAMERA_MAP_PART_COUNT.pack(0)
    what = f"{cam.name} part probe"
    decode = probe["decode"]
    if len(decode) > NxsMap.PART_CODES_MAX:
        raise RecordError(f"{what}: {len(decode)} codes, the NXS Pod reads {NxsMap.PART_CODES_MAX}")
    try:
        addr, width, order = _register_spec(cam, str(probe["reg"]))
    except KeyError:
        raise RecordError(f"{what} reads an undeclared register {probe['reg']!r}") from None
    full = (1 << (8 * width)) - 1
    buf = bytearray(_CAMERA_MAP_PART_COUNT.pack(len(decode)))
    buf += _CAMERA_MAP_PART_REG.pack(_u(addr, 16, f"{what} addr"), width, order,
                                     _u(to_int(probe.get("mask", full)), 32, f"{what} mask"))
    wake = probe.get("wake")
    if wake:
        try:
            w_addr, w_width, w_order = _register_spec(cam, str(wake["reg"]))
        except KeyError:
            raise RecordError(f"{what} wakes the head through an undeclared register "
                              f"{wake['reg']!r}") from None
        buf += _CAMERA_MAP_PART_WAKE.pack(_u(w_addr, 16, f"{what} wake addr"), w_width, w_order,
                                          _u(to_int(wake["during"]), 32, f"{what} wake during"),
                                          _u(to_int(wake["after"]), 32, f"{what} wake after"),
                                          _u(int(wake["settle_ms"]), 16, f"{what} settle"))
    else:
        buf += _CAMERA_MAP_PART_WAKE.pack(_NONE_U16, 0, 0, 0, 0, 0)
    for code, word in decode.items():
        buf += _CAMERA_MAP_PART_CODE.pack(_u(to_int(code), 32, f"{what} code"), PARTS[str(word)])
    return bytes(buf)


def _decode_part(payload: bytes, pos: int) -> Tuple[Optional[Dict[str, Any]], int]:
    """The part probe at `pos` of a CAMERA_MAP record: its register and the
    wake's as (addr, width, order), the mask, the settle and the part word
    of each code; None for a record whose probe names no code."""
    count, pos = _unpack("B", payload, pos, "CAMERA_MAP part")
    if count == 0:
        return None, pos
    need = _CAMERA_MAP_PART_REG.size + _CAMERA_MAP_PART_WAKE.size + count * _CAMERA_MAP_PART_CODE.size
    if len(payload) < pos + need:
        raise RecordError("CAMERA_MAP part probe truncated")
    addr, width, order, mask = _CAMERA_MAP_PART_REG.unpack_from(payload, pos)
    pos += _CAMERA_MAP_PART_REG.size
    w_addr, w_width, w_order, during, after, settle = _CAMERA_MAP_PART_WAKE.unpack_from(payload, pos)
    pos += _CAMERA_MAP_PART_WAKE.size
    words = {int(code): word for word, code in PARTS.items()}
    decode: Dict[int, str] = {}
    for _ in range(count):
        code, part = _CAMERA_MAP_PART_CODE.unpack_from(payload, pos)
        pos += _CAMERA_MAP_PART_CODE.size
        if part not in words:
            raise RecordError(f"CAMERA_MAP part probe names part {part} for {code:#x}, "
                              f"which this tool does not know")
        decode[int(code)] = words[part]
    probe: Dict[str, Any] = {"reg": (addr, width, order), "mask": mask, "decode": decode}
    if w_addr != _NONE_U16:
        probe["wake"] = {"reg": (w_addr, w_width, w_order), "during": during, "after": after,
                         "settle_ms": settle}
    return probe, pos


def part_facts(probe: Dict[str, Any], registers: Dict[str, Any]) -> Dict[str, Any]:
    """A decoded part probe in the facts' shape: each register joins
    `registers` under the name already holding its address, width and
    order, else as `PART` and `PART_WAKE`; a mask of every bit is left
    out."""
    def named(spec, fallback: str) -> str:
        held = _register(*spec)
        known = next((name for name, reg in registers.items() if reg == held), None)
        if known is None:
            registers[fallback] = held
            known = fallback
        return known

    facts: Dict[str, Any] = {"reg": named(probe["reg"], "PART"), "decode": dict(probe["decode"])}
    if probe["mask"] != (1 << (8 * probe["reg"][1])) - 1:
        facts["mask"] = probe["mask"]
    wake = probe.get("wake")
    if wake:
        facts["wake"] = {"reg": named(wake["reg"], "PART_WAKE"), "during": wake["during"],
                         "after": wake["after"], "settle_ms": wake["settle_ms"]}
    return facts


def _decode_camera_map(payload: bytes) -> Dict[str, Any]:
    """The CAMERA_MAP record back: the mode count and the gain factor, the
    run-value indices by parameter name (None when absent), the law head,
    the law row of each mode and the mode rows."""
    head = _CAMERA_MAP_HEAD.size + _CAMERA_MAP_PARAMS.size + _CAMERA_MAP_LAW.size
    if len(payload) < head:
        raise RecordError("CAMERA_MAP record truncated")
    mode_count, g_factor = _CAMERA_MAP_HEAD.unpack_from(payload)
    pos = _CAMERA_MAP_HEAD.size
    indices = _CAMERA_MAP_PARAMS.unpack_from(payload, pos)
    pos += _CAMERA_MAP_PARAMS.size
    g_min, g_max, g_step, fl_max, e_min, e_margin = _CAMERA_MAP_LAW.unpack_from(payload, pos)
    pos += _CAMERA_MAP_LAW.size
    body = pos + mode_count * (_CAMERA_MAP_LAW_MODE.size + _CAMERA_MAP_MODE.size)
    if len(payload) != body and len(payload) < body + _CAMERA_MAP_BOUND.size:
        raise RecordError(f"CAMERA_MAP record of {len(payload)} B does not hold "
                          f"{mode_count} modes")
    law_modes: List[Dict[str, int]] = []
    for _ in range(mode_count):
        line_time_ns, floor = _CAMERA_MAP_LAW_MODE.unpack_from(payload, pos)
        pos += _CAMERA_MAP_LAW_MODE.size
        law_modes.append({"line_time_ns": line_time_ns, "frame_length_floor": floor})
    modes = [_camera_map_mode(m) for m in mode_entries(payload[pos:pos + mode_count * _CAMERA_MAP_MODE.size])]
    bound, part = _camera_map_close(payload, pos + mode_count * _CAMERA_MAP_MODE.size)
    return {"mode_count": mode_count, "gain_factor": g_factor,
            "gain": {"min": g_min, "max": g_max, "step": g_step},
            "exposure": {"min": e_min, "margin": e_margin},
            "frame_length": {"max": fl_max},
            "params": {name: (None if i == _NONE_U8 else i)
                       for name, i in zip(_CAMERA_MAP_PARAM_NAMES, indices)},
            "law_modes": law_modes, "modes": modes,
            "bound_ms": dict(zip(("apply", "run", "gate"), bound)), "part": part}


def _camera_map_mode(m: Dict[str, Any]) -> Dict[str, Any]:
    """One mode-table row of a CAMERA_MAP record, as its decode names it."""
    return {"width": m["width"], "height": m["height"], "bit_depth": m["bit_depth"],
            "pixel_bits": m["pixel_bits"], "lanes": m["lanes"], "rate_mbps": m["rate_mbps"],
            "data_type": data_type_name(m["data_type"]),
            "default": bool(m["flags"] & NxsMap.MODE_FLAG_DEFAULT),
            "triggerable": bool(m["flags"] & NxsMap.MODE_FLAG_TRIGGERABLE),
            "max_fps": m["max_fps_milli"] / 1000, "value": m["value"],
            "pixel_phase": PIXEL_PHASES[m["phase"]] if m["phase"] < len(PIXEL_PHASES) else None}


def _camera_map_close(payload: bytes, pos: int) -> Tuple[Tuple[int, ...], Optional[Dict[str, Any]]]:
    """What closes a CAMERA_MAP record after its mode table at `pos`: the
    bounds, (0, 0, 0) when absent, and the part probe, None when absent;
    RecordError for bytes past the probe."""
    bound = (0, 0, 0)
    part = None
    if pos < len(payload):
        bound = _CAMERA_MAP_BOUND.unpack_from(payload, pos)
        pos += _CAMERA_MAP_BOUND.size
    if pos < len(payload):
        part, pos = _decode_part(payload, pos)
    if pos != len(payload):
        raise RecordError(f"CAMERA_MAP record of {len(payload)} B carries {len(payload) - pos} B "
                          f"past its part probe")
    return bound, part
