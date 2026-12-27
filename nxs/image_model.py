# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The rows of a personality image as the image codec (`nxs.image`) writes
and reads them: the compiled program, its parameter descriptors with their
patch sites, the output field types and their widths, and the refusal the
codec raises. The DSL builds these rows and hands them over, and the codec
reads nothing of the DSL. What a compiled image is, by its model and its
records, is `kind`, and what of it no reader of this tool takes is `unread`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap

ExecutionModel = NxsDriverImage.ExecutionModel
_TrailerRecord = NxsDriverImage.TrailerRecord

#: What an image is (`kind`): a Click's program, a camera head's program, a subsystem's drawing, the
#: solver's output, a bus owner's register program, a device's own description with its built-in blocks,
#: and the three images whose body rides after their records.
CLICK_PROGRAM, CAMERA_HEAD, SUBSYSTEM = "click program", "camera head", "subsystem"
SOLVER_OUTPUT, REGISTER_PROGRAM, DEVICE = "solver output", "register program", "device description"
FUNCTION_BLOCK, NEURAL_BLOCK, CALIBRATION_TABLE = "function block", "neural block", "calibration table"
#: The kinds a device's socket runs: a personality's.
PERSONALITY_KINDS = frozenset({CLICK_PROGRAM, CAMERA_HEAD, REGISTER_PROGRAM})
#: The kind of an image whose model carries a body.
BODY_KINDS = {ExecutionModel.FUNCTION: FUNCTION_BLOCK, ExecutionModel.NEURAL: NEURAL_BLOCK,
              ExecutionModel.CALIBRATION: CALIBRATION_TABLE}


class CompileError(Exception):
    """A personality the image cannot carry, or a compile that fails; the
    message names which."""


# ── Output fields ──────────────────────────────────────────────

#: The output field types by their code on the wire, the field type codes of
#: the host interface: a field's code is its index here.
FIELD_TYPES = ('int8', 'uint8', 'int16', 'uint16', 'int32', 'uint32', 'float32',
               'float64', 'string')

_FIELD_SIZES = {'int8': 1, 'uint8': 1, 'int16': 2, 'uint16': 2,
                'int32': 4, 'uint32': 4, 'float32': 4, 'float64': 8}


def field_width(field: dict) -> int:
    """Byte width of one output field: type width for numerics, the
    declared `count` for strings."""
    t = field.get('type', 'int16')

    return int(field.get('count', 0)) if t == 'string' else _FIELD_SIZES.get(t, 2)


def resolve_field_offsets(fields: list) -> list:
    """Stamp each field's `byte_off`: sequential after the previous field
    unless set explicitly (the `at=` path). Idempotent."""
    off = 0
    for entry in fields:
        if 'byte_off' not in entry:
            entry['byte_off'] = off
        off = int(entry['byte_off']) + field_width(entry)

    return fields


# ── Parameter descriptors ──────────────────────────────────────

@dataclass(frozen=True)
class Show:
    """How a parameter's values read on a host: the unit a value shows in and
    the power of ten a shown value is the served value times.
    `Show("dB", -3)` shows a row served in mdB in decibels."""
    unit: str = ""
    exponent: int = 0


@dataclass
class ParamDescriptor:
    """Describes a configurable parameter with valid values."""
    name: str
    param_type: str          # "enum" or "range"
    values: list             # enum: [2,4,8,16]; range: [min,max,step]
    default: Any
    current: Any
    unit: str = ""
    # "run" = patch + VM restart; "apply" = applied in place; "gate" = the
    # stream row the compiler adds, which starts and parks the sampling.
    kind: str = "run"
    # The standard id of the parameter's row, `ParamId.CUSTOM` for a row a
    # host offers by name.
    id: int = NxsMap.ParamId.CUSTOM
    # How the row reads: its display unit and exponent (the row's own unit at 0 when None) and a
    # name per value, an enum's in its order and a range's from its min.
    show: Optional[Show] = None
    labels: Optional[Tuple[str, ...]] = None
    # An NXS Hub or host program's parameter rides its image's PARAMS record only
    # when public, and a cam personality's public parameter is a custom row its
    # camera map serves; every parameter of a sampling personality is a row.
    public: bool = True


@dataclass
class PatchEntry:
    """Maps a bytecode offset to a config parameter."""
    offset: int              # byte offset in bytecode
    param_name: str          # which parameter
    value_map: Dict          # config_value → byte_value(s) to write
    reg: Optional[int] = None  # target register (register writes only)
    size: int = 1            # patched width in bytes (1, 2, or 4)


# ── The compiled personality ───────────────────────────────────

@dataclass(frozen=True)
class ProbeAssertion:
    """A register value the probe asserts, `(read & mask) == value`. The
    read goes to `device`, an I2C address, or the personality's own device
    when None, and returns `width` bytes. The values of one `group` are
    alternatives of one read: the WHO_AM_I values share one, and each
    check and each poll is a group of its own."""
    device: Optional[int]
    register: int
    value: int
    mask: int
    width: int
    group: int


