# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The host's `view`, which runs in the tool. The host block's program `view` answers a link's window: `nxssrc`
on the link into the sink chain the host package states (`frames.sink`). `show` starts each window as a child of
the tool and waits for each, and `check` refuses a host whose GStreamer opens no window."""

from __future__ import annotations

import shlex
import shutil
import signal
import subprocess
from typing import TYPE_CHECKING, Dict, Iterable, Mapping, Sequence

if TYPE_CHECKING:
    from nxs.host.package import HostPackage

#: The program that runs a viewer's pipeline, and the one that says whether GStreamer finds an element.
LAUNCH = "gst-launch-1.0"
INSPECT = "gst-inspect-1.0"
#: The element a window starts on, and the node that installs it.
ELEMENT = "nxssrc"
NODE = "gstreamer"
#: The key of `host.yaml`'s `frames` that states the host's sink chain.
SINK = "sink"
#: What an operator's own command names in place of the sink chain a host package states none of.
OWN_SINK = "<sink chain>"


class NoViewer(Exception):
    """The host opens no window: a program of GStreamer's the view runs is not on `PATH`, or GStreamer finds no
    `nxssrc`. Its steps are the commands that repair it."""

    def __init__(self, fact: str, steps: Sequence[str] = ()) -> None:
        super().__init__(fact)
        self._steps = tuple(steps)

    @property
    def steps(self) -> tuple[str, ...]:
        return self._steps


def argv(package: HostPackage, port: str, link: str) -> list[str]:
    """The viewer's command line for `link` on `port` of `package`: `nxssrc` on the link, then the host's
    sink chain. `HostPackageError` naming the key where the package states none."""
    from nxs.host.package import MANIFEST, HostPackageError

    sink = (package.spec.frames or {}).get(SINK)
    if not sink:
        raise HostPackageError(f"{package.directory / MANIFEST}: the {package.name} host states no frames.{SINK}, "
                               f"the chain a viewer shows a link's frames in")

    return [LAUNCH, ELEMENT, f"port={port}", f"link={link}", "!", *shlex.split(sink)]


def own_command(port: str, link: str) -> str:
    """The viewer an operator types for `link` on `port` where the host package states no sink chain: `nxssrc`
    on the link into a chain of the operator's own."""
    return " ".join([LAUNCH, ELEMENT, f"port={port}", f"link={link}", "!", OWN_SINK])


def view(run, package, solved) -> list[str]:
    """The body of the host block's program `view`: the command line of the window on the link `run` names, on
    the port `solved` reads (`argv`)."""
    return argv(package, solved.port, run.resource)


def check() -> None:
    """`NoViewer` where this host opens no window: its `PATH` lacks `gst-launch-1.0` or `gst-inspect-1.0`, or its
    GStreamer finds no `nxssrc`, the element `nxs install gstreamer` builds and installs."""
    for program in (LAUNCH, INSPECT):
        if shutil.which(program) is None:
            raise NoViewer(f"{program}, a program the view runs, is not on this host's PATH")
    found = subprocess.run([INSPECT, "--exists", ELEMENT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=False)
    if found.returncode != 0:
        raise NoViewer(f"this host's GStreamer has no element {ELEMENT}, which the {NODE} node installs",
                       [f"nxs install {NODE}"])


def show(windows: Mapping[str, Sequence[str]]) -> Dict[str, int]:
    """Start each window's command line as a child of this process, all before any wait, then wait for each: each
    window's exit status by its name. An interrupt sends SIGINT to each child started, waits for each, answers 0."""
    children: Dict[str, subprocess.Popen] = {}
    try:
        for name, command in windows.items():
            children[name] = subprocess.Popen(list(command))
        return {name: child.wait() for name, child in children.items()}
    except KeyboardInterrupt:
        _end(children.values(), signal.SIGINT)
        return dict.fromkeys(children, 0)


def _end(children: Iterable[subprocess.Popen], number: int) -> None:
    """Send each of `children` the signal `number` and wait for each. A further interrupt kills them."""
    try:
        for child in children:
            child.send_signal(number)
        for child in children:
            child.wait()
    except KeyboardInterrupt:
        _end(children, signal.SIGKILL)
