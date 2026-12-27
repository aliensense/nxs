"""Output-field semantics and the image limits the DSL compiles against. The
parameter, patch, port and model descriptors are the contract's rows
(`nxs.image_model`, `nxs.records.ports`, `nxs.personality.records_model`), named
here for the DSL."""

from __future__ import annotations

from typing import Optional

from nxs._generated_constants import FieldSemantics, NxsDriverImage, NxsMap
from nxs.personality.dsl.errors import CompileError
from nxs.image_model import (FIELD_TYPES, ParamDescriptor, PatchEntry, Show,
                             field_width, resolve_field_offsets)
from nxs.personality.records_model import Model
from nxs.records.parameters import STREAM_LABELS
from nxs.records.ports import Port

__all__ = ["FIELD_TYPES", "Model", "ParamDescriptor", "PatchEntry", "Port", "STREAM_LABELS", "Show",
           "field_width", "resolve_field_offsets"]


# ── Output-field semantics ─────────────────────────────────────

# Semantic codes carried per output field in the NXS image and exposed through
# both host interfaces. Code 0 (generic) is the fallback for an unknown name.
FIELD_SEMANTICS = {name.lower(): code
                   for code, name in FieldSemantics.FieldSemantic._NAMES.items()}
SEMANTIC_NAMES = {v: k for k, v in FIELD_SEMANTICS.items()}

# Field-name spellings that personalities use for a canonical semantic.
_SEMANTIC_ALIASES = {
    'temp': 'temperature',
    'freq': 'frequency',
    'weight': 'mass',
    'range': 'distance',
    'flow_rate': 'flow',
    'itow': 'time_of_week',
}


def infer_semantic(field_name: str) -> int:
    """Semantic code for an output-field name, 0 (generic) when unknown.
    Matching is exact, case-insensitive, after alias folding."""
    key = field_name.lower()
    return FIELD_SEMANTICS.get(_SEMANTIC_ALIASES.get(key, key), 0)


def whole_vectors(compiled) -> None:
    """CompileError for the personality `compiled` with the mount rotation's row whose output fields leave an axis of
    an acceleration, a rate or a magnetic field out: every reader turns whole vectors alone, so that one would come
    out unturned with no word. Its author's check and install ask it. The load of a declaration does not, since at
    rotation 0 the values are right (`turned`)."""
    if rotation(compiled) is None:
        return
    buckets, slots = FieldSemantics.FIELD_SEMANTIC_BUCKET, FieldSemantics.FIELD_SEMANTIC_SLOT
    codes = [field.get("semantic", 0) for field in compiled.output_fields]
    for bucket in (FieldSemantics.SubjectBucket.ACCELERATION, FieldSemantics.SubjectBucket.ANGULAR_VELOCITY,
                   FieldSemantics.SubjectBucket.MAGNETIC_FIELD):
        axes = sorted((code for code, of in buckets.items() if of == bucket), key=lambda code: slots[code])
        there = [SEMANTIC_NAMES[code] for code in axes if code in codes]
        if there and len(there) < len(axes):
            missing = " and ".join(f"no {SEMANTIC_NAMES[code]}" for code in axes if code not in codes)
            raise CompileError(f"the orientation row turns whole vectors, and {' and '.join(there)} "
                               f"come{'s' if len(there) == 1 else ''} with {missing}: drop the row, or declare the axis")


def turned(compiled) -> None:
    """`whole_vectors` of the personality `compiled` where it runs at a mount rotation other than 0."""
    row = rotation(compiled)
    if row is not None and row.current:
        whole_vectors(compiled)


def rotation(compiled) -> Optional[ParamDescriptor]:
    """The mount rotation's row of the personality `compiled`, None where it declares none."""
    return next((row for row in compiled.params if row.id == NxsMap.ParamId.MOUNT_ORIENTATION), None)


# Descriptor caps shared with the firmware image parser.
MAX_OUTPUTS = NxsDriverImage.MAX_OUTPUTS
MAX_PATCH_SITES = NxsDriverImage.MAX_PATCH_SITES
MAX_PARAMS = NxsDriverImage.MAX_PARAMS
VM_MAX_PROGRAM_SIZE = NxsDriverImage.VM_MAX_PROGRAM_SIZE
VM_HOST_PROGRAM_SIZE = NxsDriverImage.VM_HOST_PROGRAM_SIZE
MAX_DRIVER_IMAGE_SIZE = NxsDriverImage.MAX_DRIVER_IMAGE_SIZE
MAX_TRAILER_SIZE = NxsDriverImage.MAX_TRAILER_SIZE
#: The VM's sample buffer, `SensorDriverVM::VM_SAMPLE_BUF_SIZE`.
VM_SAMPLE_BUF_SIZE = 128

# Register-address ceilings by I²C address width; the emitter refuses a
# register past the profile's.
REG_ADDR_MAX_8 = 0xFF
REG_ADDR_MAX_16 = 0xFFFF


def validate_field_layout(fields: list, buf_size: int):
    """Reject a resolved field set the firmware can't serve: too many fields,
    a field past the sample buffer, or two fields overlapping."""
    if len(fields) > MAX_OUTPUTS:
        raise CompileError(
            f"set_output declares {len(fields)} fields; the firmware "
            f"descriptor table holds {MAX_OUTPUTS}.")
    spans = []
    for f in fields:
        start = int(f['byte_off'])
        end = start + field_width(f)
        if start < 0 or end > buf_size:
            raise CompileError(
                f"set_output field {f['name']!r} spans sample bytes "
                f"[{start}, {end}), outside the {buf_size}-byte sample "
                f"buffer.")
        spans.append((start, end, f['name']))
    spans.sort()
    for (s0, e0, n0), (s1, e1, n1) in zip(spans, spans[1:]):
        if s1 < e0:
            raise CompileError(
                f"set_output fields {n0!r} and {n1!r} overlap: "
                f"[{s0}, {e0}) and [{s1}, {e1}). Each sample byte belongs "
                f"to one field.")


# PWM drive bounds; the firmware validates each `set pwm_freq` against them.
PWM_FREQ_MIN_HZ = 500
PWM_FREQ_MAX_HZ = 25000


# ── Parameter descriptors ──────────────────────────────────────

#: The GATE row the compiler adds to every sampling personality: 0 standby,
#: 1 sampling, `ParamId.STREAM` on its PARAMS row.
STREAM_ROW = "stream"


# ── Port descriptors ───────────────────────────────────────────

#: What a port connects to, whether a value flows on it, and which way it carries.
PortType = NxsMap.PortType
PortDirection = NxsMap.PortDirection
