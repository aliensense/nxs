# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""An NXS Module's schedule over libnxs-pod (`nxs_device.h`, An NXS Module's schedule): what
the device is, the activate that runs a stored schedule on the module's
executor, and the lines of the
device log the link carries, the methods the pod client takes
(`nxs.personality._libnxs_pod.Pod`)."""

from __future__ import annotations

import ctypes
from typing import List, Optional

from nxs.personality._libnxs_device import _load

#: The longest log line the library keeps whole, a diagnostic record's text and its NUL.
_LOG_LINE_MAX = 256


class ModuleSchedule:
    """The pod client's operations on an NXS Module's schedule. The schedule
    reports through the VM state and error code (`read_vm_state`,
    `read_error_code`); its lines come over Cyphal alone."""

    def read_module_kind(self) -> Optional[int]:
        """What the device is (`ModuleKind`), None where the transport serves
        none (Cyphal)."""
        kind = self._identity().module_kind
        return int(kind) or None

    def activate(self, socket: int) -> None:
        """Run the image store socket `socket` holds, as `ACTIVATE` does: an
        NXS Module's schedule on its executor, its main VM parked. The pod
        refuses with DeviceRefused: ENOENT for an empty socket, EBUSY while
        a schedule runs."""
        self._check(_load().nxs_device_activate(self._live(), socket), f"activate socket {socket}")

    def read_log(self) -> List[str]:
        """The pod's log lines the link carried since the last call, oldest
        first; none over I²C, whose map carries no log."""
        lines: List[str] = []
        buf = ctypes.create_string_buffer(_LOG_LINE_MAX)
        while _load().nxs_device_read_log(self._live(), buf, _LOG_LINE_MAX) >= 0:
            lines.append(buf.value.decode("utf-8", errors="replace"))
        return lines
