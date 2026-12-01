# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Sony family's part of the cam trailer (`FamilyRecords`): the id its
LAWS record opens with, the timing facts a MODES row carries, its LAWS
payload, and the facts its kernel control rows give back under the
family's register names.

The LAWS payload is the facts file's `limits` behind a presence mask u16
(`LAW_FIELDS`, in bit order): inck_hz u32, integration_offset_us as ns
u32, min_integration_lines u16, gain_max u32, gain_reg_per_db (form u8:
0 a scalar, 1 a num/den pair; num u32, den u32), gain_hcg_reg_min u32,
min_fps x1000 u32, captured_waits (count u8, then per wait register len
u8 + name and value u16), shs_floor_regs (count u8, then indices u8 into
captured_waits), min_frame_length_delta (form u8: 1 one value u16, 2 a
table by readout kind: count u8, then len u8 + name and value u16),
frame_length_delta_const (a table by readout kind, the same shape),
fast_trigger (the chart: the output delay as ns u32 and lines u8, then
its wait registers and the exposure's as index lists into
captured_waits, count u8 + indices u8 each), mode_waits (count u8, then
per mode its index u8 and a wait table by name, the shape above). A
decoder reads the fields it knows and never looks past them, so a field
appended behind the known bits reaches an older tool as bytes it
ignores; a field inserted would not."""

from __future__ import annotations

import struct
from typing import Any, Dict, List, Sequence, Tuple

from nxs.camera import (CamFacts, DecodedControl, FamilyRecords, LawFamily, RecordError, record_fixed,
                        record_number, record_read_table, record_register, record_table, record_uint,
                        record_unpack)

from .sony_imx_laws import FREERUN

#: The facts key of each timing slot of a MODES row, in slot order.
MODE_TIMING = ("hmax", "vmax", "vmax_clean", "vmax_jump_threshold", "trigger_vmax",
               "min_frame_length", "framerate_cap", "exposure_us", "gain", "fps",
               "delta_kind", "vint_mode")
#: The bench operating points a mode's timing once carried: refused by the
#: encoder (a facts file states none), read past and dropped by the decoder.
RETIRED_TIMING = frozenset({"vmax_clean", "vmax_jump_threshold", "trigger_vmax",
                            "framerate_cap", "exposure_us", "gain"})
#: The facts' `limits` the LAWS payload carries, in presence-bit order: a
#: scalar's struct format, "n" for a number carried as nanoseconds, "q" for
#: one at x1000, "g" for the gain law, "w" for the wait table, "i" for the
#: floor's wait indices, "d" for a delta that is one value or a table, "t"
#: for a table by readout kind, "f" for the fast-trigger chart, "m" for the
#: modes' own waits.
LAW_FIELDS = (("inck_hz", "I"), ("integration_offset_us", "n"),
              ("min_integration_lines", "H"), ("gain_max", "I"),
              ("gain_reg_per_db", "g"), ("gain_hcg_reg_min", "I"),
              ("min_fps", "q"), ("captured_waits", "w"),
              ("shs_floor_regs", "i"), ("min_frame_length_delta", "d"),
              ("frame_length_delta_const", "t"), ("shs_floor", "H"),
              ("fast_trigger", "f"), ("mode_waits", "m"))
#: The presence mask the LAWS payload opens with.
LAWS_PRESENT = struct.Struct("<H")
#: The chart's two register lists, in wire order.
CHART_REG_LISTS = ("output_delay_regs", "exposure_regs")
DELTA_SCALAR = 1
DELTA_TABLE = 2

#: The register each kernel control row writes, by the family's register names.
CONTROL_REGISTERS: Dict[str, str] = {
    "group-hold": "REGHOLD", "gain": "GAIN", "exposure": "SHS",
    "frame-length": "VMAX", "line-length": "HMAX", "standby": "STANDBY",
    "start": "XMSTA", "trigger": "TRIGMODE", "vint-en": "VINT_EN",
    "sync-sel": "SYNCSEL", "test-pattern": "TESTPAT_EN",
    "black-level": "BLKLEVEL",
}
#: The register the test-pattern row's third parameter addresses.
TEST_PATTERN_SELECT = "TESTPAT_SEL"
#: The register the alive poll reads.
ALIVE_REGISTER = "STANDBY"
#: The register each block of the PROGRAM record writes.
PROGRAM_REGISTERS = {"adbit": "ADBIT_MONOSEL", "blklevel": "BLKLEVEL"}
#: The kernel's trigger control slots, in order, and VINT_EN's two
#: interrupt bits (the family datasheet's V-interrupt enable register).
TRIGGER_SLOTS = (FREERUN, "fast", "sequential")
VINT_BITS = 0x03


def encode_laws(cam: CamFacts) -> bytes:
    """The LAWS payload: the facts' `limits` (`LAW_FIELDS`) and each mode's
    own waits, behind the presence mask."""
    limits = cam.limits
    present = 0
    body = bytearray()
    waits = list((limits.get("captured_waits") or {}).items())
    names = [k for k, _ in waits]
    # A mode's own waits ride the LAWS record by the mode's index, so an
    # older tool's MODES decoder never meets them.
    mode_waits = []
    for index, name in enumerate(cam.program_modes()):
        own = (cam.modes[name].get("timing") or {}).get("waits")
        if isinstance(own, dict):
            mode_waits.append((index, own))
    for bit, (key, fmt) in enumerate(LAW_FIELDS):
        value = mode_waits if key == "mode_waits" else limits.get(key)
        if value is None or (key == "mode_waits" and not value):
            continue
        present |= 1 << bit
        body += _encode_field(fmt, value, names, f"{cam.name} limits.{key}")
    return LAWS_PRESENT.pack(present) + bytes(body)


def _encode_field(fmt: str, value: Any, names: List[str], what: str) -> bytes:
    """One LAWS field in its format; `names` are the captured waits' registers."""
    encode = _ENCODERS.get(fmt)
    if encode:
        return encode(value, names, what)
    return struct.pack("<" + fmt, record_uint(value, {"H": 16, "I": 32}[fmt], what))


