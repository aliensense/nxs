# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The library's calls of one pod client, one thread at a time (`nxs_device.h`). The ROS 2 bridge waits for a pod's
samples on one thread and reads the pod's clock on another, over one handle."""

from __future__ import annotations

import ctypes
import threading

from nxs._libnxs import EREFUSED, _Refusal, live
from nxs.personality._libnxs_device import _load


class Turns:
    """The library's functions, each taken in turn: `turns.nxs_device_save(handle)`.

    `with turns.turn():` holds the client over several calls, and the thread that holds it goes on in it. A handle
    kept beside this object is read inside such a hold, since another thread may close it while this one waits. The
    reason of a refused call is read in the call's own hold, since the library keeps one a handle."""

    def __init__(self, handle: int):
        self._handle = handle
        # Both locks are taken by `with` alone, where a Ctrl-C finds no gap up to Python 3.13. From 3.14 on it finds
        # one in the `with` of any lock. Either lock is the thread's own then, which gets in again and can close.
        self._front = threading.RLock()
        self._client = threading.RLock()
        self._mine = threading.local()

    def turn(self):
        """Wait behind the threads that asked before, and return the lock that holds the client.

        Python's lock is not fair: a thread that lets go and asks again at once gets it before one that waits. So
        the thread that comes next waits at the front, and a later one behind it."""
        if not self._client._is_owned():
            with self._front, self._client:
                pass

        return self._client

    def __getattr__(self, name: str):
        function = getattr(_load(), name)

        def take(*args):
            with self.turn():
                # A thread may have waited here while another one closed the client.
                live(self._handle, "the NXS Pod")
                rc = function(*args)
                if rc == -EREFUSED:
                    self.keep_refusal()
                return rc

        return take

    @property
    def refusal(self) -> _Refusal:
        """The pod's reason for this thread's last refused call."""
        return self._mine.refusal

    def keep_refusal(self) -> None:
        """Read the reason of the call just refused, in the hold of that call."""
        refusal = _Refusal()
        _load().nxs_device_last_refusal(self._handle, ctypes.byref(refusal))
        self._mine.refusal = refusal

    def close(self) -> None:
        """Close the handle once every call before this one is done. No call reaches it from then on."""
        with self.turn():
            handle, self._handle = self._handle, 0
            if handle:
                _load().nxs_device_close(handle)

    def leave(self) -> None:
        """Let no further call reach the handle, which is another's to close."""
        with self.turn():
            self._handle = 0
