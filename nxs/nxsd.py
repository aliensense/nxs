# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""nxsd: the holder of this machine's roots for as long as it runs. It
takes the holder's lock, binds the operator's socket with mode 0600, so a
command that comes while it loads the current generation waits in the
socket's backlog, loads that generation and serves each request on it as one of
the tool's six actions (`nxs.actions.ACTIONS`), while libnxs steps its
roots and starts and ends their consumer rows (`nxs.holder_resident.serve`).
A root not up on its image is brought up by its machine as due work, so
the socket answers while that bring-up runs, and a compose served then
ends it at its next step with the new image. A generation a served
compose activates hands the resident the roots it added. Each action
but `describe` holds the holder's action lock for its whole run
(`Holder.acting`), so two actions on a root never interleave, and a
describe reads the roots during another command's bring-up. What an
action's own runs change, as an NXS Pod's flash or upload, and what the
programs of a root's owner say there, as the rate a delivery check
verified, go to its client as well as to the journal (`Holder.relaying`).
It runs as the operator, in the foreground, in one mode, and exits with the
status of its stop, 0 for SIGTERM. A socket file a dead nxsd left is removed
before the bind, under the holder's lock, and nxsd removes its own when it
ends."""

from __future__ import annotations

import argparse
import errno
import os
import socket
import stat
import sys
from pathlib import Path
from typing import Dict, Mapping, Optional, Sequence

from nxs import generations, holder_resident, requests
from nxs.actions import ACTIONS
from nxs.actions.session import Session
from nxs.holder import Holder, HolderBusy
from nxs.suite.schema_base import DeclarationError

#: Connections the socket queues while nxsd accepts the one before.
BACKLOG = 16
#: The status of an nxsd that could not start.
REFUSED = 1
#: The actions that read the roots and change none: they take no action lock, so `nxs generate`'s poll of
#: `describe` answers while a bring-up runs.
READS = ("describe",)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """`nxsd [--socket PATH]`: hold the roots and serve the socket until a stop; the stop's status."""
    args = _parser().parse_args(argv)
    try:
        held = Holder.take(_say)
    except HolderBusy as busy:
        _say(f"nxsd: {busy}")
        return REFUSED
    try:
        path = Path(args.socket) if args.socket else requests.socket_path()
        try:
            listen = bind(path)
        except OSError as refused:
            _say(f"nxsd: {path}: {refused.strerror or refused}")
            return REFUSED
        bound = path.stat().st_ino
        with listen:
            try:
                # A command that comes while the roots load waits in the socket's backlog.
                _load(held)
                return holder_resident.serve(held, listen, lambda connection: served(connection, held), _say)
            finally:
                unbound(path, bound)
    finally:
        held.close()


def bind(path: Path) -> socket.socket:
    """The listening socket at `path`, mode 0600, its directory made owner-only where missing. A socket file
    a dead nxsd left there is removed first. OSError for a file there that is no socket."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.exists():
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise OSError(errno.EEXIST, "a file that is no socket stands there", str(path))
        path.unlink()
    listen = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listen.bind(str(path))
        os.chmod(path, 0o600)
        listen.listen(BACKLOG)
    except OSError:
        listen.close()
        raise

    return listen


def unbound(path: Path, bound: int) -> None:
    """Remove the socket file at `path` where it is still the one nxsd bound, of inode `bound`, so no tool
    meets a socket no nxsd serves."""
    try:
        if path.is_socket() and path.stat().st_ino == bound:
            path.unlink()
    except OSError:
        # Another nxsd's socket, or none: nothing of this one stands there.
        return


def served(connection: socket.socket, held: Holder) -> None:
    """Serve the one request on `connection` as an action over `held`; a client gone before its request's end
    is said in one line."""
    try:
        requests.serve(connection, held, acted(held, ACTIONS))
    except OSError as gone:
        _say(f"nxsd: a client left before its request ended: {gone}")


def acted(held: Holder, actions: Mapping[str, requests.Action]) -> Dict[str, requests.Action]:
    """`actions` as nxsd serves them over `held`: each but those of `READS` run whole under the holder's
    action lock (`Holder.acting`), what its runs change said to its client as well as to the journal
    (`Holder.relaying`)."""
    def locked(action: requests.Action) -> requests.Action:
        def run(session: Session, args: argparse.Namespace) -> int:
            with held.acting(), held.relaying(session.say):
                return action(session, args)

        return run

    return {name: action if name in READS else locked(action) for name, action in actions.items()}


def _load(held: Holder) -> None:
    """Load the current generation: each root that runs here is opened on the image it wants, and its machine
    brings up each one not up on it once the resident steps it. Nothing where none is current. A generation
    whose declaration this release refuses, as one from before NXS 1.3.0 that an update leaves current, is
    said in the refusal's line and holds no root, so nxsd serves the compose that records the next one. A
    generation at home that is loaded while the shared store's root keeps some is said first
    (`generations.passed_over`). A start
    in the boot a compose stopped for names the generation that waited for it current first
    (`generations.settle_at_start`)."""
    generations.settle_at_start(lambda line: _say(f"nxsd: {line}"), holding=True)
    if (passed := generations.passed_over("nxsd")) is not None:
        _say(passed)
    current = generations.current()
    if current is None:
        _say(generations.left_behind("nxsd") or "nxsd: no generation is current: nxs compose records one")
        return
    try:
        held.load(current)
    except DeclarationError as refused:
        _say(f"nxsd: {refused}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nxsd", description="Hold this machine's roots and serve nxs's requests.")
    parser.add_argument("--socket", metavar="PATH", help="the socket to serve, else the store's run directory's")
    return parser


def _say(line: str) -> None:
    print(line, flush=True)


if __name__ == "__main__":
    sys.exit(main())
