"""The PARAMS record: a personality's parameters as fixed rows, one format
for a click personality and a cam personality alike. A door serves the
rows in its description as the record carries them. The row layout is
`RowField` in constants/nxs_map.yaml. An enum row whose values do not fit
the row inline sets `ROW_TYPE_LIST`, and a ROW_VALUES record after the
PARAMS record carries them all. Each row carries how it reads, which the
PRESENTATION record beside it holds (`nxs.records.present`)."""

from __future__ import annotations

import dataclasses
import math
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap, NxsDriverImage, Personality
from nxs.records.fields import LINE_TIME_PARAM, PARAMS, ROW_VALUES, TRIGGER_OFFSET_PARAM, RecordError, _u
from nxs.records.present import RowPresentation, encode_presentation

ParamId = NxsMap.ParamId
ParamKind = NxsDriverImage.ParamKind
#: The kinds a row names: every other byte, the retired 3 among them, a reader refuses.
_ROW_KINDS = frozenset({ParamKind.APPLY, ParamKind.RUN, ParamKind.GATE})
#: `RowField::FLAGS` bit 1, reserved: it reads 0, and a reader refuses a row that sets it.
_ROW_FLAG_RESERVED = 1 << 1
#: A compiled parameter's kind by the name the DSL gives it: `ParamKind` in lower case.
_KINDS = {name.lower(): number for number, name in ParamKind._NAMES.items()}

#: The names of a stream row's values, standby and streaming.
STREAM_LABELS = ("off", "on")
#: How a `PART` row's values read, `SensorPart` order: the words a declaration names a part by.
PART_LABELS = ("unknown", "color", "mono")
#: One row: name, unit, id, type, kind, flags, count, default, values.
ROW = struct.Struct("<16s6sHBBBBI32s")
assert ROW.size == NxsMap.ROW_SIZE
_ENUM_VALUE = struct.Struct("<H")
_WIDE_VALUE = struct.Struct("<I")
_RANGE = struct.Struct("<III")
#: A range row's `FRESH_MS`, a u16 LE at `ROW_FRESH_MS_AT` of the row.
_FRESH = struct.Struct("<H")
_FRESH_AT = NxsMap.ROW_FRESH_MS_AT - NxsMap.RowField.VALUES
assert _FRESH_AT == _RANGE.size
#: A range row's device-read bounds: the run value of its minimum, then of
#: its maximum, each its index plus one, 0 for the row's own bound.
_BOUNDS = struct.Struct("<BB")
_BOUNDS_AT = NxsMap.ROW_BOUND_MIN_AT - NxsMap.RowField.VALUES
assert _BOUNDS_AT == _FRESH_AT + _FRESH.size and NxsMap.ROW_BOUND_MAX_AT == NxsMap.ROW_BOUND_MIN_AT + 1
#: A custom APPLY range row's staged run value, its index plus one, 0 for none.
_CUSTOM = struct.Struct("<B")
_CUSTOM_AT = NxsMap.ROW_CUSTOM_RUN_AT - NxsMap.RowField.VALUES
assert _CUSTOM_AT == _BOUNDS_AT + _BOUNDS.size
#: A ROW_VALUES record's head: the row's index in its PARAMS record and the value count.
_LIST_HEAD = struct.Struct("<HH")
#: Sign-extend a u32 cell of a signed row.
_SIGN_BIT = 1 << 31


@dataclasses.dataclass(frozen=True)
class Parameter:
    """One parameter as the row describes it. An enum row lists its values;
    a range row's `values` are its min, max and step. `present` is how the
    row reads, its own unit at exponent 0 when None; a decoded row has
    none, the PRESENTATION record holds it. `fresh_ms` is an APPLY range
    row's freshness window, 0 for none: while the gate is open the host
    commits the row again within it, else the device parks its GATE row.
    `bound_min` and `bound_max` are the run values a range row's program
    stores the device-read bounds in, by index, None for the row's own
    bound: after a run the camera map paints `MIN` and `MAX` from them.
    `custom_run` is the run value a custom APPLY range row's commit stages
    with no law, by index, None for a row that stages none."""

    name: str
    unit: str
    id: int
    kind: int
    values: Tuple[int, ...]
    default: int
    is_range: bool
    is_signed: bool = False
    is_read_only: bool = False
    is_graph: bool = False
    present: Optional[RowPresentation] = dataclasses.field(default=None, compare=False)
    fresh_ms: int = 0
    bound_min: Optional[int] = None
    bound_max: Optional[int] = None
    custom_run: Optional[int] = None


