# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The runner libraries of a camera port's blocks. The pod block's
description names the NXS Device Interface's (`nxs.personality.description_pod`): the
library whose runner runs a graph image's `pod` blocks and whose C API
reaches a pod, a door and a Cyphal link (`nxs_device.h`). It serves every
device that speaks the interface, an NXS Pod and an NXS Camera alike. The
camera family's runner library runs the `door` and `camera` blocks
(`nxs_camera.h`), and is found beside it. The binding opens the first
(`nxs.personality._libnxs_device`) and loads both into libnxs before a graph's first
run (`nxs._libnxs_graph`)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

#: The suffix of a shared object on this platform.
_SUFFIX = ".dylib" if sys.platform == "darwin" else ".so"
#: The NXS Device Interface's runner library, which the personality family's wheel carries beside libnxs.
RUNNER_LIBRARY = "libnxs-pod" + _SUFFIX
#: The camera family's runner library, which the camera family's wheel carries beside libnxs.
CAMERA_LIBRARY = "libnxs-camera" + _SUFFIX


def library_path(name: str = RUNNER_LIBRARY, beside: Optional[Path] = None) -> str:
    """The runner library's path: the file of that name in this package's
    `_lib` directory, where its family's wheel carries it, else the bare
    name for a library built beside libnxs or on the linker's path."""
    directory = Path(__file__).parent / "_lib" if beside is None else beside
    path = directory / name
    return str(path) if path.is_file() else name
