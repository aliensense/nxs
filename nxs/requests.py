# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The socket between the tool and nxsd. It is the operator's, under the
store's run directory, and carries one request per connection as a stream
of frames: a 4-byte little-endian length, then a UTF-8 JSON object, whose
keys a reader ignores where it does not know them. The tool's first frame
names the protocol, its build, the action, its arguments, whether it has a
terminal and the files whose descriptors ride that frame (`SCM_RIGHTS`).
The resident answers with lines, questions, root steps and, last, the
action's status. A request names no path the resident opens."""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import itertools
import json
import os
import socket
import stat
import struct
import sys
from pathlib import Path
from typing import IO, Any, Callable, Dict, List, Mapping, Optional, Tuple

from nxs import store, term
from nxs._generated_constants import NxsDriverImage
from nxs.actions.session import Session
from nxs.finding import REFUSAL_STATUS, Finding, refusal_of
from nxs.holder import Holder
from nxs.install.privileged import operator
from nxs.owner import RootStep
from nxs.version import git_version

#: The environment name of a socket other than the run directory's.
NXS_SOCKET = "NXS_SOCKET"
#: The socket's name under the run directory.
SOCKET = "nxsd.sock"
#: The protocol a request speaks: this release's MAJOR.MINOR.
PROTOCOL = f"{NxsDriverImage.NXS_MAJOR}.{NxsDriverImage.NXS_MINOR}"
#: The bytes of one frame's object at most, and the descriptors a first frame carries at most.
FRAME_MAX = 1 << 20
FILES_MAX = 16
#: The status of a request the resident refuses before its action runs.
REFUSED = 2
#: The status of a request whose connection ended before the resident's status came.
LOST = 1
#: A frame's length, little-endian.
_LENGTH = struct.Struct("<I")

#: An action as the resident runs it: its session and its arguments, to its exit status.
Action = Callable[[Session, argparse.Namespace], int]


class NoResident(Exception):
    """No nxsd answers on the socket."""


def socket_path() -> Path:
    """The socket: `<run>/nxsd.sock`, or the path `NXS_SOCKET` names."""
    named = os.environ.get(NXS_SOCKET)

    return Path(named) if named else store.run_dir() / SOCKET


def peer_uid(connection: socket.socket) -> int:
    """The uid of the process at the far end of `connection`: `SO_PEERCRED`
    on Linux, `getpeereid` on Darwin."""
    if hasattr(socket, "SO_PEERCRED"):
        creds = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", creds)[1]
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    uid, gid = ctypes.c_uint32(), ctypes.c_uint32()
    if libc.getpeereid(connection.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()), "getpeereid")

    return uid.value


def send(action: str, args: Mapping[str, Any], files: Mapping[str, int], say: Callable[[str, str], None],
         ask: Callable[[str], bool], root: Callable[[RootStep], str]) -> int:
    """Run `action` with `args` at the resident, `files` riding the request
    as descriptors by name: its status. `say` takes each line and its stream
    (`out` or `err`), `ask` answers a question, `root` takes a root step and
    answers `done`, `printed` or `failed`. NoResident where no nxsd answers,
    said in one line where the socket's path is longer than an address holds.
    A store this user may not write is refused with status 2, naming the way
    into its group (`_outside`), and a socket this user may not reach naming
    its user (`_denied`). A connection that
    ends before the resident's status, as when nxsd stops inside the request,
    ends in one line to `err` that names nxsd, with status 1."""
    try:
        path = socket_path()
    except PermissionError as denied:
        return _outside(denied.filename, say)
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    with connection:
        try:
            _connect(connection, path, say)
        except PermissionError:
            return _denied(path.parent, say)

        return _converse(connection, action, args, files, say, ask, root)


def _connect(connection: socket.socket, path: Path, say: Callable[[str, str], None]) -> None:
    """`connection` connected to the resident's socket at `path`. NoResident where no nxsd answers there, said
    in one line where the path is longer than an address holds. A PermissionError is the caller's to refuse."""
    try:
        connection.connect(os.fspath(path))
    except (FileNotFoundError, ConnectionRefusedError) as exc:
        raise NoResident(f"{path}: {exc.strerror}") from None
    except OSError as exc:
        # Python refuses a path past the address's length before the call, with no errno; nxsd
        # cannot bind there either.
        if exc.errno is not None:
            raise
        say(f"{path}: the path is longer than a socket address holds, so nxs runs without nxsd", "err")
        raise NoResident(f"{path}: {exc}") from None


