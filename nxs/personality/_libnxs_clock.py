# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A pod's clock over libnxs-pod (`nxs_device.h`): the read of it, the library's estimate, and the time pushed to the
pod, the methods the pod client takes (`nxs.personality._libnxs_pod.Pod`)."""

from __future__ import annotations

import ctypes
import errno
from dataclasses import dataclass
from typing import Optional

from nxs.personality._libnxs_abi import _TimeExchange, _TimeSync, _TimeSyncFit
from nxs.time_sync import Exchange


@dataclass(frozen=True)
class TimeSync:
    """One time-sync record: the pod's offset to host realtime, the bound,
    the rate, the window the pod holds it for, and its source."""
    offset_us: int
    bound_us: int
    rate_ppb: int
    valid_for_us: int
    source: int
    valid: bool

    def as_tuple(self) -> tuple:
        return (self.offset_us, self.bound_us, self.rate_ppb, self.valid_for_us, self.source,
                self.valid)


class PodClock:
    """The pod client's operations on the pod's clock."""

    def time_exchange(self) -> Optional[Exchange]:
        """The library makes the whole exchange: it takes the bus, then its stamps. So neither the wait for this
        client's turn nor the one for a bus another program holds passes for the pod's time, and a Ctrl-C finds no
        instant where Python holds the bus."""
        made = _TimeExchange()
        if not self._answered(self._lib.nxs_device_time_exchange(self._live(), ctypes.byref(made))):
            return None
        return made.sent_ns, made.landed_ns, made.device_us

    def read_device_time_us(self) -> Optional[int]:
        value = ctypes.c_uint64(0)
        return value.value if self._answered(self._lib.nxs_device_time_us(self._live(), ctypes.byref(value))) else None

    def _answered(self, rc: int) -> bool:
        """Whether a read of the pod's clock that ended with `rc` answered; its error raised where it failed."""
        if rc in (-errno.ENODATA, -errno.ETIMEDOUT):
            return False
        self._check(rc, "time")
        return True

    def time_sync_round(self, pings: int = 8, interval_s: float = 1.0) -> TimeSync:
        """One round on the library's estimator: the pings, the estimate,
        the push, the read-back check."""
        out = _TimeSync()
        self._check(self._lib.nxs_device_time_sync(self._live(), int(pings), int(interval_s * 1000),
                                               ctypes.byref(out)), "time sync")
        return TimeSync(out.offset_us, out.bound_us, out.rate_ppb, out.valid_for_us, out.source,
                        bool(out.valid))

    def time_sync_fit(self) -> bytes:
        """The estimator's fit, for a handle opened after a link flap to adopt."""
        out = _TimeSyncFit()
        self._check(self._lib.nxs_device_time_sync_fit(self._live(), ctypes.byref(out)), "time sync fit")
        return bytes(out.bytes[:out.len])

    def adopt_time_sync_fit(self, fit: bytes) -> None:
        record = _TimeSyncFit(len=len(fit))
        ctypes.memmove(record.bytes, fit, len(fit))
        self._check(self._lib.nxs_device_time_sync_adopt(self._live(), ctypes.byref(record)),
                    "time sync fit")

    def push_time_sync(self, offset_us: int, bound_us: int, rate_ppb: int = 0,
                       valid_for_us: int = 0) -> None:
        record = _TimeSync(offset_us=offset_us, bound_us=bound_us, rate_ppb=rate_ppb,
                           valid_for_us=valid_for_us)
        self._check(self._lib.nxs_device_time_sync_push(self._live(), ctypes.byref(record)),
                    "time sync push")

    def read_time_sync(self) -> tuple:
        out = _TimeSync()
        self._check(self._lib.nxs_device_time_sync_read(self._live(), ctypes.byref(out)), "time sync")
        return TimeSync(out.offset_us, out.bound_us, out.rate_ppb, out.valid_for_us, out.source,
                        bool(out.valid)).as_tuple()
