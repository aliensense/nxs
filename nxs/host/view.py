# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The body of the host block's program `view`, which runs in the tool: `nxssrc` on the link the run names,
into the sink chain the host package states (`frames.sink`)."""

from __future__ import annotations

import errno
import shlex
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nxs.host.package import HostPackage

#: The program that runs a viewer's pipeline.
LAUNCH = "gst-launch-1.0"
#: The key of `host.yaml`'s `frames` that states the host's sink chain.
SINK = "sink"
#: What an operator's own command names in place of the sink chain a host package states none of.
OWN_SINK = "<sink chain>"


def argv(package: HostPackage, port: str, link: str) -> list[str]:
    """The viewer's command line for `link` on `port` of `package`: `nxssrc` on the link, then the host's
    sink chain. `HostPackageError` naming the key where the package states none."""
    from nxs.host.package import MANIFEST, HostPackageError

    sink = (package.spec.frames or {}).get(SINK)
    if not sink:
        raise HostPackageError(f"{package.directory / MANIFEST}: the {package.name} host states no frames.{SINK}, "
                               f"the chain a viewer shows a link's frames in")

    return [LAUNCH, "nxssrc", f"port={port}", f"link={link}", "!", *shlex.split(sink)]


def own_command(port: str, link: str) -> str:
    """The viewer an operator types for `link` on `port` where the host package states no sink chain: `nxssrc`
    on the link into a chain of the operator's own."""
    return " ".join([LAUNCH, "nxssrc", f"port={port}", f"link={link}", "!", OWN_SINK])


def view(run, package, solved) -> int:
    """Run the viewer of the link `run` names on the port `solved` reads and answer its exit, `-EINVAL`
    where the run names no link."""
    if run.resource is None:
        return -errno.EINVAL

    return subprocess.run(argv(package, solved.port, run.resource), check=False).returncode
