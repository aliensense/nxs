"""Click personality samples: the decode of a sample by its output fields and the
calibration applied to it."""

import logging
import math
import struct
from typing import Any, Dict, List, Optional

from nxs._generated_constants import Calibration as CalConstants
from nxs._generated_constants import FieldSemantics

# Identity 3x3, row-major: the no-op affine for one vector bucket.
IDENTITY_M = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)

log = logging.getLogger("nxs.personality.click_facts")

# Unknown-rotation codes already warned about (once per code, not per sample).
_WARNED_ROTATIONS: set = set()


FNV_PRIME = 0x01000193


def fnv1a32(name: str) -> int:
    """FNV-1a 32-bit hash of a personality name; the same hash the device computes."""
    h = 0x811C9DC5
    for byte in name.encode():
        h ^= byte
        h = (h * FNV_PRIME) & 0xFFFFFFFF
    return h


def driver_tag(name: Optional[str], bus: int = 0, address: int = 0) -> int:
    """The calibration record's sensor-identity tag: the FNV-1a hash over the
    personality name, then the bus kind and the latched address, as the device
    computes it. None gives the unguarded 0."""
    if name is None or name in ("", "-"):
        return 0
    h = fnv1a32(name)
    h = ((h ^ (bus & 0xFF)) * FNV_PRIME) & 0xFFFFFFFF
    h = ((h ^ (address & 0xFF)) * FNV_PRIME) & 0xFFFFFFFF
    return h


# ── Type sizes for sample parsing ───────────────────────────

_TYPE_INFO = {
    'int8':    {'size': 1, 'struct_le': '<b', 'struct_be': '>b'},
    'uint8':   {'size': 1, 'struct_le': '<B', 'struct_be': '>B'},
    'int16':   {'size': 2, 'struct_le': '<h', 'struct_be': '>h'},
    'uint16':  {'size': 2, 'struct_le': '<H', 'struct_be': '>H'},
    'int32':   {'size': 4, 'struct_le': '<i', 'struct_be': '>i'},
    'uint32':  {'size': 4, 'struct_le': '<I', 'struct_be': '>I'},
    'float32': {'size': 4, 'struct_le': '<f', 'struct_be': '>f'},
    'float64': {'size': 8, 'struct_le': '<d', 'struct_be': '>d'},
    'string':  {'size': 0},  # variable; uses 'count' field
}


def field_size(field: dict) -> int:
    """Byte width of one output field in a sample. Numeric widths come
    from the type; string fields use their personality-declared 'count'."""
    if field.get('type') == 'string':
        return int(field.get('count', 0))
    return _TYPE_INFO.get(field.get('type', 'int16'), {}).get('size', 0)


def is_decodable(fields: List[dict]) -> bool:
    """True if every field's type is one `parse_sample` can handle; a device may
    serve a newer field-type code, and callers fall back."""
    return all(f.get('type', 'int16') in _TYPE_INFO for f in fields)


def is_calibrated(fields: List[dict]) -> bool:
    """True if a calibration touches one of `fields`: an axis of an acceleration, a rate or a magnetic field, or an
    angle."""
    groups, angle_names = _calibrated_fields({f['name']: 0 for f in fields if f.get('type') != 'string'}, fields)
    return bool(groups or angle_names)


def sample_width(fields: List[dict]):
    """Sample extent from the descriptors, the furthest field end, or None when
    a string field has no count (it consumes the rest of the buffer)."""
    end = 0
    offset = 0
    for f in fields:
        if f.get('type') == 'string' and not f.get('count'):
            return None
        offset = int(f.get('byte_off', offset))
        offset += field_size(f)
        end = max(end, offset)
    return end


def effective_scale_fields(output_fields: List[dict], params: list) -> List[dict]:
    """Fold each field's live-param scaling into its scale: a field naming a
    `scale_param` (or `scale_param_index`) gets `base * param.current`, the
    same fold a device applies before serving descriptors."""
    by_name = {p.name: p for p in params}
    out = []
    for f in output_fields:
        g = dict(f)
        p = None
        if f.get('scale_param'):
            p = by_name.get(f['scale_param'])
        elif f.get('scale_param_index') not in (None, 0xFF):
            idx = f['scale_param_index']
            if idx < len(params):
                p = params[idx]
        if p is not None:
            g['scale'] = f.get('scale', 1.0) * p.current
        out.append(g)
    return out


