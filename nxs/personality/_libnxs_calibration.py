# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A pod's calibration over libnxs-pod (`nxs_device.h`): its record with the mount rotation that the running
personality's `orientation` row holds, what a stream decodes by, and the procedures the pod runs, the methods the pod
client takes (`nxs.personality._libnxs_pod.Pod`)."""

from __future__ import annotations

import ctypes
import dataclasses
import errno
from typing import List, Optional, Tuple

from nxs.personality._libnxs_abi import _CalProgress
from nxs.personality.capabilities import CalibrationRecord
from nxs.personality.running_sensor import active_driver_tag

_RECORD_MAX = 256
#: The row of a sampling personality that holds the mount rotation.
ORIENTATION = "orientation"
#: How often a table that changed while it was read is read again.
_TABLE_READS = 3


class PodCalibration:
    """The pod client's operations on the pod's calibration."""

    #: Every NXS Pod serves its record, so a read of it that fails is no word that there is none.
    _CALIBRATION_SERVED = True
    #: The index of the running personality's `orientation` row where the last load found one.
    _orientation_at: Optional[int] = None

    def _calibration(self) -> Tuple[bytes, int]:
        out = (ctypes.c_uint8 * _RECORD_MAX)()
        length = ctypes.c_size_t(0)
        epoch = ctypes.c_uint8(0)
        rc = self._lib.nxs_device_calibration(self._live(), out, _RECORD_MAX, ctypes.byref(length),
                                              ctypes.byref(epoch))
        if rc == -errno.EAGAIN:
            # Over Cyphal an edit that nobody committed keeps the record from being read until the pod restarts.
            raise OSError(errno.EAGAIN, "the calibration changed at each read, or an edit of it stands open: "
                                        "run again, and nxs <nxs-pod> run reboot where it stays")
        self._check(rc, "calibration")

        return bytes(out[:length.value]), epoch.value

    def read_calibration(self) -> CalibrationRecord:
        """The record in effect, with the mount rotation the running
        personality's `orientation` row holds (0 without one): the record's
        own byte is reserved."""
        return self._mounted(CalibrationRecord.unpack(self._calibration()[0]), self._running_table() or [])

    def _running_table(self) -> Optional[List[dict]]:
        """The running personality's parameters, None where none runs. An empty table is a personality's own where
        the pod names one, all of it read between two equal descriptor epochs."""
        for _attempt in range(_TABLE_READS):
            epoch = self.read_descriptor_epoch()
            table = self.read_capabilities()
            runs = bool(table or self.read_personality_name())
            if self.read_descriptor_epoch() == epoch:
                return table if runs else None

        raise OSError(errno.EAGAIN, "the personality changed at each read of its parameters")

    def _mounted(self, record: CalibrationRecord, table: List[dict]) -> CalibrationRecord:
        """`record` with the code the `orientation` row of `table` holds, 0 for a table without one."""
        row = next((param for param in table if param["name"] == ORIENTATION), None)
        self._orientation_at = None if row is None else row["idx"]

        return dataclasses.replace(record, orientation=0 if row is None else int(row["current"]))

    def _stream_calibration(self) -> Tuple[Optional[CalibrationRecord], int]:
        record, table = CalibrationRecord.unpack(self._calibration()[0]), self._running_table()
        if table is None:
            raise OSError(errno.ENODATA, "no personality runs")
        record = self._mounted(record, table)

        return record, active_driver_tag(self, record)

    def _turned(self, held: Tuple[Optional[CalibrationRecord], int]
                ) -> Optional[Tuple[Optional[CalibrationRecord], int]]:
        """`held` with the code the row holds now, None where the row is not where the last load found it. The row is
        read alone and nothing after it: a set of the row changes neither the record nor the sensor it is bound to,
        and the samples of a running stream wait behind each read. A whole read takes 250 ms over I²C at 400 kHz,
        longer than the pod's queue holds at 500 samples a second."""
        if self._orientation_at is None:
            return held
        row = self._param(self._orientation_at)
        if row is None or row["name"] != ORIENTATION:
            return None
        record, tag = held

        return dataclasses.replace(record, orientation=int(row["current"])), tag

    @property
    def stream_orientation(self) -> Optional[int]:
        """As the base states it, and None for a personality without the row, which has no vector to turn."""
        return super().stream_orientation if self._orientation_at is not None else None

    def read_cal_epoch(self) -> int:
        return self._calibration()[1]

    def write_calibration(self, record: CalibrationRecord, persist: bool = True) -> None:
        packed = record.pack()
        buf = (ctypes.c_uint8 * len(packed))(*packed)
        self._check(self._lib.nxs_device_set_calibration(self._live(), buf, len(packed),
                                                     1 if persist else 0), "calibration")

    def set_orientation(self, rotation: int) -> None:
        self.set_param(ORIENTATION, int(rotation))

    def cal_gyro(self) -> None:
        self._check(self._lib.nxs_device_cal_gyro(self._live()), "gyro calibration")

    def cal_mag_start(self) -> None:
        self._check(self._lib.nxs_device_cal_mag_start(self._live()), "magnetometer calibration")

    def cal_mag_stop(self) -> None:
        self._check(self._lib.nxs_device_cal_mag_stop(self._live()), "magnetometer calibration")

    def cal_abort(self) -> None:
        self._check(self._lib.nxs_device_cal_abort(self._live()), "calibration abort")

    def read_cal_progress(self) -> Tuple[int, int, int]:
        out = _CalProgress()
        self._check(self._lib.nxs_device_cal_progress(self._live(), ctypes.byref(out)),
                    "calibration progress")
        return int(out.state), int(out.coverage), int(out.result)

    def save_calibration(self) -> None:
        self._check(self._lib.nxs_device_cal_save(self._live()), "calibration save")

    def discard_calibration(self) -> None:
        self._check(self._lib.nxs_device_cal_discard(self._live()), "calibration discard")
