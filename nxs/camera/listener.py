# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The listener of a frames output and the start that serves it, which a link's camera node and an encoder
node's program both run under. The listener is one local sequenced-packet socket at
`<state store>/frames/<name>-<output>`, the path the frame library's consumers connect to (`bind`): a link's
at `<port>-<link>`, an encoder's at `<node>-encoded`. The start binds it under the output's lock, `<path>.lock`,
whose line names the start, hands it to the program by `--frames-fd` with the holder's descriptor, and waits
for the program (`serve`). A socket the lock's holder finds at the path is one an ended start left, and is
removed before the bind. The listener removes its path and frees the lock at its close. A link whose root
holds its owner's row, the row that claims it, is served by that row's start alone (`owned`)."""

from __future__ import annotations

import contextlib
import errno
import os
import signal
import socket
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, List, Mapping, Tuple

from nxs import consumers, generations, store
from nxs.finding import LockRefused

#: The store's directory of the frames sockets and their locks.
FRAMES_DIR = "frames"
#: The socket's kind: a packet arrives whole, and a descriptor rides beside it.
KIND = socket.SOCK_SEQPACKET
#: The connections that queue while the program accepts none: two for each of an output's 8 seats.
BACKLOG = 16
#: The option that names the listener on the program's command line.
FRAMES_FD = "--frames-fd"
#: The socket's mode: the operator's programs connect to it.
MODE = 0o660
#: What names the descriptor of the holder that started the row (`nxs_consumer.h`), which the program reports on.
CONSUMER_FD = "NXS_CONSUMER_FD"


def path(name: str, output: str) -> Path:
    """The output's socket path in the state store: `<state store>/frames/<name>-<output>`."""
    return store.state_dir() / FRAMES_DIR / f"{name}-{output}"


class Listener:
    """One output's listening socket, held with the output's lock."""

    def __init__(self, where: Path, listening: socket.socket, lock: int) -> None:
        self._where = where
        self._socket = listening
        self._lock = lock

    def close(self) -> None:
        """The path removed, the socket closed and the lock freed. A second close does nothing."""
        if self._lock < 0:
            return
        _remove_socket(self._where)
        self._socket.close()
        os.close(self._lock)
        self._lock = -1

    def fileno(self) -> int:
        return self._socket.fileno()


def bind(name: str, output: str, program: str) -> Listener:
    """The output's listener, bound under its lock with mode `MODE`; `program` names this process in the lock's
    line. A lock another start holds refuses the bind with its holder's line (`OSError` `EBUSY`)."""
    where = path(name, output)
    where.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock = store.take(f"{where}.lock", f"{program} (pid {os.getpid()})")
    except store.Held as held:
        raise OSError(errno.EBUSY, f"{name}/{output}: {held.holder or store.NO_LINE} serves the link already\n"
                                   f"  - attach to it, or end it first") from None
    listening = socket.socket(socket.AF_UNIX, KIND)
    try:
        _remove_socket(where)
        listening.bind(str(where))
        os.chmod(where, MODE)
        listening.listen(BACKLOG)
    except BaseException:
        listening.close()
        os.close(lock)
        raise

    return Listener(where, listening, lock)


def serve(name: str, output: str, program: str, command: Callable[[int], List[str]], subject: str,
          popen: Callable[..., Any] = subprocess.Popen) -> int:
    """The program a start runs on the output's listener: `command` gives its line for the listener's
    descriptor, and it runs with the listener and the holder's descriptor (`holder`). Its exit status, after
    the listener closed; 1, said under `subject`, where another start serves the output or the store refuses the
    output's lock, the lock's fact and its repair."""
    try:
        held = bind(name, output, program)
    except OSError as refused:
        print(f"{subject}: {refused}", file=sys.stderr)
        return 1
    except LockRefused as refused:
        print(f"{subject}: {refused.text}", file=sys.stderr)
        return 1
    try:
        return waited(popen(command(held.fileno()), pass_fds=(held.fileno(), *holder(os.environ))))
    finally:
        held.close()


def owned(port: str, link: str) -> bool:
    """Whether the current generation's root `port` holds the row that claims the link, `<port>-<link>`: a
    camera node's, whose start serves the link's socket, so no other consumer opens the link alone."""
    generation = generations.current()
    if generation is None or port not in generation.roots():
        return False

    return any(consumers.row_of(row).claim == consumers.link_claim(port, link)
               for row in generation.root(port).consumers)


def holder(environ: Mapping[str, str]) -> Tuple[int, ...]:
    """The holder's descriptor `CONSUMER_FD` names, which the program inherits to report its open and its frames
    on; none by hand, and none where the number names no open descriptor."""
    named = environ.get(CONSUMER_FD, "")
    if not named.isdigit():
        return ()
    try:
        os.fstat(int(named))
    except OSError:
        return ()

    return (int(named),)


def waited(child: Any) -> int:
    """The program's exit status. An interrupt or a SIGTERM of the start is handed on to the program, which ends
    on it and says its end line before the listener closes; the start's own SIGTERM handling is restored after."""
    previous = signal.signal(signal.SIGTERM, lambda number, _frame: child.send_signal(number))
    try:
        return child.wait()
    except KeyboardInterrupt:
        child.send_signal(signal.SIGINT)
        return child.wait()
    finally:
        signal.signal(signal.SIGTERM, previous)


def _remove_socket(where: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        if stat.S_ISSOCK(os.lstat(where).st_mode):
            os.unlink(where)


__all__ = ["CONSUMER_FD", "FRAMES_DIR", "FRAMES_FD", "Listener", "bind", "holder", "owned", "path", "serve",
           "waited"]