def apply_calibration(values: Dict[str, Any], output_fields: List[dict],
                      calibration, active_tag: int = 0) -> Dict[str, Any]:
    """Apply the device's per-vector affine calibration ``R·(M·v + b)`` and the
    encoder zero-offset to decoded values, as the device's SI stage does.
    An unknown orientation code disables the pass (warned once per code)."""
    rot = CalConstants.Rotation.MATRIX.get(calibration.orientation)
    if rot is None:
        _warn_rotation(calibration.orientation)
        return dict(values)
    active_hash = active_tag
    out = dict(values)

    groups, angle_names = _calibrated_fields(values, output_fields)
    for vec, slots in groups.items():
        if set(slots) != {0, 1, 2}:
            # A rotation or bias applied to a partial vector would mix real
            # components with zeros; an incomplete vector passes through raw.
            continue
        rotated = _correct_vector(values, slots, calibration, vec, active_hash, rot)
        for i, name in slots.items():
            out[name] = rotated[i]

    encoder_active = (calibration.bucket_guard(
            len(calibration.personality_tags), active_hash)
            != CalConstants.BucketGuard.STALE)
    if encoder_active and calibration.encoder_zero:
        for name in angle_names:
            out[name] = (values[name] + calibration.encoder_zero) % math.tau

    return out


def _warn_rotation(orientation: int) -> None:
    """Warn of an unknown rotation code, once per code."""
    if orientation not in _WARNED_ROTATIONS:
        _WARNED_ROTATIONS.add(orientation)
        log.warning(
            "calibration record carries unknown rotation code %d "
            "(newer device?) — decoding uncalibrated; update nxs",
            orientation)


def _calibrated_fields(values: Dict[str, Any], output_fields: List[dict]):
    """The numeric fields a calibration touches: each vector bucket's field
    names by slot, and the angle fields the encoder zero offsets."""
    groups: Dict[int, Dict[int, str]] = {}
    angle_names = []
    for f in output_fields:
        name = f.get('name')
        if name not in values or not isinstance(values[name], (int, float)):
            continue
        sem = f.get('semantic', 0)
        bucket = FieldSemantics.FIELD_SEMANTIC_BUCKET.get(sem, 0)
        if FieldSemantics.SubjectBucket.ACCELERATION <= bucket \
                <= FieldSemantics.SubjectBucket.MAGNETIC_FIELD:
            slot = FieldSemantics.FIELD_SEMANTIC_SLOT.get(sem, 0)
            groups.setdefault(bucket - 1, {})[slot] = name
        elif sem == FieldSemantics.FieldSemantic.ANGLE:
            angle_names.append(name)
    return groups, angle_names


def _correct_vector(values: Dict[str, Any], slots: Dict[int, str], calibration, vec: int,
                    active_hash: int, rot) -> List[float]:
    """One whole vector's `R·(M·v + b)`; the identity affine where its
    bucket is stale for the running sensor."""
    active = (calibration.bucket_guard(vec, active_hash)
              != CalConstants.BucketGuard.STALE)
    m = calibration.m[vec] if active else IDENTITY_M
    b = calibration.b[vec] if active else (0.0, 0.0, 0.0)
    v = [values[slots[i]] for i in range(3)]
    affine = [m[i * 3] * v[0] + m[i * 3 + 1] * v[1] + m[i * 3 + 2] * v[2]
              + b[i] for i in range(3)]
    return [rot[i * 3] * affine[0] + rot[i * 3 + 1] * affine[1]
            + rot[i * 3 + 2] * affine[2] for i in range(3)]


def parse_sample(raw: bytes, output_fields: List[dict],
                 calibration=None,
                 active_tag: int = 0) -> Dict[str, Any]:
    """Parse a raw sample into {field_name: value}: numeric fields scaled
    floats, strings ASCII with 0xFF/0x00 tail trimmed. ``scale`` is taken as-is;
    a ``calibration`` record applies `apply_calibration`."""
    result = {}
    offset = 0
    for field in output_fields:
        ftype = field.get('type', 'int16')
        byte_order = field.get('byte_order', 'big')
        # Descriptors carry an explicit byte position per field (gaps
        # are legal); one without it follows the previous field.
        offset = int(field.get('byte_off', offset))

        if ftype == 'string':
            # count == 0 (or absent) means unknown: consume the rest of the buffer.
            # max(0, ...) guards a byte_off past the sample end.
            count = field.get('count') or max(0, len(raw) - offset)
            chunk = raw[offset:offset + count]
            # Strip 0xFF and 0x00 padding from the tail only; interior bytes
            # are payload.
            text = chunk.rstrip(b'\xff\x00')
            result[field['name']] = text.decode('ascii', errors='replace')
            offset += count
        else:
            info = _TYPE_INFO.get(ftype)
            if info is None:
                raise ValueError(
                    f"unsupported output field type {ftype!r}; "
                    f"update nxs or re-upload the personality")
            size = info['size']
            if offset + size > len(raw):
                offset += size   # advance so a later field can't decode at a stale offset
                continue
            fmt = info['struct_be'] if byte_order == 'big' else info['struct_le']
            raw_val = struct.unpack_from(fmt, raw, offset)[0]
            scale = field.get('scale', 1.0)
            field_offset = field.get('offset', 0.0)
            result[field['name']] = raw_val * scale + field_offset
            offset += size

    if calibration is not None:
        result = apply_calibration(result, output_fields, calibration, active_tag)

    return result
