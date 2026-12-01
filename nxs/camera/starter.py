# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs-camera <port> [<link>]`: the owners of a port's links' frames, run
on a host where nxsd does not run. The owner of a link is the consumer row
of the port's root that claims the link (`<port>-<link>`), in the current
generation: the camera node a drawn `ros2.frames` connection states. The
program starts the row of the link named, or of every link of the port, by
the row's command line and environment, as nxsd's resident starts it, and
stays their parent until SIGINT or SIGTERM ends them. Each owner takes its
claim when it opens the link, so a claim another process holds refuses the
start, and so does a holder of the roots: nxsd starts their consumers
itself. The frames work runs in the owners; this process only waits."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
from typing import Dict, List, Optional

from nxs import consumers, generations, store
from nxs.consumers import Consumer

#: The program's name.
PROGRAM = "nxs-camera"
#: How long one wait for an ended owner lasts, in seconds.
WAIT_S = 0.25
#: Milliseconds in a second.
MS_PER_S = 1000


def main(argv: Optional[List[str]] = None) -> int:
    """`nxs-camera <port> [<link>]`: the owners run until SIGINT or SIGTERM
    ends them; 0 then, 1 where every owner ended by itself, and 2 for a
    command line it does not read.

    Raises:
        SystemExit: In its lines: no composed generation, no root of the
            port, no row that claims the link, a claim another process
            holds, or a holder of the roots.
    """
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Run a camera port's owners with no nxsd.")
    parser.add_argument("port", help="the camera port, a root of the current generation")
    parser.add_argument("link", nargs="?", help="one link of the port, its owner alone")
    args = parser.parse_args(argv)
    rows = wanted(args.port, args.link)
    stop = threading.Event()

    def stopped(_signum, _frame) -> None:
        stop.set()

    signal.signal(signal.SIGINT, stopped)
    signal.signal(signal.SIGTERM, stopped)

    return serve(start(rows), stop)


def wanted(port: str, link: Optional[str]) -> List[Consumer]:
    """The rows of the root `port` in the current generation that claim
    `link`, or each link of the port where none is named, in the root's
    order.

    Raises:
        SystemExit: In its lines (`main`).
    """
    generation = generations.current()
    if generation is None:
        raise SystemExit(f"{port}: no composed generation holds the port's image\n  - nxs compose")
    if port not in generation.roots():
        raise SystemExit(f"{port}: the current generation holds no root {port} "
                         f"(roots {', '.join(generation.roots()) or 'none'})\n  - nxs describe")
    rows = [row for row in map(consumers.row_of, generation.root(port).consumers) if _claims(row, port, link)]
    if not rows:
        subject = f"{port}/{link}: no consumer of the link" if link else f"{port}: no consumer of its links"
        raise SystemExit(f"{subject} is drawn in the current generation\n  - nxs generate --draw")
    if (held := store.holder_of(store.run_dir() / store.HOLDER_LOCK)) is not None:
        raise SystemExit(f"{port}: {held} serves the port's cameras: {PROGRAM} starts none")
    for row in rows:
        if (refused := consumers.claim_refusal(port, _link(row, port), row)) is not None:
            raise SystemExit(refused)

    return rows


def start(rows: List[Consumer]) -> Dict[str, subprocess.Popen]:
    """Each row's process, by the row's name: its command line, with its
    environment lines over this process's, in a session of its own."""
    return {row.name: subprocess.Popen(list(row.argv), env={**os.environ, **row.env}, start_new_session=True)
            for row in rows}


def serve(children: Dict[str, subprocess.Popen], stop: threading.Event,
          grace_s: float = Consumer.grace_ms / MS_PER_S) -> int:
    """Wait on `children` until `stop` is set or every one ended, each end
    said with its status: 0 for a stop, after each child is sent SIGTERM and,
    past `grace_s`, SIGKILL; 1 where every child ended by itself."""
    running = dict(children)
    while running and not stop.wait(WAIT_S):
        for name, child in list(running.items()):
            if (status := child.poll()) is not None:
                print(f"{PROGRAM}: {name} ended with status {status}", file=sys.stderr)
                del running[name]
    if not stop.is_set():
        return 1
    for child in running.values():
        child.terminate()
    for child in running.values():
        try:
            child.wait(grace_s)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

    return 0


def _claims(row: Consumer, port: str, link: Optional[str]) -> bool:
    """Whether `row` claims link `link` of `port`, or any link of it where `link` is None."""
    if row.claim is None:
        return False

    return row.claim == f"{port}-{link}" if link else row.claim.startswith(f"{port}-")


def _link(row: Consumer, port: str) -> str:
    """The link `row`'s claim names on `port`."""
    return str(row.claim)[len(port) + 1:]


__all__ = ["PROGRAM", "main", "serve", "start", "wanted"]
