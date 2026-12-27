# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The consumer call of libnxs a Python program makes under a holder (`nxs_consumer.h`): its report of
whether it holds what it opens, its last error and its own count. A holder ends a row that reports no open
within its open bound. Started by hand, no holder's descriptor is named: the report answers `-ENOTCONN`,
loads no library and writes nothing."""

from __future__ import annotations

import ctypes
import errno
import os
import threading
from typing import List

from nxs import _libnxs

#: What names the descriptor of the holder that started the row (`NXS_CONSUMER_FD`).
CONSUMER_FD = "NXS_CONSUMER_FD"
#: The errno of a report with no holder's descriptor.
NOT_CONNECTED = errno.ENOTCONN

_declared: List[ctypes.CDLL] = []
_declaring = threading.Lock()


def _lib() -> ctypes.CDLL:
    """libnxs with the report call declared."""
    lib = _libnxs._load()
    with _declaring:
        if lib not in _declared:
            lib.nxs_consumer_report.restype = ctypes.c_int
            lib.nxs_consumer_report.argtypes = [ctypes.c_uint8, ctypes.c_int16, ctypes.c_uint32]
            _declared.append(lib)

    return lib


def report(held: bool, error: int, count: int) -> int:
    """Write a report to the holder: whether the program holds what it opens, its last error as a negative
    errno or 0, and its own count. 0, `-ENOTCONN` with no holder's descriptor, else the write's negative
    errno."""
    if not os.environ.get(CONSUMER_FD):
        return -NOT_CONNECTED

    return _lib().nxs_consumer_report(1 if held else 0, error, count & 0xFFFFFFFF)


__all__ = ["CONSUMER_FD", "NOT_CONNECTED", "report"]
