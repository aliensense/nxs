"""The MODEL record: the model asset a module personality names, `MODEL_SIZE`
bytes in the `FileField` layout of constants/nxs_map.yaml: the asset's name
and its SHA-256. The switch converges the module's model partition to the
asset of that hash."""
from __future__ import annotations

import dataclasses
import struct

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError


@dataclasses.dataclass(frozen=True)
class Model:
    """The model asset a module personality runs, by its name and the
    SHA-256 of its bytes as the assets ship it. A different model is a
    different personality, as a different sensor is a different click
    personality (Interface Description §6.13)."""
    name: str
    sha256: str


Field = NxsMap.FileField
_NAME_LEN = Field.SHA256 - Field.NAME
_HASH_LEN = NxsMap.MODEL_SIZE - Field.SHA256
RECORD = struct.Struct(f"<{_NAME_LEN}s{_HASH_LEN}s")
assert RECORD.size == NxsMap.MODEL_SIZE


def encode_model(model: Model, what: str = "model") -> bytes:
    """The record's bytes: the name NUL-padded to its field, then the hash."""
    name = str(model.name).encode("ascii")
    if not name or len(name) >= _NAME_LEN:
        raise RecordError(f"{what}: name {model.name!r} is 1 to {_NAME_LEN - 1} characters")
    digest = bytes.fromhex(str(model.sha256))
    if len(digest) != _HASH_LEN:
        raise RecordError(f"{what}: sha256 {model.sha256!r} is not {_HASH_LEN} bytes")
    return RECORD.pack(name, digest)
