"""The IDENTITY record: what a block is, `IDENTITY_SIZE` bytes in the
`IdentityField` layout of constants/nxs_map.yaml, which every image
carries. A family's own facts ride its own records: a cam personality's
head's bus profile its `CAMERA_HEAD` (`records_sensor`)."""

from __future__ import annotations

import dataclasses
from typing import Sequence, Tuple

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError, _printable, layout_struct

Field = NxsMap.IdentityField
_SERIAL_LEN = Field.COMPATIBLE - Field.SERIAL
_COMPATIBLE_LEN = Field.PRODUCT - Field.COMPATIBLE
_PRODUCT_LEN = NxsMap.IDENTITY_SIZE - Field.PRODUCT
#: The record: the address, the firmware version, the serial's length, then
#: the serial, the compatible and the product.
HEAD = layout_struct(NxsMap.IDENTITY_SIZE, (
    (Field.ADDRESS, "B"), (Field.FW_MAJOR, "B"), (Field.FW_MINOR, "B"), (Field.FW_PATCH, "B"),
    (Field.SERIAL_LEN, "B"), (Field.SERIAL, f"{_SERIAL_LEN}s"),
    (Field.COMPATIBLE, f"{_COMPATIBLE_LEN}s"), (Field.PRODUCT, f"{_PRODUCT_LEN}s")))


@dataclasses.dataclass(frozen=True)
class IdentityHead:
    """What a block is: its bus address (0 where it has none), the
    firmware version it runs or was built against, its serial, its
    compatible and the product name the tool prints."""

    address: int = 0
    fw: Tuple[int, int, int] = (0, 0, 0)
    serial: bytes = b""
    compatible: str = ""
    product: str = ""

    @property
    def name(self) -> str:
        """The block's name: the model its compatible names after the
        vendor, the whole compatible when it names no vendor."""
        return self.compatible.split(",", 1)[-1]


def encode_identity_head(head: IdentityHead, what: str) -> bytes:
    """The `IDENTITY_SIZE` bytes of a head. RecordError names a field the
    head cannot carry."""
    if not 0 <= int(head.address) <= 0x7F:
        raise RecordError(f"{what}: address {head.address:#x} is no 7-bit address")
    if len(head.fw) != 3 or not all(0 <= int(part) <= 0xFF for part in head.fw):
        raise RecordError(f"{what}: firmware {head.fw} is no major, minor and patch of a "
                          f"byte each")
    serial = bytes(head.serial)
    if len(serial) > _SERIAL_LEN:
        raise RecordError(f"{what}: a {len(serial)}-byte serial, the head holds {_SERIAL_LEN}")
    compatible = _printable(head.compatible, f"{what} compatible", _COMPATIBLE_LEN)
    if not compatible:
        raise RecordError(f"{what}: a block names its compatible")
    return HEAD.pack(int(head.address), *(int(part) for part in head.fw),
                     len(serial), serial, compatible,
                     _printable(head.product, f"{what} product", _PRODUCT_LEN))


def decode_identity_head(payload: bytes) -> IdentityHead:
    """An IDENTITY record. RecordError for a record of another length than
    `IDENTITY_SIZE`, or a field the record cannot hold."""
    if len(payload) != NxsMap.IDENTITY_SIZE:
        raise RecordError(f"IDENTITY record of {len(payload)} B: the record is {NxsMap.IDENTITY_SIZE} B")
    (address, major, minor, patch, serial_len, serial, compatible,
     product) = HEAD.unpack_from(payload)
    if serial_len > _SERIAL_LEN:
        raise RecordError(f"IDENTITY record names a {serial_len}-byte serial, past the "
                          f"head's {_SERIAL_LEN}")
    return IdentityHead(address=address, fw=(major, minor, patch),
                        serial=bytes(serial[:serial_len]),
                        compatible=_text(compatible, "IDENTITY compatible"),
                        product=_text(product, "IDENTITY product"))


def own_identity(records: Sequence[Tuple[int, bytes]]) -> IdentityHead:
    """The device a trailer names in its `IDENTITY` record, as a device's
    own trailer, the last of its description, names it. RecordError for a
    trailer that carries none, or one that does not read."""
    from nxs.records.fields import IDENTITY

    named = next((bytes(p) for t, p in records if int(t) == IDENTITY), None)
    if named is None:
        raise RecordError("its trailer carries no IDENTITY record")
    return decode_identity_head(named)


def _text(raw: bytes, what: str) -> str:
    try:
        return bytes(raw).rstrip(b"\0").decode("ascii")
    except UnicodeDecodeError:
        raise RecordError(f"{what} carries a byte past ASCII") from None
