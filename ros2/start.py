# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The start of the `ros2` node's rows (`consumers`), in the ROS 2 environment the node's install recorded
(`ros2_package.recorded`), so no row carries that environment:

    python3 -m aliensense_nxs_ros2.start [--environment <record>] <camera_node> <port> <link> [<option>...]
    python3 -m aliensense_nxs_ros2.start [--environment <record>] --run <program> [<arg>...]

`--environment` names the install's record, as `nxs compose` found it in the operator's shell: nxsd's
environment names no data directory of the operator's, so the start reads the record its row names.

The first binds the link's frames socket at `<state store>/frames/<port>-<link>` under its lock, runs the camera
node on the rest of the line with the listener by `--frames-fd` and the holder's descriptor, and removes the
socket at the node's end (`nxs.camera.listener.serve`). Every consumer of the link attaches there. The second
runs `program`, an encoded node or the sample bridge, on the rest of the line. Each exits with its program's
status, an interrupt's and a SIGTERM's handed on to it; 1 where another start serves the link or the program
does not start, and 2 for a line with no node, port and link or no program. Where no install recorded an
environment, the program runs in the start's own."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from nxs.camera import listener

from . import ros2_package

#: The name the link's lock line gives the start.
PROGRAM = "camera_node"
#: The line's leading words: the node, the port and the link.
LEADING = 3
#: The word of a line that runs a program other than the camera node.
RUN = "--run"
#: The word that names the record of the ROS 2 environment the start applies.
ENVIRONMENT = "--environment"


def main(argv: Optional[Sequence[str]] = None, popen: Callable[..., Any] = subprocess.Popen) -> int:
    """The row's program in the recorded environment; its exit status (the module's line)."""
    given: List[str] = list(sys.argv[1:] if argv is None else argv)
    record = Path(given[1]) if given[:1] == [ENVIRONMENT] and len(given) > 1 else None
    given = given[2:] if record is not None else given
    if given[:1] == [RUN]:
        return _run(given[1:], popen, record)
    if len(given) < LEADING:
        print(f"usage: python3 -m {__name__} <camera_node> <port> <link> [<option>...]", file=sys.stderr)
        return 2
    environment = _environment(record)
    port, link = given[1], given[2]
    try:
        return listener.serve(port, link, PROGRAM, lambda fd: [*given, listener.FRAMES_FD, str(fd)], PROGRAM,
                              lambda line, **kw: popen(line, env=environment, **kw))
    except OSError as failed:
        print(f"{PROGRAM}: {port}/{link}: {given[0]} does not start ({failed.strerror})", file=sys.stderr)
        return 1


def _run(line: List[str], popen: Callable[..., Any], record: Optional[Path]) -> int:
    """`line`'s program in the recorded environment, with the holder's descriptor its environment names, so its
    report reaches the holder (`listener.holder`); its exit status, 1 where it does not start."""
    if not line:
        print(f"usage: python3 -m {__name__} {RUN} <program> [<arg>...]", file=sys.stderr)
        return 2
    subject = os.path.basename(line[0])
    try:
        return listener.waited(popen(line, env=_environment(record), pass_fds=listener.holder(os.environ)))
    except OSError as failed:
        print(f"{subject}: {line[0]} does not start ({failed.strerror})", file=sys.stderr)
        return 1


def _environment(record: Optional[Path]) -> Dict[str, str]:
    """This process's environment with the ROS 2 environment the node's install recorded over it, at `record`
    where the row names it, this process's alone where no install recorded one."""
    return {**os.environ, **(ros2_package.recorded(record) or {})}


__all__ = ["ENVIRONMENT", "PROGRAM", "RUN", "main"]

if __name__ == "__main__":
    sys.exit(main())
