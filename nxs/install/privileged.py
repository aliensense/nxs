# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""One privileged act: its files and commands staged under the state directory, then applied through sudo at a
terminal, or through `sudo -n` with no terminal where sudo asks no password, or printed as the one command that
applies it.

The stage is `<state>/acts/<name>/`: `files/` holds each file at its target's path, `apply.sh` installs them
with their modes and runs the commands in order, and `manifest.json` records what the act writes. `apply`
always stages first, so the command it prints is the act whole and sudo asks once for it.

The single steps under root the tool takes go through `run` and `write_text`: through sudo when the tool
runs as a person (a terminal is asked for the password once), and directly when it already runs as root. A
command of the tool's own Python, through sudo or in an act, runs with no bytecode written (`without_bytecode`)."""

from __future__ import annotations

import dataclasses
import getpass
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Mapping, Optional, Sequence

from nxs import store

#: The state directory's folder of staged acts, one directory per act's name.
SUBDIR = "acts"
#: The script that applies a staged act, and the record of the files it writes.
SCRIPT = "apply.sh"
MANIFEST = "manifest.json"
#: The mode of a file the act names no mode for.
FILE_MODE = 0o644
#: The command that answers 0 where sudo runs with no password to ask.
SUDO_PROBE = ("sudo", "-n", "true")
#: What a command of the tool's Python runs under as root: Python writes no bytecode, so root leaves no cache
#: in the operator's environment that the operator's pip cannot remove.
NO_BYTECODE = ("env", "PYTHONDONTWRITEBYTECODE=1")
#: The bytes of a script's head read for the interpreter it names.
SCRIPT_HEAD = 512


@dataclasses.dataclass(frozen=True)
class Act:
    """A privileged act: its name, the files it writes by path, their modes by path, and the commands it runs
    after them."""

    name: str
    files: Mapping[str, bytes]
    modes: Mapping[str, int]
    commands: tuple[tuple[str, ...], ...]


@dataclasses.dataclass(frozen=True)
class Applied:
    """What `apply` did: whether the act ran, and the one command that runs it."""

    done: bool
    command: str


class Refused(Exception):
    """A privileged act that does not apply."""


class Lacking(Refused):
    """A privileged act that does not apply, since this machine has no program a command of it runs."""

    def __init__(self, act: str, program: str):
        super().__init__(f"{act}: this machine has no {program}, which the act runs")
        self._program = program

    @property
    def program(self) -> str:
        """The program the machine lacks, as the act's command names it."""
        return self._program


class RootRefused(RuntimeError):
    """A root step failed: the reason names the target."""


def merge(*acts: Act) -> Act:
    """One act holding the files and the commands of `acts`, in order. Refused where two acts write one path
    with other bytes or another mode."""
    files: dict[str, bytes] = {}
    modes: dict[str, int] = {}
    writers: dict[str, str] = {}
    for act in acts:
        for path, data in act.files.items():
            mode = act.modes.get(path, FILE_MODE)
            if path in writers and (files[path], modes.get(path, FILE_MODE)) != (data, mode):
                raise Refused(f"{path}: {writers[path]} and {act.name} write it differently")
            writers.setdefault(path, act.name)
            files[path] = data
            if path in act.modes:
                modes[path] = mode
    return Act(name="+".join(act.name for act in acts), files=files, modes=modes,
               commands=tuple(command for act in acts for command in act.commands))


def stage(act: Act) -> Path:
    """The directory `act` is staged in, with its files and the script that applies them. A stage of the same
    name before it is replaced whole. Refused for a name that is no single directory name, a file path that is
    not absolute and plain, or a mode for a path the act writes no file to."""
    _check(act)
    directory = _own(store.state_dir() / SUBDIR) / act.name
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir()
    for path, data in act.files.items():
        staged = directory / "files" / path.lstrip("/")
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_bytes(data)
    (directory / SCRIPT).write_text(_script(act, directory))
    (directory / MANIFEST).write_text(json.dumps(_record(act), indent=2) + "\n")
    return directory


