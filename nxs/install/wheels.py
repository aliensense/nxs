# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The release's wheels installed into the tool's environment from the tarball alone, no index read: by the
environment's own pip, else by uv's pip aimed at the tool's interpreter (a uv tool venv carries no pip). The
installer puts a wheel's commands in the environment's scripts directory. Where `nxs` runs from another directory,
a link of pipx's or of the operator's, each command is linked beside `nxs` too, so the shell that finds `nxs`
finds them; a wheel's uninstall takes its links. A file that changes its wheel between two builds stays: the
installer's uninstall of an earlier build's distribution takes every file its record names, so each file the
install leaves missing that a distribution still records is laid again (`_relay`)."""

from __future__ import annotations

import csv
import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Collection, Dict, List, Optional, Sequence

from nxs.install.refusal import InstallError
from nxs.install.release import Node, Release

#: The tool's own command, beside which each installed wheel's commands are linked.
COMMAND = "nxs"


def install(found: Release, nodes: Sequence[Node], say, replacing: Collection[str] = ()) -> list[str]:
    """Install the wheels of `nodes` from the release `found` into the tool's environment, their count said as
    the installer starts and each said in one line once it ends, a node of `replacing` as one that replaced
    another build's package.
    The wheels install whatever version sits there and resolve no dependency, since the tarball carries the
    bytes the release was built with. A file the install leaves missing is laid again (`_relay`). Each wheel's
    commands are linked beside `nxs` (`_link`). The distributions installed, by name. InstallError carries the
    installer's last line where it refuses."""
    from nxs import packages

    names = [packages.PREFIX + node.slug for node in nodes]
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(found.path) as tar:
        paths = []
        for node in nodes:
            path = Path(tmp) / Path(node.member).name
            path.write_bytes(tar.extractfile(node.member).read())
            paths.append(str(path))
        shared = _shared(names)
        argv = [*_installer(), "--no-index", "--force-reinstall", *paths, "--no-deps"]
        say(f"installing {len(nodes)} {'wheel' if len(nodes) == 1 else 'wheels'}")
        done = _run(argv)
        if done.returncode == 0:
            _relay(shared, dict(zip(names, paths)))
    if done.returncode != 0:
        raise InstallError(f"pip refused: {_last_line(done)}", "nxs install --from <tarball> (an offline machine)")
    _link(_commands(names))
    for node in nodes:
        say(f"replaced {node.slug} {node.version} (another build was installed)" if node.slug in replacing
            else f"installed {node.slug} {node.version}")
    return names


def uninstall(names: Sequence[str]) -> None:
    """Uninstall the distributions `names` from the tool's environment, and the links of their commands beside
    `nxs`. InstallError carries the uninstaller's last line where it refuses."""
    commands = _commands(names)
    done = _run([*uninstaller(), *names])
    if done.returncode != 0:
        raise InstallError(f"pip refused the uninstall: {_last_line(done)}", " ".join([*uninstaller(), *names]))
    _unlink(commands)


def _last_line(done: subprocess.CompletedProcess) -> str:
    """The last line the installer run `done` said that is not blank, or its exit status where it said none."""
    said = [line.strip() for line in (done.stderr or done.stdout or "").splitlines() if line.strip()]

    return said[-1] if said else f"exit {done.returncode}"


def uninstaller() -> List[str]:
    """The uninstall command of the environment the tool runs in, which asks nothing."""
    return [*_installer("uninstall"), *(["-y"] if _has_pip() else [])]


def _installer(verb: str = "install") -> List[str]:
    """The `verb` command of the environment the tool runs in. InstallError where it has no pip and no uv is
    on the PATH."""
    if _has_pip():
        return [sys.executable, "-m", "pip", verb]
    uv = _uv()
    if uv is not None:
        return [uv, "pip", verb, "--python", sys.executable]
    from nxs.extras import reinstall_step

    raise InstallError(f"{sys.executable} carries no pip, and no uv is on the PATH",
                       reinstall_step("a venv with pip", pipx=True))


