# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The generic Linux host's frame library (`FRAMES_LIBRARY`): the camera family's plain V4L2 session, which
reads each link's capture node from its record. A program outside the tool loads it by its path
(`library_path`)."""

from __future__ import annotations

import functools
from pathlib import Path

from nxs.host import package as host_package

#: The frame library the package's wheel carries.
FRAMES_LIBRARY = "libnxs-v4l2.so"


#: The frame library's path in this package's directory, where the host's wheel carries it, else its bare name
#: (`nxs.host.package.library_path`); `name` and `beside` name another library or directory.
library_path = functools.partial(host_package.library_path, name=FRAMES_LIBRARY, beside=Path(__file__).parent)