def apply(act: Act, say) -> Applied:
    """Stage `act`, then run it as is where this process runs as root, through sudo at a terminal, and through
    `sudo -n` with no terminal where sudo asks no password. Where sudo would ask and no terminal can, say the
    fact and the one command that runs it, and answer it not done. An act with no file and no command stages
    nothing. Refused where the script answers other than 0 (`_refused`)."""
    if not act.files and not act.commands:
        return Applied(done=True, command="")
    script = str(stage(act) / SCRIPT)
    command = shlex.join(typed(["sh", script]))
    if not reachable():
        say(unreachable(act.name))
        say(f"  - {command}")
        return Applied(done=False, command=command)
    argv = as_root(["sh", script])
    done = subprocess.run(argv)
    if done.returncode != 0:
        raise _refused(act, argv, done.returncode)
    return Applied(done=True, command=command)


def _refused(act: Act, argv: Sequence[str], code: int) -> Refused:
    """The refusal of `act`, whose script run as `argv` answered `code`: the first program its commands name
    that this machine lacks (`Lacking`), else the script's answer."""
    lacking = next((command[0] for command in act.commands if shutil.which(command[0]) is None), None)
    if lacking is not None:
        return Lacking(act.name, lacking)

    return Refused(f"{act.name}: {shlex.join(argv)} answered {code}")


def staged_command(act: Act) -> Optional[str]:
    """The one command that applies `act` from its stage, as `apply` names it, where the stage holds `act`
    (its manifest records the same files and commands); None where it holds another act or none."""
    directory = store.state_dir() / SUBDIR / act.name
    try:
        held = json.loads((directory / MANIFEST).read_text())
    except (OSError, ValueError):
        return None

    return shlex.join(typed(["sh", str(directory / SCRIPT)])) if held == _record(act) else None


def reachable() -> bool:
    """Whether root is reachable from this process with no question left unasked: it runs as root, a terminal
    answers sudo's password question, or sudo asks none (`SUDO_PROBE`)."""
    return is_root() or (sys.stdin is not None and sys.stdin.isatty()) or _sudo_asks_nothing()


def unreachable(name: str) -> str:
    """The line of the act `name` that root is not reachable for (`reachable`)."""
    return f"{name} needs root, and no terminal can ask"