def _converse(connection: socket.socket, action: str, args: Mapping[str, Any], files: Mapping[str, int],
              say: Callable[[str, str], None], ask: Callable[[str], bool], root: Callable[[RootStep], str]) -> int:
    """The request for `action` sent on `connection` and each frame of the resident answered, until its
    status. A connection that ends before the status ends in one line to `err` that names nxsd, with LOST."""
    reply: Optional[Mapping[str, Any]] = {
        "nxs": PROTOCOL, "build": git_version(), "action": action, "args": dict(args),
        "tty": bool(sys.stdin is not None and sys.stdin.isatty()), "files": list(files)}
    fds = list(files.values())
    while True:
        # Only the socket's own reads and writes are nxsd's: a broken pipe of `say` is the tool's output.
        try:
            if reply is not None:
                _put(connection, reply, fds)
            frame, _fds = _get(connection)
        except ConnectionError as lost:
            say(f"nxsd: the connection ended before nxs {action} did ({lost.strerror or lost}): "
                "journalctl -u nxsd", "err")
            return LOST
        if "end" in frame:
            return int(frame["end"])
        reply, fds = _answer(frame, say, ask, root), []


def _outside(kept: Any, say: Callable[[str, str], None]) -> int:
    """The refusal of a tool that may not write the store `kept`. The user who keeps the run directory in it, where
    that is another one, since the directory is its maker's alone and the store's group lets nobody in. Else the
    store's group and a new login where the group writes it (`store.group_step`), since root owns a shared store
    and nobody runs nxs as root. Else the store's user (`_denied`). Status 2."""
    run = os.path.join(os.fspath(kept), store.RUN_DIR)
    if _another_persons(run):
        return _denied(run, say)
    step = store.group_step(kept, stat.S_IWGRP)
    if step is None:
        return _denied(kept, say)
    say(Finding("", f"{kept} refuses this user", [step]), "err")

    return REFUSED


def _another_persons(path: str) -> bool:
    """Whether a user other than this one and root owns `path`. False where it does not read."""
    try:
        return os.stat(path).st_uid not in (0, os.geteuid())
    except OSError:
        return False


def _denied(where: Any, say: Callable[[str, str], None]) -> int:
    """The refusal of a tool of another user than nxsd's, which may not reach `where`, the store or the socket's
    run directory: the line that names the user who owns it, as nxsd's own refusal of another uid names its
    operator, and status 2."""
    import pwd

    try:
        user = pwd.getpwuid(os.stat(where).st_uid).pw_name
    except (OSError, TypeError, KeyError):
        user = "the operator"
    say(f"nxsd serves {user} alone: run nxs as {user}", "err")

    return REFUSED


def serve(connection: socket.socket, holder: Optional[Holder], actions: Mapping[str, Action]) -> None:
    """Serve the one request on `connection`: refuse another uid, another
    MAJOR, another build and an action `actions` does not name, each with
    its lines and status 2, else run the action in a session over
    `holder` whose lines, questions and root steps are frames, and end
    with its status. An action that raises a refusal ends as the tool's own
    command ends, and one that raises any other exception ends as a refused
    request: its line to `err`, then status 2 (`_acted`). OSError where the
    connection breaks, the tool gone before the request's end."""
    first, fds = _get(connection, FILES_MAX)
    files = {name: os.fdopen(fd, "rb") for name, fd in zip(first.get("files") or (), fds)}
    for extra in fds[len(files):]:
        os.close(extra)
    try:
        refused = _refusal(connection, first, actions)
        if refused is not None:
            for line in refused.splitlines():
                _put(connection, {"line": line, "to": "err"})
            status = REFUSED
        else:
            status = _acted(connection, first, holder, actions, files)
        _put(connection, {"end": status})
    finally:
        for opened in files.values():
            opened.close()


def _acted(connection: socket.socket, first: Mapping[str, Any], holder: Optional[Holder],
           actions: Mapping[str, Action], files: Mapping[str, IO[bytes]]) -> int:
    """The status of the action `first` names, run in a session whose lines, questions and root steps are
    frames on `connection`. An exception that is a refusal (`refusal_of`) ends the request as it ends the
    tool's own command: its text to `out`, or under `--json` the `refusal` surface, with its status. Any other
    exception of the action is said in one line to `err`, naming its type, and the request ends refused: a
    client sees the line and the status, never the end of the stream. A broken connection leaves as the
    OSError it is."""
    tool = _Tool(connection, bool(first.get("tty")))
    args = dict(first.get("args") or {})
    session = Session(holder, tool.say, tool.ask, tool.root, files, bool(args.get("json")), True)
    try:
        return int(actions[first["action"]](session, argparse.Namespace(**args)))
    except _Gone:
        raise
    except Exception as raised:  # noqa: BLE001 (an action's every exception ends its request in one line)
        if (refused := refusal_of(raised)) is not None:
            tool.say(term.refusal_text_of(refused.fact, refused.alternatives, session.json))
            return REFUSAL_STATUS
        _put(connection, {"line": f"nxsd: nxs {first['action']} stopped on {type(raised).__name__}: {raised}",
                          "to": "err"})
        return REFUSED


class _Gone(ConnectionError):
    """The tool's end of a request broke while its action ran."""