def _encode_ns(value: Any, _names: List[str], what: str) -> bytes:
    return struct.pack("<I", record_uint(round(float(value) * 1000), 32, what))


def _encode_fixed(value: Any, _names: List[str], what: str) -> bytes:
    return struct.pack("<I", record_fixed(value, what))


def _encode_ratio(value: Any, _names: List[str], what: str) -> bytes:
    """A scalar, or a num/den pair, behind its form byte."""
    pair = isinstance(value, (list, tuple))
    num, den = (value[0], value[1]) if pair else (value, 1)
    return struct.pack("<BII", 1 if pair else 0, record_uint(num, 32, what), record_uint(den, 32, what))


def _encode_table(value: Any, _names: List[str], what: str) -> bytes:
    return record_table(dict(value).items(), what)


def _encode_chart(value: Any, names: List[str], what: str) -> bytes:
    """The fast-trigger chart: the output delay, then its register lists."""
    chart = dict(value)
    body = struct.pack("<IB", record_uint(round(float(chart["output_delay_us"]) * 1000), 32, what),
                       record_uint(chart["output_delay_lines"], 8, what))
    return body + b"".join(_wait_indices(chart.get(key) or [], names, what) for key in CHART_REG_LISTS)


def _encode_mode_waits(value: Any, _names: List[str], what: str) -> bytes:
    body = bytearray(struct.pack("<B", record_uint(len(value), 8, what)))
    for index, table in value:
        body += struct.pack("<B", record_uint(index, 8, what)) + record_table(table.items(), what)
    return bytes(body)


def _encode_delta(value: Any, _names: List[str], what: str) -> bytes:
    """A table by readout kind, or one value, behind its form byte."""
    if isinstance(value, dict):
        return struct.pack("<B", DELTA_TABLE) + record_table(value.items(), what)
    return struct.pack("<BH", DELTA_SCALAR, record_uint(value, 16, what))


def _wait_indices(regs, names: List[str], what: str) -> bytes:
    """A register list as indices into the captured waits: count u8, then
    one index u8 per register."""
    buf = bytearray(struct.pack("<B", record_uint(len(regs), 8, what)))
    for reg in regs:
        if str(reg) not in names:
            raise RecordError(f"{what}: {reg!r} is not a captured wait register")
        buf += struct.pack("<B", names.index(str(reg)))
    return bytes(buf)


def _read_wait_indices(payload: bytes, pos: int, names: List[str]) -> Tuple[List[str], int]:
    count, pos = record_unpack("B", payload, pos, "LAWS")
    regs = []
    for _ in range(count):
        i, pos = record_unpack("B", payload, pos, "LAWS")
        if i >= len(names):
            raise RecordError("LAWS names a wait register it does not carry")
        regs.append(names[i])
    return regs, pos


def decode_laws(payload: bytes) -> Tuple[Dict[str, Any], List[Tuple[int, Dict[str, int]]]]:
    """`(limits, mode waits)`: the declared limits the LAWS payload carries,
    and the own waits of each mode that declares them, by the mode's
    index."""
    if len(payload) < LAWS_PRESENT.size:
        raise RecordError("LAWS record truncated")
    (present,) = LAWS_PRESENT.unpack_from(payload)
    pos = LAWS_PRESENT.size
    limits: Dict[str, Any] = {}
    names: List[str] = []
    mode_waits: List[Tuple[int, Dict[str, int]]] = []
    for bit, (key, fmt) in enumerate(LAW_FIELDS):
        if not present & (1 << bit):
            continue
        read = _DECODERS.get(fmt)
        value, pos = read(payload, pos, names) if read else record_unpack(fmt, payload, pos, "LAWS")
        if fmt == "m":
            mode_waits += value
            continue
        limits[key] = value
        if fmt == "w":
            names = list(value)
    return limits, mode_waits


