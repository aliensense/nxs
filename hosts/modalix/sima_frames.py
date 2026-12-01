# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's frame library (`FRAMES_LIBRARY`): a link's session pulls
its raw channel on a thread of its own and hands out the ISP's colour
image under SiMa's 3A, or a monochrome sensor's top 8 bits under the
library's exposure law, and sets the link's camera door. A program outside
the tool loads it by its path (`library_path`) with the tuning directory
(`tuning_dir`), the package's `frames.data`. A colour session reads its
camera's tuning file there, named in its capture record (`TUNING_KEY`)."""

from __future__ import annotations

import functools
from pathlib import Path

from nxs import store
from nxs.host import package as host_package

#: The frame library the Modalix package's wheel carries.
FRAMES_LIBRARY = "libnxs-modalix.so"
#: The state store's directory of the cameras' tuning files, which the
#: operator's programs write and the camera nodes read.
TUNING_DIR = "modalix-tuning"
#: The capture record's key that names a link's tuning file in the tuning directory.
TUNING_KEY = "tuning_file"


#: The frame library's path in this package's directory, where the host's wheel carries it, else its bare name
#: (`nxs.host.package.library_path`); `name` and `beside` name another library or directory.
library_path = functools.partial(host_package.library_path, name=FRAMES_LIBRARY, beside=Path(__file__).parent)


def tuning_dir() -> Path:
    """The directory of the cameras' tuning files for SiMa's 3A module."""
    return store.state_dir() / TUNING_DIR


def tuning_name(capture_id: int) -> str:
    """The tuning file of the camera on capture node `capture_id`, by its name in the tuning directory."""
    return f"video{int(capture_id)}.yaml"