class _Tool:
    """The tool at the far end of one request: a line is a frame to `out`,
    and a question or a root step is a frame it answers, each by an id of
    the request's own. A tool with no terminal is asked nothing: a question
    takes the answer the action names."""

    def __init__(self, connection: socket.socket, tty: bool) -> None:
        self._connection = connection
        self._tty = tty
        self._ids = itertools.count(1)

    def say(self, text: str) -> None:
        for line in str(text).splitlines() or [""]:
            self._put({"line": line, "to": "out"})

    def ask(self, text: str, default: str) -> bool:
        if not self._tty:
            return default == "yes"
        return self._asked({"text": text}, "ask") == "yes"

    def root(self, step: RootStep) -> str:
        return self._asked({"line": step.line, "argv": list(step.argv), "staged": step.staged}, "root")

    def _asked(self, frame: Dict[str, Any], kind: str) -> str:
        """Send `frame` as a `kind` frame of the next id and read its answer. `_Gone` for another id."""
        ident = str(next(self._ids))
        self._put({kind: ident, **frame})
        try:
            answer, _fds = _get(self._connection)
        except OSError as gone:
            raise _Gone(str(gone)) from gone
        if answer.get("answer") != ident:
            raise _Gone(f"the tool answered {answer.get('answer')!r} to the {kind} {ident}")

        return str(answer.get("value"))

    def _put(self, frame: Mapping[str, Any]) -> None:
        """Send `frame`. `_Gone` where the connection broke."""
        try:
            _put(self._connection, frame)
        except OSError as gone:
            raise _Gone(str(gone)) from gone


def _refusal(connection: socket.socket, first: Mapping[str, Any], actions: Mapping[str, Action]) -> Optional[str]:
    """Why the resident serves the request `first` not, its next step indented, None where it serves it."""
    if peer_uid(connection) != os.getuid():
        return f"nxsd serves {operator()} alone: run nxs as {operator()}"
    theirs = str(first.get("nxs"))
    if theirs.split(".")[0] != PROTOCOL.split(".")[0]:
        return Finding("", f"nxsd speaks the request protocol {PROTOCOL} and this tool {theirs}", ["nxs install"])
    if first.get("build") != git_version():
        return Finding("", f"nxsd runs build {git_version()} and this tool build {first.get('build')}",
                       ["nxs install"])
    if first.get("action") not in actions:
        return Finding("", f"nxsd serves no action {first.get('action')}", list(actions))

    return None


def _answer(frame: Mapping[str, Any], say: Callable[[str, str], None], ask: Callable[[str], bool],
            root: Callable[[RootStep], str]) -> Optional[Dict[str, Any]]:
    """The tool's part of one resident frame: a line said, or the answer frame to a question or a root step.
    None for a line, and for a frame of a later MINOR that names none of these, which is ignored."""
    # A root step carries its own `line`, so it is told from a line by its `root` first.
    if "root" in frame:
        step = RootStep(str(frame.get("line") or ""), tuple(str(a) for a in frame.get("argv") or ()),
                        frame.get("staged"))
        return {"answer": frame["root"], "value": root(step)}
    if "ask" in frame:
        return {"answer": frame["ask"], "value": "yes" if ask(str(frame.get("text") or "")) else "no"}
    if "line" in frame:
        say(str(frame["line"]), str(frame.get("to") or "out"))

    return None


def _put(connection: socket.socket, frame: Mapping[str, Any], fds: Optional[List[int]] = None) -> None:
    """Send `frame`, the descriptors `fds` riding its length."""
    data = json.dumps(frame).encode()
    if len(data) > FRAME_MAX:
        raise ValueError(f"a frame of {len(data)} bytes is past the {FRAME_MAX} a reader reads")
    if fds:
        socket.send_fds(connection, [_LENGTH.pack(len(data))], fds)
        connection.sendall(data)
        return
    connection.sendall(_LENGTH.pack(len(data)) + data)


def _get(connection: socket.socket, fds: int = 0) -> Tuple[Dict[str, Any], List[int]]:
    """The next frame and the descriptors that rode it, `fds` at most. ConnectionError at the stream's end,
    for a frame past `FRAME_MAX` and for one that holds no JSON object."""
    head, got = (socket.recv_fds(connection, _LENGTH.size, fds)[:2] if fds else (b"", []))
    head += _exactly(connection, _LENGTH.size - len(head))
    (size,) = _LENGTH.unpack(head)
    if size > FRAME_MAX:
        raise ConnectionError(f"a frame of {size} bytes is past the {FRAME_MAX} a reader reads")
    try:
        frame = json.loads(_exactly(connection, size))
    except ValueError:
        frame = None
    if not isinstance(frame, dict):
        raise ConnectionError("a frame holds no JSON object")

    return frame, list(got)


def _exactly(connection: socket.socket, size: int) -> bytes:
    """`size` bytes of the stream. ConnectionError where it ends before them."""
    data = b""
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ConnectionError("the stream ended inside a frame")
        data += chunk

    return data


__all__ = ["Action", "FILES_MAX", "FRAME_MAX", "NXS_SOCKET", "NoResident", "PROTOCOL", "REFUSED", "SOCKET",
           "peer_uid", "send", "serve", "socket_path"]