def fixed_row(name: str, value: int, label: Optional[str] = None, unit: str = "",
              show: Optional[Tuple[str, int]] = None) -> Parameter:
    """A row that takes one value: a port's attribute its block's facts fix,
    `label` naming the value, `show` the `(unit, exponent)` it reads in."""
    shown_unit, exponent = show if show is not None else (unit, 0)
    return Parameter(name=name, unit=unit, id=ParamId.CUSTOM, kind=ParamKind.RUN, values=(int(value),),
                     default=int(value), is_range=False,
                     present=RowPresentation(unit=shown_unit, exponent=exponent,
                                             labels=(label,) if label is not None else None))


def named_row(name: str, words: Sequence[str]) -> Parameter:
    """A row that takes one of `words`, each value its index, the first unset."""
    return Parameter(name=name, unit="", id=ParamId.CUSTOM, kind=ParamKind.RUN, values=tuple(range(len(words))),
                     default=0, is_range=False, present=RowPresentation(unit="", exponent=0, labels=tuple(words)))


def encode_rows(rows: Sequence[Parameter], what: str) -> bytes:
    """The PARAMS payload: the rows back to back, `MAX_PARAMS` at most. A
    name names one row, and a standard id is one row's: a host sets a row
    by its name and maps an id to its one control. An enum row whose values
    do not fit inline is a list row, its values in `row_value_records`. A
    personality with a row that carries a freshness window serves a GATE
    row, which the device parks when the window runs out."""
    if len(rows) > NxsDriverImage.MAX_PARAMS:
        raise RecordError(f"{what}: {len(rows)} parameters, a personality declares "
                          f"{NxsDriverImage.MAX_PARAMS} at most")
    for label, keys in (("rows named", [row.name for row in rows]),
                        ("rows of id", [ParamId._NAMES.get(row.id, row.id) for row in rows
                                        if row.id != ParamId.CUSTOM])):
        twice = sorted({str(key) for key in keys if keys.count(key) > 1})
        if twice:
            raise RecordError(f"{what}: two {label} {', '.join(twice)}")
    windowed = [row.name for row in rows if row.fresh_ms]
    if windowed and not any(row.kind == ParamKind.GATE for row in rows):
        raise RecordError(f"{what}: {', '.join(windowed)} carry a freshness window, and a personality "
                          f"with one serves a GATE row the device parks when it runs out")
    return b"".join(_encode_row(row, what) for row in rows)


def row_value_records(rows: Sequence[Parameter], what: str) -> List[Tuple[int, bytes]]:
    """The ROW_VALUES records of `rows`, one per enum row whose values do
    not fit the row inline: more than `ROW_VALUES_MAX`, or more than
    `ROW_WIDE_VALUES_MAX` when one passes 16 bits. Each names the row by
    its index in the PARAMS record."""
    records = []
    for index, row in enumerate(rows):
        if _is_list(row):
            where = f"{what} {row.name}"
            values = b"".join(_WIDE_VALUE.pack(_u(v, 32, f"{where} value")) for v in row.values)
            records.append((ROW_VALUES, _LIST_HEAD.pack(index, len(row.values)) + values))
    return records


def decode_row_values(payload: bytes) -> Tuple[int, Tuple[int, ...]]:
    """A ROW_VALUES payload back to the row's index and its values."""
    if len(payload) < _LIST_HEAD.size:
        raise RecordError(f"ROW_VALUES record of {len(payload)} B holds no head")
    index, count = _LIST_HEAD.unpack_from(payload)
    if len(payload) != _LIST_HEAD.size + _WIDE_VALUE.size * count:
        raise RecordError(f"ROW_VALUES record of row {index} counts {count} values in "
                          f"{len(payload)} B")
    return index, tuple(_WIDE_VALUE.unpack_from(payload, _LIST_HEAD.size + _WIDE_VALUE.size * i)[0]
                        for i in range(count))