def _sudo_asks_nothing() -> bool:
    """Whether sudo runs here with no password to ask (SUDO_PROBE); false where the machine has no sudo."""
    try:
        return subprocess.run(list(SUDO_PROBE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              check=False).returncode == 0
    except OSError:
        return False


def operator() -> str:
    """The user every program of a host runs as: the one who runs `nxs`, which refuses a run under sudo."""
    return getpass.getuser()


def is_root() -> bool:
    """Whether this process runs as root."""
    return os.geteuid() == 0


def typed(argv: Sequence[str]) -> List[str]:
    """`argv` under root as a person types it at a terminal: itself when running as root, else through sudo,
    which asks the terminal for the password."""
    return list(argv) if is_root() else ["sudo", *argv]


def as_root(argv: List[str]) -> List[str]:
    """`argv` under root: itself when running as root, else through sudo,
    non-interactive when no terminal can be asked."""
    if is_root():
        return list(argv)
    return ["sudo"] + ([] if sys.stdin is not None and sys.stdin.isatty() else ["-n"]) + without_bytecode(argv)


def without_bytecode(argv: Sequence[str]) -> List[str]:
    """`argv` as root runs it: under `NO_BYTECODE` where its command starts the tool's own Python, else as is."""
    return [*NO_BYTECODE, *argv] if argv and _tool_python(argv[0]) else list(argv)


def _tool_python(command: str) -> bool:
    """Whether `command`, by its path or on PATH, starts the tool's interpreter: that file itself, or a script
    whose head names it, as pip writes a console script."""
    found = shutil.which(command)
    if found is None:
        return False
    if os.path.realpath(found) == os.path.realpath(sys.executable):
        return True
    try:
        with open(found, "rb") as fh:
            head = fh.read(SCRIPT_HEAD)
    except OSError:
        return False
    return head.startswith(b"#!") and os.fsencode(sys.executable) in head


def read_text(target: str) -> Optional[str]:
    """The file's text, or None when it does not exist or cannot be read."""
    try:
        with open(target, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def write_text(target: str, text: str) -> None:
    """Write `text` to a path root owns, creating its directory when the
    machine lacks it; RootRefused when it cannot be written. Unchanged content
    is not rewritten."""
    if read_text(target) == text:
        return
    if is_root():
        _write_itself(target, text)
    else:
        _write_through_sudo(target, text)


def run(argv: List[str], check: bool = True) -> subprocess.CompletedProcess:
    """Run `argv` under root; RootRefused on a failure when checked."""
    cmd = as_root(argv)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as exc:
        raise RootRefused(f"{' '.join(argv[:2])}: {exc}") from exc
    if check and proc.returncode != 0:
        why = (proc.stderr or "").strip() or f"exit {proc.returncode}"
        raise RootRefused(f"{' '.join(argv[:2])}: {why}")
    return proc


def _write_itself(target: str, text: str) -> None:
    """`write_text` as root: the directory made, the file written."""
    try:
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)
    except OSError as exc:
        raise RootRefused(f"cannot write {target}: {exc}") from exc


def _write_through_sudo(target: str, text: str) -> None:
    """`write_text` as a person: the missing directory made under root, then the file through `sudo tee`."""
    parent = os.path.dirname(target) or "."
    if not os.path.isdir(parent):
        run(["install", "-d", "-m", "755", parent])
    try:
        proc = subprocess.run(as_root(["tee", target]), input=text, text=True,
                              capture_output=True)
    except OSError as exc:
        raise RootRefused(f"cannot write {target}: {exc}") from exc
    if proc.returncode != 0:
        why = (proc.stderr or "").strip() or "sudo refused"
        raise RootRefused(f"cannot write {target}: {why}")


def _check(act: Act) -> None:
    """Refused where `act` cannot stage: its name, a file's path, a mode without its file."""
    if act.name in ("", ".", "..") or "/" in act.name:
        raise Refused(f"{act.name!r} is no name for an act")
    for path in act.files:
        if not path.startswith("/") or os.path.normpath(path) != path:
            raise Refused(f"{act.name}: {path} is no absolute path")
    for path in act.modes:
        if path not in act.files:
            raise Refused(f"{act.name}: a mode for {path}, which the act writes no file to")


def _own(directory: Path) -> Path:
    """`directory`, made where it is missing, owner-only: root runs what it holds, so no other user may
    change a staged act. Refused where another user owns it or it is a symlink."""
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not directory.is_dir() or directory.is_symlink() or info.st_uid != os.geteuid():
        raise Refused(f"{directory} is not this user's own directory, and root would run what it holds")
    os.chmod(directory, 0o700)
    return directory


def _script(act: Act, directory: Path) -> str:
    """The shell script that installs each file of `act` from `directory` with its mode, then runs the
    commands in order, stopping at the first that fails."""
    lines = ["#!/bin/sh", f"# {act.name}: staged by nxs; sh this file as root to apply it", "set -e"]
    for path in act.files:
        staged = directory / "files" / path.lstrip("/")
        mode = f"{act.modes.get(path, FILE_MODE):04o}"
        lines.append(shlex.join(["mkdir", "-p", os.path.dirname(path)]))
        lines.append(shlex.join(["install", "-m", mode, str(staged), path]))
    lines += [shlex.join(without_bytecode(command)) for command in act.commands]
    return "\n".join(lines) + "\n"


def _record(act: Act) -> dict:
    """The record of what `act` writes: each file's digest and mode, and the commands."""
    files = {path: {"mode": f"{act.modes.get(path, FILE_MODE):04o}", "sha256": hashlib.sha256(data).hexdigest()}
             for path, data in act.files.items()}
    return {"name": act.name, "files": files, "commands": [list(command) for command in act.commands]}
