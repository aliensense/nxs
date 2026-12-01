# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The frame marker: `FRAME_MARKER_SIZE` bytes a device writes into each
frame of an output. Its magic and its version come first, then the frame's
row in the device's `OUTPUTS`, the flags, the camera's frame number, the
exposure, the time on the clock the device stamps its records with and the
CRC-32 of the bytes before it. A host matches a frame to the device's
records by its time and its number. The layout is `FrameMarkerField` in
constants/nxs_map.yaml."""

from __future__ import annotations

import dataclasses
import struct
import zlib

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError, layout_struct

Field = NxsMap.FrameMarkerField
#: The marker: magic, version, output, flags, frame number, exposure, time and CRC-32, the reserved bytes 0.
MARKER = layout_struct(NxsMap.FRAME_MARKER_SIZE, (
    (Field.MAGIC, "I"), (Field.VERSION, "B"), (Field.OUTPUT, "B"), (Field.FLAGS, "B"), (Field.FRAME, "I"),
    (Field.EXPOSURE_US, "I"), (Field.TIME_US, "Q"), (Field.CRC32, "I")))
#: The flag bits version 1 reads.
_FLAGS = NxsMap.FRAME_MARKER_FLAG_MID_EXPOSURE
#: The reserved bytes version 1 leaves 0, each by its offset.
_RESERVED = (7, 24, 25, 26, 27)


@dataclasses.dataclass(frozen=True)
class FrameMarker:
    """One frame's marker: its row in the device's `OUTPUTS`, whether its time is the exposure's
    middle, the camera's frame number, the exposure in µs and the time in µs."""

    output: int
    mid_exposure: bool
    frame: int
    exposure_us: int
    time_us: int


#: Each numeric field's name with its width in bits, in the marker's order.
_WIDTHS = (("output", 8), ("frame", 32), ("exposure_us", 32), ("time_us", 64))


def encode_marker(marker: FrameMarker) -> bytes:
    """The marker's bytes at this tool's version, its CRC-32 last. RecordError for a field past its
    width."""
    for name, bits in _WIDTHS:
        value = getattr(marker, name)
        if not 0 <= int(value) < 1 << bits:
            raise RecordError(f"a frame marker's {name} {value} does not fit {bits} bits")
    flags = NxsMap.FRAME_MARKER_FLAG_MID_EXPOSURE if marker.mid_exposure else 0
    head = MARKER.pack(NxsMap.FRAME_MARKER_MAGIC, NxsMap.FRAME_MARKER_VERSION, marker.output, flags,
                       marker.frame, marker.exposure_us, marker.time_us, 0)[:Field.CRC32]

    return head + struct.pack("<I", zlib.crc32(head))


def decode_marker(data: bytes) -> FrameMarker:
    """The marker `data` holds. RecordError for bytes of another length, another magic, a version this
    tool does not read, a CRC-32 that does not match, and a reserved byte or flag bit that is set."""
    if len(data) != MARKER.size:
        raise RecordError(f"a frame marker is {MARKER.size} B, not {len(data)}")
    magic, version, output, flags, frame, exposure_us, time_us, crc = MARKER.unpack(data)
    if magic != NxsMap.FRAME_MARKER_MAGIC:
        raise RecordError(f"a frame marker opens with {data[:4].hex()}, not NXSF")
    if version != NxsMap.FRAME_MARKER_VERSION:
        raise RecordError(f"a frame marker of version {version}, this tool reads version "
                          f"{NxsMap.FRAME_MARKER_VERSION}")
    if crc != (computed := zlib.crc32(data[:Field.CRC32])):
        raise RecordError(f"a frame marker's CRC-32 {crc:08x} does not match its bytes' {computed:08x}")
    for at, mask in ((Field.FLAGS, 0xFF & ~_FLAGS), *((offset, 0xFF) for offset in _RESERVED)):
        if data[at] & mask:
            raise RecordError(f"a frame marker's byte {at} reads {data[at]:#04x}, a bit version "
                              f"{NxsMap.FRAME_MARKER_VERSION} leaves 0")

    return FrameMarker(output=output, mid_exposure=bool(flags & NxsMap.FRAME_MARKER_FLAG_MID_EXPOSURE),
                       frame=frame, exposure_us=exposure_us, time_us=time_us)


__all__ = ["FrameMarker", "MARKER", "decode_marker", "encode_marker"]
