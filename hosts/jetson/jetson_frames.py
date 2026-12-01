# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's frame library (`FRAMES_LIBRARY`): a link's Argus session, which runs the capture stack's ISP
and exposure loop, so each frame is the stack's image, RGB8 from the video image compositor or the MONO8 luma
plane for a monochrome sensor. A program outside the tool loads it by its path (`library_path`)."""

from __future__ import annotations

import functools
from pathlib import Path

from nxs.host import package as host_package

#: The frame library the Jetson package's wheel carries.
FRAMES_LIBRARY = "libnxs-argus.so"


#: The frame library's path in this package's directory, where the host's wheel carries it, else its bare name
#: (`nxs.host.package.library_path`); `name` and `beside` name another library or directory.
library_path = functools.partial(host_package.library_path, name=FRAMES_LIBRARY, beside=Path(__file__).parent)