@dataclass
class CompiledDriver:
    bytecode: bytes
    sample_size: int
    name: str
    config: dict = field(default_factory=dict)
    output_fields: List[dict] = field(default_factory=list)
    params: List[ParamDescriptor] = field(default_factory=list)
    patch_map: List[PatchEntry] = field(default_factory=list)
    # Probe metadata from the personality's class attributes (`WHO_AM_I_REG`,
    # `WHO_AM_I_VALUES`, `I2C_ADDRS`); empty for stream personalities.
    who_am_i_reg: int = 0
    who_am_i_values: List[int] = field(default_factory=list)
    i2c_addrs: List[int] = field(default_factory=list)
    # Justification for `WHO_AM_I_VALUES = []`, from `WHO_AM_I_SKIP_REASON`;
    # required whenever the values are empty.
    who_am_i_skip_reason: Optional[str] = None
    # Bus-config trailer: one register-access profile per supported bus.
    # None means no trailer (a stream personality with no UART profile).
    bus_config: Optional[list] = None
    # How the program runs (`ExecutionModel`: a LOOP measures, ENTRIES run on a
    # commit, a SCHEDULE image runs once on an owner) and the header flag byte.
    model: int = ExecutionModel.LOOP
    flags: int = 0
    # A sealed section reads back opaque: the CTR nonce and the ciphertext in `bytecode`, and the
    # check value of its key where the flags carry `IMAGE_FLAG_KEY_CHECK`.
    # `required_minor` is the minor an image read back carries; a fresh compile stamps this wheel's.
    seal_nonce: bytes = b""
    seal_check: bytes = b""
    required_minor: Optional[int] = None
    # Descriptor trailer records as `(type, bytes)`, supplied by the caller
    # (the datasheet YAML's modes, controls, laws, capture facts).
    trailer: List[Tuple[int, bytes]] = field(default_factory=list)
    # Bytecode budget lines as `(label, bytes)`: probe, the shared configure
    # sections, each select() block and its dispatch, the halt.
    budget: List[Tuple[str, int]] = field(default_factory=list)
    # Bytes of the probe program: the offset where the traced `probe()` ends
    # and `configure()` begins. Firmware compares the program counter
    # against it to name the entry a run is in.
    probe_len: int = 0
    # What a passed probe proves (`ProbeStrength`): the device serves the
    # verdict of this strength in `MapReg::PROBE`.
    probe_strength: int = 0
    # The values the probe asserts: the WHO_AM_I values and every poll or
    # check for a value, in program order.
    probe_assertions: Tuple[ProbeAssertion, ...] = ()
    # Each commit kind's bound in ms, `ParamKind` order, as the CAMERA_MAP
    # record's tail carries it. Zeros for a loop.
    run_bound_ms: Tuple[int, int, int] = (0, 0, 0)
    # The body a FUNCTION, a NEURAL or a CALIBRATION image carries after its
    # trailer; empty for every other model. `dump` writes its BODY record.
    body: bytes = b""

    @property
    def sealed(self) -> bool:
        return bool(self.flags & NxsDriverImage.IMAGE_FLAG_SEALED)

    @sealed.setter
    def sealed(self, value: bool) -> None:
        if value:
            self.flags |= NxsDriverImage.IMAGE_FLAG_SEALED
        else:
            self.flags &= ~NxsDriverImage.IMAGE_FLAG_SEALED & 0xFF


def kind(image: CompiledDriver) -> str:
    """What the image `image` is, by its model and its records: a LOOP image a Click's program, an
    ENTRIES image a camera head's, a FUNCTION, a NEURAL or a CALIBRATION image the block or the table
    its body is, and a SCHEDULE image a subsystem's drawing where it carries `DRAWING`, a device's own
    description where it carries `BUILT_IN`, the solver's output where it carries a graph record, a bus
    owner's register program else."""
    from nxs.records.graph import GRAPH_RECORDS

    if image.model == ExecutionModel.LOOP:
        return CLICK_PROGRAM
    if image.model == ExecutionModel.ENTRIES:
        return CAMERA_HEAD
    if image.model in BODY_KINDS:
        return BODY_KINDS[image.model]
    records = {int(rec_type) for rec_type, _payload in image.trailer}
    if _TrailerRecord.DRAWING in records:
        return SUBSYSTEM
    if _TrailerRecord.BUILT_IN in records:
        return DEVICE

    return SOLVER_OUTPUT if records & set(GRAPH_RECORDS) else REGISTER_PROGRAM


def unread(image: CompiledDriver) -> str:
    """What `image` holds that no reader of this tool takes, in words a refusal names: a function
    block, a neural block or a calibration table, a device's own description with its built-in blocks,
    or a `LAWS` record of the processing family; empty for an image a reader takes."""
    held = kind(image)
    if held in BODY_KINDS.values():
        return f"a {held}"
    if held == DEVICE:
        return "a device's own description with its built-in blocks"
    if any(int(t) == _TrailerRecord.LAWS and payload[:1] == bytes([NxsMap.LawFamily.PROCESSING])
           for t, payload in image.trailer):
        return "a block's processing record"

    return ""
