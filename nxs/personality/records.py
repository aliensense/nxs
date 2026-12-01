# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The descriptor trailer of a cam personality: the records a datasheet
facts file compiles into, and the facts file a pod's trailer decodes back
to. The pod stores the trailer opaquely and serves it page by page; the
host reads modes, controls, laws, and capture facts from it and never
needs the NXS Hub on the robot.

Record layouts (all integers little-endian; `TrailerRecord` numbers the
types, `IDENTITY` and `PROGRAM` extend that vocabulary above the
firmware's reserved `INSTANCE_CAL` and below `VENDOR_BASE`):

`IDENTITY` (6): the `IDENTITY_SIZE` record every image carries, the
`IdentityField` layout (`nxs.records.identity`): the address
u8 (`meta.i2c_addr`), a reserved byte, the firmware version and the serial
(0 and empty in an image), the compatible and the product. A decoded facts
file's name is the model its compatible names after the vendor.

`CAMERA_HEAD` (17): how a cam personality's head answers,
`CAMERA_HEAD_SIZE` bytes in the `CameraHeadField` layout: reg_bits u8,
val_bits u8, device_id_reg u16 (0xFFFF none), device_id_width u8,
device_id u16, alive_reg u16 (0xFFFF none), the default mode index u8, the
flags u8 (`CAMERA_FLAG_TAKES_TRIGGER`, `CAMERA_FLAG_PULSE_EXPOSURE`: under
fast trigger the pulse's low time is the exposure), five reserved bytes.

`MODES` (1): mode_param_index u8 (the index of the image's `mode` enum
parameter in its parameter table, the VM's parameter index; 0xFF when the
personality dispatches no mode, a single-mode part), count u8, then per
mode in facts file order: parameter value u8 (the enum value that selects it,
its index in that order), width u16, height u16, a reserved u8 0, lanes u8,
rate_mbps u16, data type u8 (the CSI-2 data type code, which states the
depth, `Csi2DataType`), flags u8 (bit0 default,
bit1 triggerable, bit2 the personality writes the serializer's CSI block),
embedded_lines u8, sensor_mode u8 (0xFF: no mode declares a capture
index, the host derives it from the table it generates), then
the mode's declared timing facts behind a presence mask u16: twelve slots
in bit order (`_TIMING_SLOTS`: u16, u32, u32, u32, u32, u32, num u16 +
den u16, u32, u16, x1000 u32, len u8 + bytes, u8), each carrying the
facts key the family names for it (`FamilyRecords.mode_timing`), then
name len u8 + bytes and trigger input len u8 + bytes. A decoded mode's
`timing` is the declared one. A slot the family retires
(`FamilyRecords.retired_timing`, the bench operating points) keeps its bit
for the images that carried it: the encoder refuses its key (a facts file
states none), the decoder reads it past and drops it.

`TRIGGERS` (8): trigger_param_index u8 (the `trigger` enum parameter's index,
0xFF when the personality declares none), count u8, then per conversion the
personality implements: parameter value u8 (the camera family's `TriggerCode` value
for a preset named there, else the next value past the registry in
declaration order) and the preset name, len u8 + bytes. The records carry no
parameter names: the tool reads the `mode` and `trigger` semantics from these
indices.

`CONTROLS` (2): count u8, then per kernel row: control id u8
(`CONTROL_IDS`), addr u16, width u8, order u8 (0 little, 1 big), form u8,
p0..p3 u32.

`LAWS` (3): the id of the family that writes it u8, which the family
declares in its own module (`FamilyRecords.laws_id`), then the family's
own payload to the record's end: the facts file's `limits` and a mode's
own waits as the family encodes them (`FamilyRecords.encode_laws`). A
decoded facts file's `limits` are the declared ones, and a mode's own
waits land back under its `timing`. A trailer without the record names
the generic family. The decoder takes the family by the id from the
families the caller offers (`decode_trailer`), so this codec names none.

`CAPTURE` (4): mclk_khz u32, pix_clk_hz u32, lane_polarity u8 (0xFF in
every image: the lane polarity is a fact of the host's connector, which the
host package supplies, and a decoder reads the byte past), gain (factor
u32, min i32, max i32, step u32, default i32), hdr ratio (min u16, max
u16), exposure (factor u32, max_us u32, step u32, default_us u32),
framerate (factor u32, min_fps x1000 u32, step u32), count u8, then per
table entry: width u16, height u16, bit_depth u8, pixel_phase u8
(`PIXEL_PHASES`), line_length u32, max_fps x1000 u32, min_exp_us u32,
embedded lines u8. A flags u8 may follow the table (bit0: the sensor gates
its clock lane between bursts, `clock_noncontinuous`); a record without it
declares none.

`PROGRAM` (7): the standby-wrapped program settles the family composes
with on the host: flags u8 (bit0 timing_start, bit1 trigger_switch, bit2
fast_trigger, bit3 sync_switch, bit4 restart, bit5 start, bit6 stop_ms,
bit7 hmax_live), timing_start (standby_ms u16, release_ms u16, start_ms
u16, syncsel u8: 0 none, 1 master, 2 slave, repair count u8, then per
repair addr u16, width u8, order u8, value u32; a decoded repair names
its register `REPAIR<n>`, the bytes it writes are the declared ones),
three sleep sets of (standby_ms, release_ms, start_ms) u16, restart
(standby_ms, stop_ms, release_ms, start_ms) u16, start (release_ms,
start_ms) u16, stop_ms u16; a zero settle decodes as absent. A record
longer than that carries the AD-depth block: the register the family
writes it to (`FamilyRecords.program_registers`, `adbit`; addr u16,
width u8, order u8), the chromacity u8 (0 colour, 1 monochrome), the
clock the init table is set for u32 (0 undeclared), a code count u8,
then (bit depth u8, code u8) per output depth (`program.adbit`,
`program.init_inck_hz`, `meta.chromacity`); longer still, the
black-level block: the register the family writes it to (`blklevel`;
addr u16, width u8, order u8), a count u8, then (bit depth u8, value
u32) per output depth (`program.blklevel`). A decoded block's register
takes the family's name for it.

`CAMERA_MAP` (12): the camera law a pod converts its PARAMS rows with
(`constants/nxs_map.yaml`): mode count u8, gain factor u16 (capture
units per decibel), the run-value indices a commit stages (action,
exposure, frame_length, gain, trigger, test_pattern, line_time, mode,
frame_period, black_level, flips, part; 0xFF absent), the law head (gain min /
max / step in capture units u16, frame length max u32, exposure min u32,
exposure margin u16, in lines), one law row per pod mode (line time ns
u32, frame length floor u32), then one mode-table row per pod mode
(width u16, height u16, a reserved u8 0, lanes u8, rate u16, the CSI-2
data type code u8, flags u8: bit0 default, bit1 triggerable, max fps x1000 u32, the `mode`
value u8, pixel phase u8: the `PIXEL_PHASES` index, 0xFF none), the bound
of each commit kind u16 ms, then the part probe: a code count u8, 0 for a
personality that declares no `part`, else the register the pod reads the
part from (addr u16, width u8, order u8, mask u32), the register that
wakes the head for the read (addr u16, 0xFFFF none, width u8, order u8,
the value written before the read u32 and after it u32, the settle after
each write u16 ms), and per code its value u32 and its `SensorPart` u8. Absent
when the family derives no apply law or the program stages no apply,
which leaves the camera map INERT. A native head's record names no apply
value (exposure, frame length, gain): the head converts a commit in its
own logic.

`PARAMS` (13): a personality's parameters as `ROW_SIZE`-byte rows, the
`RowField` layout (`nxs.records.parameters`): a click
personality's are its VM parameters in table order, a cam personality's
the public rows the camera map serves, built from the apply law, an NXS Hub or
host program's its public parameters. A click image carries it whatever its
trailer; a cam image beside CAMERA_MAP; an NXS Hub image only when it declares a
public parameter.

`OUTPUTS` (14): a personality's output fields as `ROW_SIZE`-byte rows, the
`OutputField` layout (`nxs.records.output_rows`): name, unit,
semantic, type, flags, count, position, the effective scale and the offset.
A personality that declares output fields carries it; a cam personality
declares none.

`PORTS` (15): the ports a personality's device offers as
`PORT_ROW_SIZE`-byte rows, the `PortField` layout
(`nxs.records.ports`): name, type, direction and kind. The
compiler writes it for every image, a cam image's after the records above.

`GRAPH_SOURCE` (16), `GRAPH_CONNECTIONS` (25), `GRAPH_PROGRAMS` (26),
`GRAPH_BLOCKS` (27), `GRAPH_RESOURCES` (28) and `GRAPH_SCHEDULES` (29) are a
graph image's records, and `ENTRIES` (20) names
an NXS Hub program's entries (`nxs.records.graph`). `VALUES` (23)
names its output values, each a name, the parameter its status program
stores it in, its first bit and its width (`nxs.records.values`).
A cam image carries it beside PARAMS: each of its output values its door
serves as a row, by the row's index, 32 bits wide.

`PRESENTATION` (21): how the PARAMS rows read, one `PRESENT_ROW_SIZE` entry
per row in row order, the `PresentField` layout
(`nxs.records.present`): the display unit, the decimal exponent
a shown value is the served value times, and the flags. Then, for every row
flagged `PRESENT_FLAG_LABELS` in row order, a count u8 and a name per value
as len u8 + ASCII, `LABEL_CHARS_MAX` characters at most: an enum's in its
value order, a range's from its min by its step. Every image that carries
PARAMS carries it beside them.

`SHIPPED` (9) is retired (`RETIRED_RECORDS`): no compiler writes it, the
decoder skips it whatever it carries, and its number stays reserved.
`RUN_PARAMS` (11) is written by no compiler and read by no tool: a run
stages its values through the graph image's schedules and the camera door's
commits, and an image that carries one keeps it as a record skipped.

`STATUS` (10): the status probes `status` reads and the frame oracle
judges. A count u8, then per probe: name len u8 + bytes, addr u16, width
u8, order u8, flags u8 (bit0 the value prints as an integer, bit1 a
non-zero value warns, bit2 a mask follows, bit3 an expected value
follows), mask u32 and expect u32 as flagged, a decode count u8, then per
entry value u32 and text len u8 + bytes. A probe's `desc` stays in the
NXS Hub.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from nxs.personality.records_cam import CamFacts, FamilyRecords
from nxs.records.fields import (ACTIONS, ACTION_PARAM, EXPOSURE_PARAM, CAMERA_MAP, FRAME_LENGTH_PARAM,
                                FRAME_PERIOD_PARAM, GAIN_PARAM, IDENTITY, LINE_TIME_PARAM, MAX_TRAILER_SIZE, MODE_PARAM,
                                MODEL, OUTPUTS, PARAMS, PART_PARAM, PARTS, PORTS, PRESENTATION, PROGRAM,
                                RETIRED_RECORDS, TRIGGERS, TrailerRecord, RecordError, _ALIVE_REGISTER, trailer_crc,
                                _read_text, _register)
from nxs.records.output_rows import OutputRow, decode_outputs
from nxs.records.ports import port_rows
from nxs.personality.records_sensor import (
    ParamMap, check_params, mode_values, trigger_values,
    _decode_controls, _decode_identity, _decode_modes,
    _decode_status, _decode_triggers, _encode_camera_head, _encode_controls, _encode_identity,
    _encode_modes, _encode_status, _encode_triggers,
    _mode_entry)
from nxs.records.parameters import decode_rows, param_rows
from nxs.records.present import presentation
from nxs.personality.records_family import (
    _decode_capture, _decode_camera_map, _decode_laws, _decode_program,
    _encode_capture, _encode_camera, _encode_laws, _encode_program, part_facts)

#: The names `nxs.personality.records` has always answered to.
__all__ = [
    "ACTIONS", "ACTION_PARAM", "EXPOSURE_PARAM", "CAMERA_MAP", "FRAME_LENGTH_PARAM",
    "FRAME_PERIOD_PARAM", "GAIN_PARAM", "IDENTITY", "LINE_TIME_PARAM", "MAX_TRAILER_SIZE",
    "MODE_PARAM", "OUTPUTS", "PARAMS", "PART_PARAM", "PARTS", "PORTS", "PRESENTATION", "PROGRAM",
    "RETIRED_RECORDS", "TRIGGERS", "TrailerRecord", "CamFacts", "FamilyRecords", "ParamMap",
    "RecordError", "check_params", "check_cam", "decode_trailer", "encode_trailer", "facts_records",
    "camera_map_info",
    "camera_map_mode_rows",
    "law_family", "mode_values", "output_rows", "param_map", "param_rows", "port_rows",
    "presentation", "trailer_crc", "trailer_facts", "trigger_values", "_read_text",
]


# ── encode ───────────────────────────────────────────────────────────

def encode_trailer(cam: CamFacts, params=None, bound_ms=None) -> List[Tuple[int, bytes]]:
    """The `(type, bytes)` records of a sensor's facts (`CamFacts`, which the
    DSL builds from its facts file, `nxs.camera.trailer`): IDENTITY, CAMERA_HEAD, MODES,
    TRIGGERS, CONTROLS, LAWS, PROGRAM, CAMERA_MAP, PARAMS, PRESENTATION and
    the VALUES its door rows serve when the family derives an apply law,
    CAPTURE when the facts carry the capture section, and STATUS when they
    declare probes. `params` is the compiled image's parameter table
    (`CompiledDriver.params`), the source of the `mode` and `trigger` parameter
    indices; without it the records say the personality stages no param.
    ``bound_ms`` is the compiled program's bound per commit kind, which
    closes the CAMERA_MAP record; without it the record carries zeros.
    RecordError names a fact the records cannot carry."""
    records = facts_records(cam, params)
    records += [(TrailerRecord.CONTROLS, _encode_controls(cam)),
                (PROGRAM, _encode_program(cam))]
    camera = _encode_camera(cam, params, bound_ms)
    if camera is not None:
        records.append((CAMERA_MAP, camera[0]))
        records.append((PARAMS, camera[1]))
        records.append((PRESENTATION, camera[2]))
        values = _camera_values(camera[1], cam.name)
        if values:
            records.append((TrailerRecord.VALUES, values))
    if cam.raw("capture"):
        records.append((TrailerRecord.CAPTURE, _encode_capture(cam)))
    status = _encode_status(cam)
    if status is not None:
        records.append((TrailerRecord.STATUS, status))
    return records


def facts_records(cam: CamFacts, params=None) -> List[Tuple[int, bytes]]:
    """The records the facts alone make, before any a family derives:
    IDENTITY, CAMERA_HEAD, MODES, TRIGGERS and LAWS. `cam` needs no `controls`, `law`
    or `capture`, so the DSL refuses the facts by these before it derives
    them (`nxs.camera.trailer`). RecordError names a fact the records cannot
    carry, the refusals of `check_cam` first."""
    check_cam(cam, params)
    modes = cam.program_modes()

    return [(IDENTITY, _encode_identity(cam)),
            (TrailerRecord.CAMERA_HEAD, _encode_camera_head(cam, modes)),
            (TrailerRecord.MODES, _encode_modes(cam, modes, params)),
            (TRIGGERS, _encode_triggers(cam, params)),
            (TrailerRecord.LAWS, _encode_laws(cam))]


def check_cam(cam: CamFacts, params=None) -> None:
    """Refuse facts no cam trailer carries: a role other than a sensor's, a
    law family that states no records of its own (`FamilyRecords`), no mode
    the pod can run, a parameter table whose `mode` or `trigger` values the
    facts do not name (`check_params`), or a bench-measured fact."""
    if cam.role != "SEN":
        raise RecordError(f"{cam.name}: a cam personality is a "
                          f"sensor facts file, not {cam.role}")
    if cam.records is None:
        raise RecordError(f"{cam.name}: the {cam.family} family states no records of its own")
    if not cam.program_modes():
        raise RecordError(f"{cam.name}: no mode the NXS Pod can run "
                          f"(every mode is host_only)")
    if params is not None:
        check_params(cam, params)
    _refuse_experimental_facts(cam)


def _camera_values(rows: bytes, name: str) -> bytes:
    """The VALUES payload of a camera: each output value its door serves
    as a row (`CAMERA_VALUES`), by the row's index, 32 bits wide, its value
    the row's `LIVE` cell; empty for a door that serves none of them."""
    from nxs.records import values as rs

    index = {row.name: i for i, row in enumerate(decode_rows(rows))}
    return rs.encode_values([rs.Value(value, index[value], 0, 32) for value in rs.CAMERA_VALUES
                             if value in index], f"{name} values")


def _refuse_experimental_facts(cam: CamFacts) -> None:
    """A personality is compiled from its facts file: a bench's operating
    points and measured limits never reach a pod."""
    found: List[str] = []
    for name, mode in cam.modes.items():
        timing = mode.get("timing") or {}
        found += [f"{name}.timing.{k}" for k in sorted(cam.records.retired_timing & set(timing))]
    found += [f"limits.{k}" for k, v in sorted(cam.limits_source.items())
              if v == "experimental"]
    if found:
        raise RecordError(
            f"{cam.name}: a personality is compiled from its facts file, which "
            f"states no bench-measured fact; found {found}")


# ── decode ───────────────────────────────────────────────────────────

def decode_trailer(records: Sequence[Tuple[int, bytes]],
                   families: Callable[[Optional[int]], FamilyRecords]) -> Dict[str, Any]:
    """A facts file mapping (the shape `cam-personality.schema.json` pins)
    from a personality's trailer records: identity, the registers the
    control rows imply, the modes without blobs, the laws' limits, the
    trigger and sync facts, the program settles, and the capture table.
    `families` gives the family a LAWS record's id names, the generic one
    for None, whose records decode the family's part
    (`nxs.camera.trailer.decode_trailer` offers the installed families).
    RecordError when the IDENTITY record is missing, a record is malformed
    or no family declares the id; unknown and retired record types are
    skipped."""
    by_type = _first_of_each(records)
    if IDENTITY not in by_type:
        raise RecordError("the trailer carries no IDENTITY record: not a "
                          "cam personality this tool reads")
    identity = _decode_identity(by_type[IDENTITY], by_type.get(TrailerRecord.CAMERA_HEAD))
    family_id, laws_payload = _decode_laws(by_type.get(TrailerRecord.LAWS, b""))
    family = families(family_id)
    limits, mode_waits = family.decode_laws(laws_payload) if family_id is not None else ({}, [])
    _index, modes = _decode_modes(by_type.get(TrailerRecord.MODES, b"\xff\x00"),
                                  family.mode_timing, family.retired_timing)
    if not modes:
        raise RecordError("the trailer carries no modes")
    rows = _decode_controls(by_type.get(TrailerRecord.CONTROLS, b"\x00"))

    registers: Dict[str, Dict[str, Any]] = {}
    doc: Dict[str, Any] = {"meta": _head_meta(identity, family.name), "registers": registers}
    _mode_facts(doc, identity["default_mode"], modes, mode_waits)
    # The family gives back what its control rows carry, the registers they
    # name under its own names.
    family.decode_facts(doc, rows)
    if limits:
        doc["limits"] = limits
    _sync_facts(doc, identity)
    _alive_facts(doc, identity, family.alive_register)
    _record_facts(doc, by_type, family.program_registers)
    return doc


def _first_of_each(records: Sequence[Tuple[int, bytes]]) -> Dict[int, bytes]:
    """The first record of each type a trailer carries, the retired types left out."""
    by_type: Dict[int, bytes] = {}
    for rec_type, payload in records:
        if int(rec_type) not in RETIRED_RECORDS:
            by_type.setdefault(int(rec_type), bytes(payload))
    return by_type


def _head_meta(identity: Dict[str, Any], chip: str) -> Dict[str, Any]:
    """The facts' `meta` the IDENTITY and CAMERA_HEAD records give back."""
    meta: Dict[str, Any] = {
        "compatible": identity["compatible"], "role": "SEN", "kind": "cam",
        "chip": chip, "i2c_addr": identity["i2c_addr"],
        "reg_bits": identity["reg_bits"], "val_bits": identity["val_bits"],
    }
    if identity["device_id_reg"] is not None:
        meta["device_id_reg"] = identity["device_id_reg"]
        meta["device_id"] = identity["device_id"]
        meta["device_id_width"] = identity["device_id_width"]
    return meta


def _mode_facts(doc: Dict[str, Any], default_index: int, modes: List[Dict[str, Any]], mode_waits) -> None:
    """The default mode and the modes back into `doc`, each mode's own waits
    the LAWS record carries under its `timing`."""
    if default_index >= len(modes):
        raise RecordError(f"default mode index {default_index} is past the "
                          f"{len(modes)} modes")
    doc["default_mode"] = modes[default_index]["name"]
    doc["modes"] = {m["name"]: _mode_entry(m) for m in modes}
    for index, waits in mode_waits:
        if index >= len(modes):
            raise RecordError(f"LAWS names mode index {index}, past the {len(modes)} modes")
        doc["modes"][modes[index]["name"]].setdefault("timing", {})["waits"] = waits


def _sync_facts(doc: Dict[str, Any], identity: Dict[str, Any]) -> None:
    """The trigger facts the CAMERA_HEAD flags give back into `doc`: the
    sync section over what the family gave, and the pulse that is the exposure."""
    sync: Dict[str, Any] = {"takes_trigger": identity["takes_trigger"]}
    sync["text"] = ("takes the frame-sync trigger" if identity["takes_trigger"]
                    else "no trigger input declared")
    if "sync" in doc:
        sync.update(doc["sync"])
    doc["sync"] = sync
    if identity["pulse_width_is_exposure"]:
        trigger = doc.setdefault("trigger", {})
        trigger.setdefault("timing", {})["pulse_width_is_exposure"] = True


def _alive_facts(doc: Dict[str, Any], identity: Dict[str, Any], family_alive: Optional[str]) -> None:
    """The alive register back into `doc`, where neither the family nor the
    identity register names it."""
    alive = identity["alive_reg"]
    if (alive is not None and family_alive is None
            and alive != identity["device_id_reg"]):
        doc["registers"][_ALIVE_REGISTER] = _register(alive, 1, 0)
        doc.setdefault("program", {})["alive_reg"] = _ALIVE_REGISTER


def _record_facts(doc: Dict[str, Any], by_type: Dict[int, bytes], program_registers) -> None:
    """The PROGRAM, CAPTURE, STATUS records and the CAMERA_MAP's part probe
    back into `doc`, their registers joining its own."""
    registers = doc["registers"]
    program = _decode_program(by_type.get(PROGRAM, b""), registers, doc["meta"], program_registers)
    if program:
        doc.setdefault("program", {}).update(program)
    if TrailerRecord.CAPTURE in by_type:
        doc["capture"] = _decode_capture(by_type[TrailerRecord.CAPTURE])
    if TrailerRecord.STATUS in by_type:
        doc["status"] = _decode_status(by_type[TrailerRecord.STATUS], registers)
    part = _decode_camera_map(by_type[CAMERA_MAP])["part"] if CAMERA_MAP in by_type else None
    if part is not None:
        doc["part"] = part_facts(part, registers)


def param_map(records: Sequence[Tuple[int, bytes]]) -> ParamMap:
    """The staging facts of a trailer: the `mode` and `trigger` parameters'
    indices in the image's parameter table with the value behind every
    mode and conversion name."""
    by_type = {int(t): bytes(p) for t, p in records}
    mode_index, modes = _decode_modes(by_type.get(TrailerRecord.MODES, b"\xff\x00"))
    trigger_index, triggers = _decode_triggers(by_type.get(TRIGGERS, b"\xff\x00"))
    return ParamMap(mode_index=mode_index,
                    modes={m["name"]: m["value"] for m in modes},
                    trigger_index=trigger_index, triggers=triggers)


def camera_map_info(records: Sequence[Tuple[int, bytes]]) -> Optional[Dict[str, Any]]:
    """The camera a trailer declares: the CAMERA_MAP record decoded
    (`_decode_camera_map`) with the PARAMS rows under `rows`; None when the
    personality carries no CAMERA_MAP record."""
    by_type = {int(t): bytes(p) for t, p in records}
    if CAMERA_MAP not in by_type:
        return None
    info = _decode_camera_map(by_type[CAMERA_MAP])
    info["rows"] = param_rows(records)
    return info


def camera_map_mode_rows(records: Sequence[Tuple[int, bytes]]) -> bytes:
    """The mode-table rows a trailer's CAMERA_MAP record closes on,
    `MODE_ENTRY_SIZE` bytes each, empty without the record."""
    from nxs.records.fields import (_CAMERA_MAP_HEAD, _CAMERA_MAP_LAW, _CAMERA_MAP_LAW_MODE, _CAMERA_MAP_MODE,
                                    _CAMERA_MAP_PARAMS)

    by_type = {int(t): bytes(p) for t, p in records}
    payload = by_type.get(CAMERA_MAP)
    if not payload:
        return b""
    count = payload[0]
    start = (_CAMERA_MAP_HEAD.size + _CAMERA_MAP_PARAMS.size + _CAMERA_MAP_LAW.size
             + count * _CAMERA_MAP_LAW_MODE.size)
    return payload[start:start + count * _CAMERA_MAP_MODE.size]


def law_family(records: Sequence[Tuple[int, bytes]],
               families: Callable[[Optional[int]], FamilyRecords]) -> Optional[str]:
    """The law family a trailer's LAWS record names by its first byte, as
    `families` gives it, None when the trailer carries no LAWS record or
    names a family no one of them declares."""
    by_type = {int(t): bytes(p) for t, p in records}
    payload = by_type.get(TrailerRecord.LAWS)
    if not payload:
        return None
    try:
        return families(payload[0]).name
    except RecordError:
        return None


def description_bytes(trailers: Sequence[Sequence[Tuple[int, bytes]]]) -> bytes:
    """A door's description: one trailer per personality in order, each
    PARAMS row's owner bits its trailer's index, so a host tells the owner
    of any row."""
    from nxs._generated_constants import NxsMap
    from nxs.image import trailer_bytes

    shift = (NxsMap.ROW_FLAG_OWNER & -NxsMap.ROW_FLAG_OWNER).bit_length() - 1
    out = b""
    for owner, records in enumerate(trailers):
        stamped = []
        for kind, payload in records:
            if int(kind) == PARAMS:
                raw = bytearray(payload)
                for at in range(NxsMap.RowField.FLAGS, len(raw), NxsMap.ROW_SIZE):
                    raw[at] = (raw[at] & ~NxsMap.ROW_FLAG_OWNER & 0xFF) | (owner << shift)
                payload = bytes(raw)
            stamped.append((kind, payload))
        out += trailer_bytes(stamped)
    return out


def _payload(records: Sequence[Tuple[int, bytes]], kind: int) -> bytes:
    """The payload of a trailer's record of `kind`, the last one of that
    type, empty when it carries none."""
    return {int(t): bytes(p) for t, p in records}.get(kind, b"")


def output_rows(records: Sequence[Tuple[int, bytes]]) -> List[OutputRow]:
    """The OUTPUTS rows a trailer carries, none when it carries no record."""
    return decode_outputs(_payload(records, OUTPUTS))


def trailer_facts(data: bytes,
                  families: Callable[[Optional[int]], FamilyRecords]) -> Tuple[Dict[str, Any], str]:
    """The facts a pod's trailer bytes describe (count byte included, as
    `read_personality_info` serves it), in the shape `decode_trailer`
    gives by `families`, and the facts file name its IDENTITY record
    carries."""
    from nxs.image import parse_trailer
    records = parse_trailer(bytes(data))
    doc = decode_trailer(records, families)
    by_type = dict((int(t), bytes(p)) for t, p in records)
    identity = _decode_identity(by_type[IDENTITY], by_type.get(TrailerRecord.CAMERA_HEAD))

    return doc, identity["name"]