def _read_fixed(payload: bytes, pos: int, _names: List[str]) -> Tuple[Any, int]:
    fixed, pos = record_unpack("I", payload, pos, "LAWS")
    return record_number(fixed), pos


def _read_ratio(payload: bytes, pos: int, _names: List[str]) -> Tuple[Any, int]:
    form, pos = record_unpack("B", payload, pos, "LAWS")
    num, pos = record_unpack("I", payload, pos, "LAWS")
    den, pos = record_unpack("I", payload, pos, "LAWS")
    return ([num, den] if form else num), pos


def _read_table(payload: bytes, pos: int, _names: List[str]) -> Tuple[Dict[str, int], int]:
    return record_read_table(payload, pos, "LAWS")


def _read_mode_waits(payload: bytes, pos: int, _names: List[str]) -> Tuple[List[Tuple[int, Dict[str, int]]], int]:
    count, pos = record_unpack("B", payload, pos, "LAWS")
    out = []
    for _ in range(count):
        index, pos = record_unpack("B", payload, pos, "LAWS")
        table, pos = record_read_table(payload, pos, "LAWS")
        out.append((index, table))
    return out, pos


def _read_delta(payload: bytes, pos: int, _names: List[str]) -> Tuple[Any, int]:
    form, pos = record_unpack("B", payload, pos, "LAWS")
    if form == DELTA_TABLE:
        return record_read_table(payload, pos, "LAWS")
    return record_unpack("H", payload, pos, "LAWS")


def _read_chart(payload: bytes, pos: int, names: List[str]) -> Tuple[Dict[str, Any], int]:
    """The fast-trigger chart at `pos`: the output delay, then its wait
    registers and the exposure's."""
    ns, pos = record_unpack("I", payload, pos, "LAWS")
    lines, pos = record_unpack("B", payload, pos, "LAWS")
    chart: Dict[str, Any] = {"output_delay_us": record_number(ns), "output_delay_lines": lines}
    for key in CHART_REG_LISTS:
        regs, pos = _read_wait_indices(payload, pos, names)
        if regs or key == CHART_REG_LISTS[0]:
            chart[key] = regs
    return chart, pos


#: The encoder and the decoder of each LAWS field format past a plain
#: struct format: x1000 ns, x1000 fixed point, a ratio, a wait table, wait
#: indices, the chart, the mode waits, a delta and a table by readout kind.
_ENCODERS = {"n": _encode_ns, "q": _encode_fixed, "g": _encode_ratio, "w": _encode_table,
             "i": _wait_indices, "f": _encode_chart, "m": _encode_mode_waits, "d": _encode_delta,
             "t": _encode_table}
_DECODERS = {"n": _read_fixed, "q": _read_fixed, "g": _read_ratio, "w": _read_table,
             "i": _read_wait_indices, "f": _read_chart, "m": _read_mode_waits, "d": _read_delta,
             "t": _read_table}


def decode_facts(doc: Dict[str, Any], rows: Sequence[DecodedControl]) -> None:
    """The facts the control rows give back: each row's register under the
    family's name, and the trigger presets, the sync roles and the test
    pattern from the trigger, sync and test-pattern rows. The limits ride
    the LAWS record."""
    registers = doc["registers"]
    for name, addr, width, order, _form, _params in rows:
        registers[CONTROL_REGISTERS[name]] = record_register(addr, width, order)
    by_name = {name: (addr, width, order, form, params)
               for name, addr, width, order, form, params in rows}
    if "trigger" in by_name and "vint-en" in by_name:
        trigmodes = by_name["trigger"][4]
        vints = by_name["vint-en"][4]
        # The kernel row carries whole registers: the default mode's
        # VINT_EN field over each preset's two interrupt bits. A default
        # mode that declares its field gives the bits back.
        default = doc["modes"][doc["default_mode"]]
        if (default.get("timing") or {}).get("vint_mode") is not None:
            vints = [v & VINT_BITS for v in vints]
        doc["trigger"] = {slot: {"trigmode": trigmodes[i], "vint_en": vints[i]}
                          for i, slot in enumerate(TRIGGER_SLOTS)}
    if "sync-sel" in by_name:
        params = by_name["sync-sel"][4]
        doc["sync"] = {"syncsel": {"master": params[0], "slave": params[1]}}
    if "test-pattern" in by_name:
        _addr, _width, _order, _form, params = by_name["test-pattern"]
        reg = CONTROL_REGISTERS["test-pattern"]
        registers[TEST_PATTERN_SELECT] = record_register(params[2], 1, 0)
        doc["test_pattern"] = {"enable": {reg: params[1]},
                               "disable": {reg: params[0]},
                               "select": TEST_PATTERN_SELECT, "codes": {}}


RECORDS = FamilyRecords(name="sony_imx", laws_id=LawFamily.SONY_IMX, encode_laws=encode_laws,
                        decode_laws=decode_laws, decode_facts=decode_facts,
                        mode_timing=MODE_TIMING, retired_timing=RETIRED_TIMING,
                        alive_register=ALIVE_REGISTER, program_registers=PROGRAM_REGISTERS)
