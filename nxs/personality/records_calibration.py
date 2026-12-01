# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The INSTANCE_CAL record: the calibration a personality takes, the size
and the layout of the record `MapReg.CALIBRATION` serves while it runs, and
the names of its procedures, each at its place, the argument of
`Cmd.PROC_START`. The head is `InstanceCalField` in constants/nxs_map.yaml;
the names follow it, each a length byte and its ASCII."""

from __future__ import annotations

import dataclasses
import struct
from typing import Tuple

from nxs._generated_constants import Calibration, NxsDriverImage, NxsMap
from nxs.records.fields import RecordError

INSTANCE_CAL = NxsDriverImage.TrailerRecord.INSTANCE_CAL
#: The head: the record's size, its layout and the procedure count.
HEAD = struct.Struct("<HBB")
assert HEAD.size == NxsMap.INSTANCE_CAL_HEAD_SIZE


@dataclasses.dataclass(frozen=True)
class InstanceCal:
    """The calibration a personality takes: its record's size and layout
    and its procedures by name, in the order `Cmd.PROC_START` takes them."""

    record_size: int
    layout: int
    procedures: Tuple[str, ...] = ()


#: A sampling personality whose outputs ride a frame: the IMU layout and its procedures in the
#: calibration engine's order (`CalProcedure`).
IMU = InstanceCal(Calibration.RECORD_SIZE, Calibration.CalLayout.IMU,
                  tuple(Calibration.CalProcedure._NAMES[i].lower()
                        for i in sorted(Calibration.CalProcedure._NAMES)))


def encode_instance_cal(cal: InstanceCal, what: str) -> bytes:
    """The INSTANCE_CAL payload. RecordError names a field it cannot carry."""
    if not 0 <= cal.record_size <= 0xFFFF or not 0 <= cal.layout <= 0xFF or len(cal.procedures) > 0xFF:
        raise RecordError(f"{what}: a calibration record of {cal.record_size} B, layout {cal.layout} and "
                          f"{len(cal.procedures)} procedures does not fit the record")
    out = bytearray(HEAD.pack(cal.record_size, cal.layout, len(cal.procedures)))
    for name in cal.procedures:
        raw = str(name).encode("ascii")
        if not 1 <= len(raw) <= NxsMap.LABEL_CHARS_MAX:
            raise RecordError(f"{what}: procedure {name!r} takes 1 to {NxsMap.LABEL_CHARS_MAX} characters")
        out += bytes([len(raw)]) + raw
    return bytes(out)


def decode_instance_cal(payload: bytes) -> InstanceCal:
    """An INSTANCE_CAL payload back. RecordError for one cut short."""
    if len(payload) < HEAD.size:
        raise RecordError(f"INSTANCE_CAL record of {len(payload)} B holds no head")
    size, layout, count = HEAD.unpack_from(payload)
    at, names = HEAD.size, []
    for _ in range(count):
        if at >= len(payload) or at + 1 + payload[at] > len(payload):
            raise RecordError("INSTANCE_CAL record cut short in its procedures")
        names.append(payload[at + 1:at + 1 + payload[at]].decode("ascii"))
        at += 1 + payload[at]
    return InstanceCal(size, layout, tuple(names))


__all__ = ["IMU", "INSTANCE_CAL", "InstanceCal", "decode_instance_cal", "encode_instance_cal"]