def decode_rows(payload: bytes, lists: Sequence[bytes] = ()) -> List[Parameter]:
    """The PARAMS payload back to its rows, each list row's values from
    its ROW_VALUES record in `lists`. RecordError for a list row without
    its record, a record that names no list row, or a second record of
    one row."""
    if len(payload) % ROW.size:
        raise RecordError(f"PARAMS record of {len(payload)} B is not whole "
                          f"{ROW.size}-byte rows")
    rows = [_decode_row(payload[pos:pos + ROW.size]) for pos in range(0, len(payload), ROW.size)]
    listed: Dict[int, Tuple[int, ...]] = {}
    for index, values in (decode_row_values(p) for p in lists):
        if index in listed:
            raise RecordError(f"ROW_VALUES names row {index} twice")
        listed[index] = values
    for index, values in listed.items():
        if index >= len(rows) or not payload[index * ROW.size + NxsMap.RowField.TYPE] & NxsMap.ROW_TYPE_LIST:
            raise RecordError(f"ROW_VALUES names row {index}, which is no list row of its PARAMS")
        rows[index] = dataclasses.replace(rows[index], values=values)
    for index in range(len(rows)):
        if payload[index * ROW.size + NxsMap.RowField.TYPE] & NxsMap.ROW_TYPE_LIST and index not in listed:
            raise RecordError(f"PARAMS row {rows[index].name!r} lists its values in a ROW_VALUES "
                              f"record its trailer does not carry")
    return rows


def param_rows(records: Sequence[Tuple[int, bytes]]) -> List[Parameter]:
    """The PARAMS rows a trailer carries, each list row's values from its
    ROW_VALUES record; none when it carries no PARAMS record."""
    by_type = {int(t): bytes(p) for t, p in records}
    return decode_rows(by_type.get(PARAMS, b""), [bytes(p) for t, p in records if int(t) == ROW_VALUES])


def click_rows(params: Sequence[Any], what: str) -> List[Parameter]:
    """The rows of compiled parameters in table order: a sampling
    personality's whole table, so row i is parameter i, or an NXS Hub or host
    program's public parameters. A row carries the standard id its parameter
    declares, and the one GATE row, the stream row the compiler adds, is
    `ParamId.STREAM`. A row reads in its parameter's `show`, else in its own
    unit at exponent 0, with its parameter's value names."""
    rows = []
    for p in params:
        is_range = p.param_type == "range"
        values = [int(v) for v in p.values]
        if is_range:
            values = values[:2] + [values[2] if len(values) > 2 else 1]
        kind = _KINDS.get(p.kind, ParamKind.RUN)
        pid = ParamId.STREAM if kind == ParamKind.GATE else int(p.id)
        present = RowPresentation(unit=p.show.unit if p.show else (p.unit or ""),
                                  exponent=p.show.exponent if p.show else 0, labels=p.labels)
        rows.append(Parameter(name=p.name, unit=p.unit or "", id=pid, kind=kind,
                              values=tuple(values), default=int(p.default), is_range=is_range,
                              present=present))
    return rows


def encode_presentation_rows(rows: Sequence[Parameter], what: str) -> bytes:
    """The PRESENTATION payload of `rows`, an entry per row in row order:
    each row's presentation, else its own unit at exponent 0. RecordError
    for a row whose names do not count its values."""
    entries = []
    for row in rows:
        present = row.present or RowPresentation(unit=row.unit, exponent=0)
        if present.labels is not None and len(present.labels) != _value_count(row):
            raise RecordError(f"{what} {row.name}: {len(present.labels)} names for "
                              f"{_value_count(row)} values")
        entries.append(present)
    return encode_presentation(entries, f"{what} presentation")


def camera_rows(facts, law, staging: Dict[str, Optional[int]], triggers: Sequence[int],
                free_run: int, default_mode: int, mode_count: int,
                line_span: Optional[Sequence[int]] = None,
                trigger_names: Optional[Dict[int, str]] = None,
                mode_names: Optional[Sequence[str]] = None,
                custom: Sequence[Tuple[int, Any]] = (),
                trigger_offset: Optional[Tuple[int, Any]] = None) -> List[Parameter]:
    """The public rows of a cam personality, from its apply law: the
    exposure, the rate and the gain always; the black level and the flips
    when the law names their register or the head serves them; the
    trigger when the sensor takes one and the program converts it; the
    stream gate when the law has one; the mode when the program stages a
    mode switch, and the graph's line with it when the program stages a
    line time, over `line_span`, the declared line's `[min, max]` in
    nanoseconds; the temperature when the law reads it; the part,
    read-only, when the facts declare a part probe or a chromacity; then a
    custom APPLY range row per `custom` entry, `(run value index,
    parameter)`, which stages that run value with no law; then the trigger
    offset, read-only, when `trigger_offset`, `(run value index,
    parameter)`, names the run value the program stores it in. A range row's
    span is the widest over the modes: the device paints each mode's own
    span in `MIN` and `MAX`. The rate row's maximum is the fastest mode's
    ceiling as the law paints it (`rate_ceiling`), the value the mode
    table's `FPS_MAX_MILLI` carries. A native head's exposure range and its
    longest frame are the microseconds its facts state, which no line
    rounds; its exposure default is held in lines, as the device paints
    the default row's shortest frame. `free_run` is the trigger value that stops a conversion.
    Every row carries how it reads: the exposure in microseconds, the rate
    in frames per second, the gain in decibels, the temperature in
    degrees, the trigger by the conversion `trigger_names` names for each
    value, the mode by `mode_names` in table order, the stream by
    `STREAM_LABELS` and a custom row by its parameter's `show` and `labels`."""
    what = f"{facts.name} parameters"
    floors = law_floors(law, len(law.line_times_ns))
    exposure, period_max = _exposure_row(facts, law, floors, default_mode, what)
    return [exposure, _rate_row(law, floors, default_mode, period_max, what), _gain_row(facts, law, what),
            *_register_rows(law, staging, what),
            *_gate_rows(facts, law, staging, triggers, free_run, trigger_names, what),
            *_mode_rows(law, staging, mode_count, default_mode, line_span, mode_names, what),
            *_read_rows(facts, law, what), *_custom_rows(custom, what), *_offset_rows(trigger_offset, what)]


