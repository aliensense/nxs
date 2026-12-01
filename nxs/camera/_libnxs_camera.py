# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Where libnxs-camera is, the camera family's runner library, and the
refusal of a host where it is not or does not load. The tool finds it as it
finds libnxs-pod (`nxs.personality._libnxs_device.find`): at
`$NXS_LIBNXS_CAMERA`, then beside libnxs, then in the package's `_lib`
directory, where the camera family's wheel carries it."""

from __future__ import annotations

import ctypes
import functools
import os
from typing import Optional, Tuple

from nxs import _libnxs as _base
from nxs import device_library
from nxs.personality._libnxs_device import find

#: The variable that names the library, as `NXS_LIBNXS_POD` names libnxs-pod.
CAMERA_ENV = "NXS_LIBNXS_CAMERA"
#: The step that names the library by its path.
CAMERA_NAMED = f"{CAMERA_ENV}=<path to libnxs-camera>"
#: The install of the family wheel that carries the library, as the user installs it.
CAMERA_INSTALL = "nxs install camera (the camera family's wheel carries libnxs-camera)"

#: Where the library is, or LibraryMissing.
camera_library_path = functools.partial(find, CAMERA_ENV, device_library.CAMERA_LIBRARY)


def camera_refusal() -> Optional[Tuple[str, Tuple[str, ...]]]:
    """Why no action reaches a camera block on this host: `(fact, next
    steps)` of the library where it is not or does not load, None where it
    loads."""
    try:
        path = camera_library_path()
    except _base.LibraryMissing:
        env = os.environ.get(CAMERA_ENV)
        if env:
            return (f"libnxs-camera is not at {env}, the path {CAMERA_ENV} names",
                    (f"unset {CAMERA_ENV}: the tool takes the library beside libnxs", CAMERA_NAMED))
        beside = _base.library_path().parent / device_library.CAMERA_LIBRARY
        return f"libnxs-camera is not at {beside}, beside libnxs", (CAMERA_INSTALL, CAMERA_NAMED)
    try:
        ctypes.CDLL(str(path))
    except OSError as exc:
        return f"libnxs-camera at {path} does not load ({exc})", (CAMERA_INSTALL, CAMERA_NAMED)
    return None
