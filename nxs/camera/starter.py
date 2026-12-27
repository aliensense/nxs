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
import contextlib
import os
import queue
import signal
import subprocess
import sys
import time
from typing import Dict, List, Mapping, Optional

from nxs import consumers, generations, store
from nxs.consumers import Consumer
from nxs.finding import LockRefused
from nxs.records.fields import RecordError

#: The program's name.
PROGRAM = "nxs-camera"
#: How long one wait for an ended owner lasts, in seconds.
WAIT_S = 0.25
#: How long one wait for an ended owner's process group lasts, in seconds.
GROUP_WAIT_S = 0.05
#: Milliseconds in a second.
MS_PER_S = 1000


def main(argv: Optional[List[str]] = None) -> int:
    """`nxs-camera <port> [<link>]`: the owners run until SIGINT or SIGTERM
    ends them; 0 then, 1 where every owner ended by itself, and 2 for a
    command line it does not read. A run in the boot a compose stopped for
    names the generation that waited for it current first
    (`generations.settle_at_start`).

    Raises:
        SystemExit: In its lines: no composed generation, no root of the
            port or one whose file does not read, no row that claims the
            link, a claim another process holds, a holder of the roots,
            or a store this user may not read.
    """
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Run a camera port's owners with no nxsd.")
    parser.add_argument("port", help="the camera port, a root of the current generation")
    parser.add_argument("link", nargs="?", help="one link of the port, its owner alone")
    args = parser.parse_args(argv)
    if (said := generations.at_start()) is not None:
        print(f"{PROGRAM}: {said}", file=sys.stderr)
    generations.settle_at_start(lambda line: print(f"{PROGRAM}: {line}", file=sys.stderr))
    try:
        rows = wanted(args.port, args.link)
    except RecordError as refused:
        raise SystemExit(str(refused)) from None
    # The handler may run inside itself and inside the wait of `serve`. `SimpleQueue.put` is safe there, and the lock of
    # a `threading.Event` would wait for its own thread.
    stops: queue.SimpleQueue = queue.SimpleQueue()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda signum, frame: stops.put(signum))

    return serve(start(rows), stops, {row.name: row.grace_ms / MS_PER_S for row in rows})


def wanted(port: str, link: Optional[str]) -> List[Consumer]:
    """The rows of the root `port` in the current generation that claim
    `link`, or each link of the port where none is named, in the root's
    order.

    Raises:
        SystemExit: In its lines (`main`).
    """
    generation = generations.current()
    if generation is None:
        raise SystemExit(generations.left_behind(port)
                         or f"{port}: no composed generation holds the port's image\n  - nxs compose")
    if port not in generation.roots():
        raise SystemExit(f"{port}: the current generation holds no root {port} "
                         f"(roots {', '.join(generation.roots()) or 'none'})\n  - nxs describe")
    rows = [row for row in map(consumers.row_of, generation.root(port).consumers) if _claims(row, port, link)]
    if not rows:
        subject = f"{port}/{link}: no consumer of the link" if link else f"{port}: no consumer of its links"
        raise SystemExit(f"{subject} is drawn in the current generation\n  - nxs generate --draw")
    if (refused := _refusal(port, link, rows)) is not None:
        raise SystemExit(refused)

    return rows


def _refusal(port: str, link: Optional[str], rows: List[Consumer]) -> Optional[str]:
    """The line that refuses the start of `rows` on `port`: a holder of the roots, a claim another process
    holds, or a store this user may not read, in the claim's words (`consumers.take_failure`); None for none."""
    try:
        # A read makes nothing: the run directory is the tool's holder's to make.
        if (held := store.holder_of(store.state_dir() / store.RUN_DIR / store.HOLDER_LOCK)) is not None:
            return f"{port}: {held} serves the port's cameras: {PROGRAM} starts none"
        return next((refused for row in rows
                     if (refused := consumers.claim_refusal(port, _link(row, port), row)) is not None), None)
    except (LockRefused, OSError) as failed:
        return consumers.take_failure(f"{port}/{link}" if link else port, failed)


def start(rows: List[Consumer]) -> Dict[str, subprocess.Popen]:
    """Each row's process, by the row's name: its command line, with its
    environment lines over this process's, in a session of its own."""
    return {row.name: subprocess.Popen(list(row.argv), env={**os.environ, **row.env}, start_new_session=True)
            for row in rows}


def serve(children: Dict[str, subprocess.Popen], stops: queue.SimpleQueue,
          graces: Optional[Mapping[str, float]] = None) -> int:
    """Wait on `children` until a signal enters `stops` or every one ended, each end
    said with its status: 0 for a stop, 1 where every child ended by itself.
    Each child's process group ends with it, by itself or at the stop, past
    its row's grace in `graces` by name, else a row's default
    (`_end_groups`), so no node it started outlives it holding its claim."""
    running = dict(children)
    grace = {name: (graces or {}).get(name, Consumer.grace_ms / MS_PER_S) for name in children}
    stopped = False
    while running and not (stopped := _stopped(stops)):
        for name, child in list(running.items()):
            if (status := child.poll()) is not None:
                print(f"{PROGRAM}: {name} ended with status {status}", file=sys.stderr)
                _end_groups({name: child}, grace)
                del running[name]
    _end_groups(running, grace)

    return 0 if stopped or not stops.empty() else 1


def _stopped(stops: queue.SimpleQueue) -> bool:
    """Whether a signal enters `stops` within `WAIT_S`."""
    try:
        stops.get(timeout=WAIT_S)
    except queue.Empty:
        return False

    return True


def _end_groups(children: Dict[str, subprocess.Popen], grace: Mapping[str, float]) -> None:
    """End each process group `children` lead, by name: SIGTERM, then SIGKILL to each group a process of which
    outlives its own grace in `grace`, each leader reaped. Each row runs in a session of its own, so its
    group's id is its pid: the group holds a start's node, as nxsd signals it."""
    for child in children.values():
        _signal_group(child, signal.SIGTERM)
    began = time.monotonic()
    for name, child in children.items():
        while _group_runs(child) and time.monotonic() < began + grace[name]:
            time.sleep(GROUP_WAIT_S)
        if _group_runs(child):
            _signal_group(child, signal.SIGKILL)
        child.wait()


def _group_runs(child: subprocess.Popen) -> bool:
    """Whether a process of the group `child` leads runs, its leader reaped once it ended."""
    if child.poll() is None:
        return True
    try:
        os.killpg(child.pid, 0)
    except ProcessLookupError:
        return False

    return True


def _signal_group(child: subprocess.Popen, number: int) -> None:
    """Send `number` to the process group `child` leads; a group that ended takes none."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(child.pid, number)


def _claims(row: Consumer, port: str, link: Optional[str]) -> bool:
    """Whether `row` claims link `link` of `port`, or any link of it where `link` is None."""
    if row.claim is None:
        return False

    return row.claim == consumers.link_claim(port, link) if link else row.claim.startswith(f"{port}-")


def _link(row: Consumer, port: str) -> str:
    """The link `row`'s claim names on `port`."""
    return str(row.claim)[len(port) + 1:]


__all__ = ["PROGRAM", "main", "serve", "start", "wanted"]
