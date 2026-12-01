# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What an action runs in: the holder of the roots, where its lines go,
how it asks a question, how a root step it holds is taken, the files the
command handed it, whether it answers in JSON and whether nxsd runs it.
In the tool's own process a root step goes through `root_step`. Under
nxsd it rides the request's `root` frame to the tool (`nxs.requests`)."""

from __future__ import annotations

import dataclasses
import shlex
import subprocess
from typing import IO, Callable, Mapping, Optional

from nxs.finding import Finding
from nxs.holder import Holder
from nxs.install import privileged
from nxs.owner import RootStep


@dataclasses.dataclass
class Session:
    """The holder of the roots (None for an action that touches no root),
    the action's line sink, its question (the text and the answer taken
    with no one to ask), its root step's taker (which answers `done`,
    `printed` or `failed`), the files the command handed it by name, and
    whether it answers in JSON and runs under nxsd."""

    holder: Optional[Holder]
    say: Callable[[str], None]
    ask: Callable[[str, str], bool]
    root: Callable[[RootStep], str]
    files: Mapping[str, IO[bytes]]
    json: bool
    resident: bool


def root_step(step: RootStep, say: Callable[[str], None]) -> str:
    """Take the root step `step` in this process. Where root is reachable here (`privileged.reachable`: as
    root, at a terminal, or with no terminal where sudo asks no password) its line is said and its argv runs
    as root (`privileged.as_root`), `done` where it ends 0, else `failed`. Where sudo would ask and no
    terminal can, it answers `printed` and says its line with the one command that takes it under it; a step
    of a staged act says its line, then the act's `privileged.unreachable` line with that command, as
    `privileged.apply` does. A command of the tool's own Python writes no bytecode
    (`privileged.without_bytecode`)."""
    argv = privileged.without_bytecode(step.argv)
    if not privileged.reachable():
        command = [shlex.join(privileged.typed(argv))]
        if step.staged is None:
            say(Finding("", step.line, command))
        else:
            say(step.line)
            say(Finding("", privileged.unreachable(step.staged), command))
        return "printed"
    say(step.line)

    return "done" if subprocess.run(privileged.as_root(argv)).returncode == 0 else "failed"


__all__ = ["Session", "root_step"]
