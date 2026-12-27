# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The start of the `ros2` node's rows (`consumers`), in the ROS 2 environment the node's install recorded
(`ros2_package.recorded`), so no row carries that environment:

    python3 -m aliensense_nxs_ros2.start [--environment <record>] <camera_node> <port> <link> [<option>...]
    python3 -m aliensense_nxs_ros2.start [--environment <record>] --run <program> [<arg>...]

`--environment` names the install's record, as `nxs compose` found it in the operator's shell: nxsd's
environment names no data directory of the operator's, so the start reads the record its row names.

The first holds the claim its row states, `<port>-<link>`, for the node's life, the line a set beside the image
processor's loop names (`nxs.consumers.claim_path`). It binds the link's frames socket at
`<state store>/frames/<port>-<link>` under its lock, runs the camera node on the rest of the line with the
listener by `--frames-fd` and the holder's descriptor, and removes the socket at the node's end
(`nxs.camera.listener.serve`). Every consumer of the link attaches there. The second runs `program`, an encoded
node or the sample bridge, on the rest of the line, and its row states no claim. Each exits with its program's
status, an interrupt's and a SIGTERM's handed on to it; 1 where the claim does not take, said in its words as
libnxs says them, another start serves the link or the program does not start, and 2 for a line with no node,
port and link or no program.
Where no install recorded an environment, the program runs in the start's own."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence

from nxs import consumers, store
from nxs.camera import listener
from nxs.finding import LockRefused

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
        # The node inherits the claim, so the claim lives while the start or its node does.
        with _claimed(port, link) as claim:
            return listener.serve(port, link, PROGRAM, lambda fd: [*given, listener.FRAMES_FD, str(fd)], PROGRAM,
                                  lambda line, pass_fds: popen(line, env=environment, pass_fds=(*pass_fds, claim)))
    except _NotTaken as refused:
        print(f"{PROGRAM}: {refused}", file=sys.stderr)
        return 1
    except OSError as failed:
        print(f"{PROGRAM}: {port}/{link}: {given[0]} does not start ({failed.strerror})", file=sys.stderr)
        return 1


class _NotTaken(Exception):
    """A take of the link's claim that failed, in its line (`consumers.take_failure`)."""


@contextlib.contextmanager
def _claimed(port: str, link: str) -> Iterator[int]:
    """The descriptor of the claim of link `link` of port `port`, held with the start's line (`_holder_line`)
    until the block ends; `_NotTaken` in the claim's words where it does not take, never the node's."""
    try:
        claim = consumers.take_claim(consumers.link_claim(port, link), _holder_line())
    except (store.Held, LockRefused, OSError) as failed:
        raise _NotTaken(consumers.take_failure(f"{port}/{link}", failed)) from None
    try:
        yield claim
    finally:
        os.close(claim)


def _holder_line() -> str:
    """The line the start holds its row's claim with, which a set beside the image processor's loop prints
    (`nxs.actions.values._loop`): the starter, nxsd where it handed the start its holder's descriptor, else
    `nxs-camera`, and the start's pid. That is the process a user stops: the start hands SIGTERM and SIGINT on
    to its node (`listener.waited`). It is the id of the row's process group too, which a starter signals."""
    starter = "nxsd" if listener.holder(os.environ) else "nxs-camera"

    return f"the capture session of {starter}'s camera node (pid {os.getpid()})"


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
