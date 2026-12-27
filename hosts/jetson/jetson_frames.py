# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's frame library (`FRAMES_LIBRARY`): a link's Argus session, which runs the capture stack's ISP
and exposure loop, so each frame is the stack's image, RGB8 from the video image compositor or the MONO8 luma
plane for a monochrome sensor. A program outside the tool loads it by its path (`library_path`).

The capture stack's interfaces differ in layout between Jetson Linux releases, so the package's wheel carries
one build a release, each compiled against that release's headers. The install lays the build of the release
the machine runs at the one path the tool loads (`place`)."""

from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from nxs.finding import Finding
from nxs.host import package as host_package
from nxs.install.refusal import InstallError

if TYPE_CHECKING:
    from nxs.host.package import HostPackage

#: The frame library the Jetson package's wheel carries.
FRAMES_LIBRARY = "libnxs-argus.so"
#: The command that names the release the host runs.
DESCRIBE = "nxs describe host"


#: The frame library's path in this package's directory, where the host's wheel carries it, else its bare name
#: (`nxs.host.package.library_path`); `name` and `beside` name another library or directory.
library_path = functools.partial(host_package.library_path, name=FRAMES_LIBRARY, beside=Path(__file__).parent)


def place(package: HostPackage) -> Optional[Finding]:
    """Lay the build of the frame library for the release the machine runs at the path the tool loads
    (`HostPackage.frames`), as a link to it beside that path, which an install on another release replaces.
    Where the package carries a build for no release, the library at that path was built where it stands and
    stays. Where it carries none for the running release, nothing stays at that path, and the refusal's line.
    InstallError where the link does not lay."""
    loaded = Path(package.frames()[0])
    carried = sorted(build.parent.name for build in loaded.parent.glob(f"*/{loaded.name}"))
    if not carried:
        return None
    release = package.release()
    staged = loaded.with_name(f".{loaded.name}.placing")
    try:
        staged.unlink(missing_ok=True)
        if release not in carried:
            loaded.unlink(missing_ok=True)
            return Finding("", f"{package.name}: this nxs carries the frame library for {', '.join(carried)}, "
                               f"and this host runs {release or 'a release that does not read'}", [DESCRIBE])
        staged.symlink_to(Path(release) / loaded.name)
        os.replace(staged, loaded)
    except OSError as exc:
        raise InstallError(f"{loaded} does not lay: {exc.strerror or exc}", f"ls -l {loaded.parent}") from None

    return None