def _shared(names: Sequence[str]) -> Dict[Path, bytes]:
    """The bytes of each file that a distribution of `names` records and a distribution the install leaves in
    place records too, by its path: the tool's own wheel carries a file an earlier build's family wheel carried,
    and the family's uninstall takes it."""
    leaving: set = set()
    staying: set = set()
    for dist in importlib.metadata.distributions():
        name = str(dist.metadata["Name"] or "").lower().replace("_", "-")
        (leaving if name in names else staying).update(Path(dist.locate_file(f)) for f in dist.files or ())
    return {path: path.read_bytes() for path in sorted(leaving & staying) if path.is_file()}


def _relay(shared: Dict[Path, bytes], wheels: Dict[str, str]) -> None:
    """Each file the install left missing laid again: one `shared` kept from a distribution that stays, then one
    the record of an installed distribution names, from its wheel among `wheels` (by distribution name)."""
    for path, data in shared.items():
        _lay_missing(path, data)
    importlib.invalidate_caches()
    for name, wheel in wheels.items():
        try:
            dist = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue
        with zipfile.ZipFile(wheel) as archive:
            carried = set(archive.namelist())
            for name in _recorded(dist):
                if name in carried:
                    _lay_missing(Path(dist.locate_file(name)), archive.read(name))


def _recorded(dist: importlib.metadata.Distribution) -> List[str]:
    """Each path the record of `dist` names, a missing file's among them (`Distribution.files` passes over
    one)."""
    return [row[0] for row in csv.reader((dist.read_text("RECORD") or "").splitlines()) if row]


def _lay_missing(path: Path, data: bytes) -> None:
    """`data` written at `path` where no file stands there."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _commands(names: Sequence[str]) -> List[str]:
    """The commands the installed distributions `names` declare, by name; none for a name not installed."""
    importlib.invalidate_caches()
    found = []
    for name in names:
        try:
            dist = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue
        found += [entry.name for entry in dist.entry_points if entry.group == "console_scripts"]
    return sorted(found)


def _link(commands: Sequence[str]) -> None:
    """Each of `commands` linked beside `nxs` to the installer's copy, where `nxs` runs from another directory
    (`_beside`). A link there is replaced; a file that is no link is another program's and stays."""
    beside = _beside()
    if beside is None:
        return
    for command in commands:
        link = beside / command
        if _names(link, command) or (os.path.lexists(link) and not link.is_symlink()):
            continue
        if link.is_symlink():
            link.unlink()
        link.symlink_to(_scripts() / command)


def _unlink(commands: Sequence[str]) -> None:
    """The links beside `nxs` that name the installer's copy of one of `commands` removed."""
    beside = _beside()
    if beside is None:
        return
    for command in commands:
        if _names(beside / command, command):
            (beside / command).unlink()


def _names(link: Path, command: str) -> bool:
    """Whether `link` is a link that names the installer's copy of `command`, which may be gone."""
    return link.is_symlink() and os.path.realpath(link) == os.path.realpath(_scripts() / command)


def _beside() -> Optional[Path]:
    """The directory the `nxs` command runs from, where it is not the environment's scripts directory; None
    where the tool runs as no `nxs` command (`python -m`, a test) or from that directory."""
    invoked = Path(os.path.abspath(sys.argv[0])) if sys.argv and sys.argv[0] else None
    if invoked is None or invoked.name != COMMAND:
        return None
    return None if os.path.realpath(invoked.parent) == os.path.realpath(_scripts()) else invoked.parent


def _scripts() -> Path:
    """The environment's scripts directory, where its installer puts each wheel's commands."""
    return Path(sysconfig.get_path("scripts"))


def _has_pip() -> bool:
    return importlib.util.find_spec("pip") is not None


def _uv() -> Optional[str]:
    return shutil.which("uv")


def _run(argv: List[str]) -> subprocess.CompletedProcess:
    """Run the installer, its output kept."""
    return subprocess.run(argv, capture_output=True, text=True)


__all__ = ["install", "uninstall", "uninstaller"]