def law_floors(law, count: int) -> Tuple[int, ...]:
    """Each of `count` modes' frame floor in lines: the law's own per mode
    where it states one each, else the one floor its apply clamps every
    mode to."""
    floors = tuple(law.frame_length_floors)

    return floors if len(floors) == count else (law.frame_length_min,) * count


def _exposure_row(facts, law, floors: Sequence[int], default_mode: int, what: str) -> Tuple[Parameter, int]:
    """The exposure row, and the longest frame period in microseconds the
    rate row's floor is."""
    lines = law.line_times_ns
    if law.frame_periods_min_us:
        period_max = law.frame_period_max_us
        exposure_min, margin_us = law.exposure_min_us, law.exposure_margin_us
        exposure_max = max(0, period_max - margin_us)
    else:
        period_max = _u32(law.frame_length_max * max(lines) // 1000)
        exposure_min = math.ceil(law.exposure_min * min(lines) / 1000)
        exposure_max = _u32(max(0, law.frame_length_max - law.exposure_margin) * max(lines) // 1000)
    # The device's rounding, a native head's too, which counts its microseconds in lines: the
    # frame's lines less the margin, rounded down. The `MAX` a configure paints is this.
    frame_exposure = (max(0, floors[default_mode] - law.exposure_margin)
                      * lines[default_mode] // 1000)
    # The default is the declared one held to the exposure the default row's shortest frame
    # (the one a configure runs) leaves past the margin, so the configure applies it as it is.
    default_us = int(_capture(facts, "exposure").get("default_us", exposure_min))
    default_us = max(exposure_min, min(default_us, frame_exposure))
    return _range("exposure", "us", ParamId.EXPOSURE_US, ParamKind.APPLY,
                  exposure_min, exposure_max, 1, default_us, what), period_max


def _capture(facts, key: str) -> Dict[str, Any]:
    """The facts' `capture.<key>` section, empty where they state none."""
    return (facts.raw("capture") or {}).get(key) or {}


def _rate_row(law, floors: Sequence[int], default_mode: int, period_max: int, what: str) -> Parameter:
    """The rate row: the longest frame is the lowest rate, in milli-frames
    per second, and the fastest mode's ceiling the highest, as the device
    paints them."""
    ceilings = [rate_ceiling(floor, line) for floor, line in zip(floors, law.line_times_ns)]
    return _range("fps", "mfps", ParamId.FRAME_RATE_MFPS, ParamKind.APPLY,
                  mfps_of_us(period_max), max(ceilings), 1, ceilings[default_mode], what,
                  present=RowPresentation("fps", -3))


def _gain_row(facts, law, what: str) -> Parameter:
    """The gain row in millidecibels, from the law's capture units."""
    def mdb(units: int) -> int:
        return round(int(units) * 1000 / law.gain_factor)

    gain_default = max(0, int(_capture(facts, "gain").get("default", law.gain_min)))
    return _range("gain", "mdB", ParamId.GAIN_MDB, ParamKind.APPLY,
                  mdb(law.gain_min), mdb(law.gain_max), mdb(law.gain_step),
                  mdb(gain_default), what, present=RowPresentation("dB", -3))


def _register_rows(law, staging: Dict[str, Optional[int]], what: str) -> List[Parameter]:
    """The black level and the flips, each where the law names its register
    and the program stages it, or the head serves it."""
    rows = []
    if ((law.black_level is not None and staging["black_level"] is not None)
        or "black_level" in law.serves):
        rows.append(_range("black_level", "DN", ParamId.BLACK_LEVEL_DN, ParamKind.APPLY,
                           law.black_level_min, law.black_level_max, 1, law.black_level_min,
                           what))
    if (law.flips is not None and staging["flips"] is not None) or "flips" in law.serves:
        flips = NxsMap.FLIP_X | NxsMap.FLIP_Y
        rows.append(_enum("flips", ParamId.FLIPS, ParamKind.APPLY, range(flips + 1), 0, what))
    return rows


def _gate_rows(facts, law, staging: Dict[str, Optional[int]], triggers: Sequence[int], free_run: int,
               trigger_names: Optional[Dict[int, str]], what: str) -> List[Parameter]:
    """The trigger, when the sensor takes one and the program converts it,
    and the stream gate, when the law has one."""
    sync = facts.raw("sync") or {}
    rows = []
    if bool(sync.get("takes_trigger")) and bool(triggers) and staging["trigger"] is not None:
        names = tuple((trigger_names or {}).get(int(v), str(v)) for v in triggers)
        rows.append(_enum("trigger", ParamId.TRIGGER, ParamKind.RUN, triggers, free_run,
                          what, labels=names))
    if law.stream_gate:
        rows.append(_enum("stream", ParamId.STREAM, ParamKind.GATE, (0, 1), 0, what,
                          labels=STREAM_LABELS))
    return rows


def _mode_rows(law, staging: Dict[str, Optional[int]], mode_count: int, default_mode: int,
               line_span: Optional[Sequence[int]], mode_names: Optional[Sequence[str]],
               what: str) -> List[Parameter]:
    """The mode, when the program stages a mode switch, and the graph's
    line with it, a pair's longest line, which a configure stages over the
    mode's own. The graph's owner sets it from the rig's facts."""
    if staging["mode"] is None or staging["frame_period"] is None:
        return []
    rows = [_enum("mode", ParamId.MODE, ParamKind.RUN, range(mode_count), default_mode,
                  what, labels=None if mode_names is None else tuple(mode_names))]
    if staging["line_time"] is not None and line_span:
        graph = _range(LINE_TIME_PARAM, "ns", ParamId.LINE_TIME_NS, ParamKind.RUN,
                       int(line_span[0]), int(line_span[-1]), 1, law.line_times_ns[default_mode], what)
        rows.append(dataclasses.replace(graph, is_graph=True))
    return rows


def _read_rows(facts, law, what: str) -> List[Parameter]:
    """The rows the device paints: the temperature when the law reads it,
    and the part when the facts declare a part probe or a chromacity. The
    part reads UNKNOWN until a read names one, so a host tells a read part
    from the declared one."""
    rows = []
    if law.temperature is not None or "temperature" in law.serves:
        rows.append(Parameter(name="temperature", unit="dC", id=ParamId.TEMPERATURE_DC,
                              kind=ParamKind.APPLY, values=(-32768, 32767, 1),
                              default=_signed(NxsMap.ROW_UNREAD, True), is_range=True,
                              is_signed=True, is_read_only=True,
                              present=RowPresentation("C", -1)))
    chromacity = (facts.raw("meta") or {}).get("chromacity")
    if facts.raw("part") or chromacity is not None:
        part = _enum("part", ParamId.PART, ParamKind.APPLY, range(len(PART_LABELS)),
                     Personality.SensorPart.UNKNOWN, what, labels=PART_LABELS)
        rows.append(dataclasses.replace(part, is_read_only=True))
    return rows


def _custom_rows(custom: Sequence[Tuple[int, Any]], what: str) -> List[Parameter]:
    """A custom APPLY range row per `(run value index, parameter)`: the
    parameter's row as a click personality's reads, staging that run value."""
    rows = click_rows([param for _index, param in custom], what)
    return [dataclasses.replace(row, custom_run=index) for (index, _param), row in zip(custom, rows)]


def _offset_rows(offset: Optional[Tuple[int, Any]], what: str) -> List[Parameter]:
    """The trigger offset when the program stores it: a read-only row over
    its run value's span, which names that run value at both device-read
    bounds, so a run paints `MIN` and `MAX` with it."""
    if offset is None:
        return []
    index, param = offset
    lo, hi = (int(v) for v in param.values[:2])
    row = _range(TRIGGER_OFFSET_PARAM, "ns", ParamId.TRIGGER_OFFSET_NS, ParamKind.APPLY, lo, hi, 1,
                 int(param.default), what)

    return [dataclasses.replace(row, is_read_only=True, bound_min=index, bound_max=index)]


def _range(name: str, unit: str, pid: int, kind: int, lo: int, hi: int, step: int,
           default: int, what: str,
           present: Optional[RowPresentation] = None) -> Parameter:
    if not lo <= hi:
        raise RecordError(f"{what}: {name} spans {lo}..{hi}, an empty range")
    if not lo <= default <= hi:
        raise RecordError(f"{what}: {name} defaults to {default} {unit}, outside "
                          f"{lo}..{hi} {unit}")
    return Parameter(name=name, unit=unit, id=pid, kind=kind, values=(lo, hi, max(1, step)),
                     default=default, is_range=True,
                     present=present or RowPresentation(unit, 0))


def _enum(name: str, pid: int, kind: int, values, default: int, what: str,
          labels: Optional[Tuple[str, ...]] = None) -> Parameter:
    values = tuple(int(v) for v in values)
    if default not in values:
        raise RecordError(f"{what}: {name} defaults to {default}, not one of {list(values)}")
    return Parameter(name=name, unit="", id=pid, kind=kind, values=values, default=default,
                     is_range=False, present=RowPresentation("", 0, labels))


def _u32(value: int) -> int:
    return min(int(value), 0xFFFFFFFF)


def mfps_of_us(period_us: int) -> int:
    """A frame period in microseconds as its rate in milli-frames per
    second, the nearest, as the device's law converts it
    (`CameraLaw::mfps_of_us`)."""
    us = int(period_us)

    return min((1_000_000_000 + us // 2) // us, 0xFFFFFFFF) if us else 0xFFFFFFFF


def rate_ceiling(floor_lines: int, line_time_ns: int) -> int:
    """A mode's fastest rate in milli-frames per second, as the device's
    law paints the rate row's `MAX`: its shortest frame, the floor in lines
    at its line time, rounded up to the microsecond
    (`CameraLaw::frame_period_min_us`). The mode table's `FPS_MAX_MILLI`
    carries the same value."""
    return mfps_of_us((int(floor_lines) * int(line_time_ns) + 999) // 1000)


def _value_count(row: Parameter) -> int:
    """The values a row takes: an enum's count, a range's from its min to
    its max by its step."""
    if row.is_range:
        lo, hi, step = row.values
        return (hi - lo) // max(1, step) + 1
    return len(row.values)


def _is_list(row: Parameter) -> bool:
    """Whether an enum row's values pass what the row holds inline."""
    if row.is_range:
        return False
    wide = any(int(v) > 0xFFFF for v in row.values)

    return len(row.values) > (NxsMap.ROW_WIDE_VALUES_MAX if wide else NxsMap.ROW_VALUES_MAX)


def _encode_row(row: Parameter, what: str) -> bytes:
    where = f"{what} {row.name}"
    name, unit = _row_text(row, where)
    row_type = ((NxsMap.ROW_TYPE_RANGE if row.is_range else 0)
                | (NxsMap.ROW_TYPE_SIGNED if row.is_signed else 0))
    flags = ((NxsMap.ROW_FLAG_READ_ONLY if row.is_read_only else 0)
             | (NxsMap.ROW_FLAG_GRAPH if row.is_graph else 0))
    _check_tail(row, where)
    custom = _custom_byte(row, where)
    if row.is_range:
        values, count = _range_values(row, custom, where), len(row.values)
    else:
        values, enum_type, count = _enum_values(row, where)
        row_type |= enum_type
    return ROW.pack(name, unit, _u(row.id, 16, f"{where} id"), row_type, int(row.kind), flags,
                    count, _cell(row.default, row.is_signed, where), values)


def _row_text(row: Parameter, where: str) -> Tuple[bytes, bytes]:
    """A row's name and unit as the row carries them: printable ASCII, the
    name 1 to `ROW_NAME_LEN - 1` characters and the unit `ROW_UNIT_LEN` at
    most. The pod map's parameter view keeps 15 characters and the NUL, so
    a name both doors serve whole leaves the row's last byte NUL."""
    try:
        name = row.name.encode("ascii")
        unit = row.unit.encode("ascii")
    except UnicodeEncodeError:
        raise RecordError(f"{where}: a parameter name and its unit are ASCII")
    if any(c < 0x20 or c > 0x7E for c in name + unit):
        raise RecordError(f"{where}: a parameter name and its unit are printable ASCII")
    if not name or len(name) >= NxsMap.ROW_NAME_LEN:
        raise RecordError(f"{where}: a parameter name takes 1 to "
                          f"{NxsMap.ROW_NAME_LEN - 1} characters")
    if len(unit) > NxsMap.ROW_UNIT_LEN:
        raise RecordError(f"{where}: unit {row.unit!r} is longer than "
                          f"{NxsMap.ROW_UNIT_LEN} characters")
    return name, unit


def _check_tail(row: Parameter, where: str) -> None:
    """A freshness window is an APPLY range row's a host writes, and a
    device-read bound an unsigned range row's."""
    if row.fresh_ms and not _host_writes_range(row):
        raise RecordError(f"{where}: a freshness window is an APPLY range row's, which the host commits")
    if (row.bound_min, row.bound_max) != (None, None) and (not row.is_range or row.is_signed):
        raise RecordError(f"{where}: a device-read bound is an unsigned range row's")


def _host_writes_range(row: Parameter) -> bool:
    """Whether a row is an APPLY range a host commits."""
    return row.is_range and row.kind == ParamKind.APPLY and not row.is_read_only


def _stages_custom(row: Parameter) -> bool:
    """Whether a row may name a staged run value: an unsigned custom APPLY
    range row a host writes."""
    return row.id == ParamId.CUSTOM and not row.is_signed and _host_writes_range(row)


def _custom_byte(row: Parameter, where: str) -> int:
    """The byte at `ROW_CUSTOM_RUN_AT`: the staged run value's index plus
    one, 0 for none."""
    if row.custom_run is None:
        return 0
    if not _stages_custom(row):
        raise RecordError(f"{where}: a staged run value is an unsigned custom APPLY range row's")
    return _bound_byte(row.custom_run, where, "a staged run value")


def _range_values(row: Parameter, custom: int, where: str) -> bytes:
    """A range row's `VALUES`: min, max and step, `FRESH_MS`, the device-read
    bounds' bytes and the staged run value's byte; the rest 0."""
    lo, hi, step = (_cell(v, row.is_signed, where) for v in row.values)
    return (_RANGE.pack(lo, hi, step) + _FRESH.pack(_u(row.fresh_ms, 16, f"{where} fresh_ms"))
            + _BOUNDS.pack(*(_bound_byte(b, where) for b in (row.bound_min, row.bound_max)))
            + _CUSTOM.pack(custom))


def _enum_values(row: Parameter, where: str) -> Tuple[bytes, int, int]:
    """An enum row's `VALUES`, its `TYPE` bits past the range bit and its
    count: a list row's values ride a ROW_VALUES record and it counts 0
    inline; values past 16 bits, a baud rate, take the wide form, half as many."""
    if _is_list(row):
        return b"", NxsMap.ROW_TYPE_LIST, 0
    wide = any(int(v) > 0xFFFF for v in row.values)
    packer = _WIDE_VALUE if wide else _ENUM_VALUE
    values = b"".join(packer.pack(_u(v, 32, f"{where} value")) for v in row.values)
    return values, NxsMap.ROW_TYPE_WIDE if wide else 0, len(row.values)


def _decode_row(raw: bytes) -> Parameter:
    """One row back, RecordError for a row the format cannot hold: a name or
    unit past ASCII, a kind other than APPLY, RUN or GATE, the reserved
    flag bit set, a range that does not list 3 values, an enum past its
    value count, a device-read bound past the format's cap or on a signed
    row, a staged run value past the cap or on another row than an
    unsigned custom APPLY range row."""
    name, unit, pid, row_type, kind, flags, count, default, values = ROW.unpack(raw)
    label = name.rstrip(b"\0")
    text_name, text_unit = _row_names(label, unit)
    if kind not in _ROW_KINDS:
        raise RecordError(f"PARAMS row {text_name!r} names KIND {kind}, and a row is APPLY, RUN or GATE")
    if flags & _ROW_FLAG_RESERVED:
        raise RecordError(f"PARAMS row {text_name!r} sets FLAGS bit 1, which is reserved and reads 0")
    is_signed = bool(row_type & NxsMap.ROW_TYPE_SIGNED)
    if row_type & NxsMap.ROW_TYPE_RANGE:
        decoded, fresh, bounds, custom = _decode_range(values, count, label, text_name, is_signed)
    else:
        decoded, fresh, bounds, custom = _decode_enum(values, count, row_type), 0, (None, None), None
    row = Parameter(name=text_name, unit=text_unit, id=pid, kind=kind,
                    values=decoded, default=_signed(default, is_signed),
                    is_range=bool(row_type & NxsMap.ROW_TYPE_RANGE), is_signed=is_signed,
                    is_read_only=bool(flags & NxsMap.ROW_FLAG_READ_ONLY),
                    is_graph=bool(flags & NxsMap.ROW_FLAG_GRAPH), fresh_ms=fresh,
                    bound_min=bounds[0], bound_max=bounds[1], custom_run=custom)
    if custom is not None and not _stages_custom(row):
        raise RecordError(f"PARAMS row {text_name!r} names a staged run value, and one is an unsigned "
                          f"custom APPLY range row's")
    return row


def _row_names(label: bytes, unit: bytes) -> Tuple[str, str]:
    """A row's name and unit as text, RecordError for a byte past ASCII."""
    try:
        return label.decode("ascii"), unit.rstrip(b"\0").decode("ascii")
    except UnicodeDecodeError:
        raise RecordError(f"PARAMS row {label!r} carries a byte past ASCII in its name or "
                          f"unit") from None


def _decode_range(values: bytes, count: int, label: bytes, name: str,
                  is_signed: bool) -> Tuple[Tuple[int, ...], int, Tuple[Optional[int], ...], Optional[int]]:
    """A range row's min, max and step, its `FRESH_MS`, its device-read
    bounds and its staged run value."""
    if count != 3:
        raise RecordError(f"PARAMS row {label!r} counts {count} values, a range lists 3")
    decoded = tuple(_signed(v, is_signed) for v in _RANGE.unpack_from(values))
    fresh = _FRESH.unpack_from(values, _FRESH_AT)[0]
    bounds = tuple(_bound_index(b, name) for b in _BOUNDS.unpack_from(values, _BOUNDS_AT))
    if is_signed and bounds != (None, None):
        raise RecordError(f"PARAMS row {name!r} names a device-read bound on a signed "
                          f"range row, and a bound is an unsigned range row's")
    custom = _bound_index(_CUSTOM.unpack_from(values, _CUSTOM_AT)[0], name, "its staged value")
    return decoded, fresh, bounds, custom


def _decode_enum(values: bytes, count: int, row_type: int) -> Tuple[int, ...]:
    """An enum row's inline values; a list row's are the ROW_VALUES
    record's, which `decode_rows` fills in."""
    if row_type & NxsMap.ROW_TYPE_LIST:
        return ()
    wide = bool(row_type & NxsMap.ROW_TYPE_WIDE)
    limit = NxsMap.ROW_WIDE_VALUES_MAX if wide else NxsMap.ROW_VALUES_MAX
    if count > limit:
        raise RecordError(f"PARAMS row lists {count} values, past {limit}")
    packer = _WIDE_VALUE if wide else _ENUM_VALUE
    return tuple(packer.unpack_from(values, packer.size * i)[0] for i in range(count))


def _bound_byte(index: Optional[int], where: str, noun: str = "a device-read bound") -> int:
    """A named run value's byte, a device-read bound's or a staged one's:
    its index plus one, 0 for none."""
    if index is None:
        return 0
    if not 0 <= int(index) < NxsDriverImage.MAX_PARAMS:
        raise RecordError(f"{where}: {noun} names run value {index}, and a "
                          f"personality declares {NxsDriverImage.MAX_PARAMS} at most")
    return int(index) + 1


def _bound_index(byte: int, name: str, noun: str = "a device-read bound") -> Optional[int]:
    """The run value a named run value's byte names, None for 0."""
    if byte > NxsDriverImage.MAX_PARAMS:
        raise RecordError(f"PARAMS row {name!r} names run value {byte - 1} for {noun}, "
                          f"past the {NxsDriverImage.MAX_PARAMS} a personality declares")
    return byte - 1 if byte else None


def _cell(value: int, signed: bool, what: str) -> int:
    v = int(value)
    if signed:
        if not -_SIGN_BIT <= v < _SIGN_BIT:
            raise RecordError(f"{what}: {v} does not fit a signed 32-bit cell")
        return v & 0xFFFFFFFF
    return _u(v, 32, what)


def _signed(value: int, signed: bool) -> int:
    return value - (1 << 32) if signed and value & _SIGN_BIT else value
