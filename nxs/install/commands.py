# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The tool's commands beside the operator's `nxs`, linked first by every `nxs install` (`nxs.install.cli.command`),
whatever nodes it names: each console script of the tool's distribution, `nxsd` among them, in the directory where
a command is found by its name. A command already there says nothing, another file there stays and is named, and a
link that fails names the command's path to run. A family wheel's commands, `nxs-camera` among them, link as its
wheel installs (`nxs.install.wheels`)."""

from __future__ import annotations

import importlib.metadata
import os
import sys
from typing import Callable, List, Optional

#: The tool's own distribution, whose console scripts every install links beside the operator's `nxs`.
DISTRIBUTION = "aliensense-nxs"


def link_commands(log: Callable[[str], None]) -> None:
    """Each command of the tool's distribution (`_tool_programs`) linked where the operator's `nxs` is
    (`_beside_nxs`), one line per link made. That directory holds the tool's `nxs`, so the link it gains is the
    other command, `nxsd`. pipx links every command, and a venv's links are the operator's own,
    so a command they leave out lands here. With the directory pip wrote the commands in on PATH every command is
    found and nothing links. With neither an absolute PATH directory whose `nxs` is the tool's nor an `nxs` run by
    its path outside that directory, one line names it. An install that recorded no command links nothing."""
    programs = _tool_programs()
    if not programs:
        return
    scripts = os.path.dirname(programs[0])
    if _on_path(scripts):
        return
    directory = _beside_nxs(scripts)
    if directory is None:
        log(f"nxs: no nxs of this tool's is on PATH, so its commands are linked nowhere: run them from {scripts}")
        return
    for program in programs:
        _link_command(program, directory, log)


def program(name: str) -> Optional[str]:
    """The tool's command `name` where its install wrote it (`_tool_programs`), None where the install recorded
    none of that name, as in a source checkout."""
    return next((found for found in _tool_programs() if os.path.basename(found) == name), None)


def _link_command(program: str, directory: str, log: Callable[[str], None]) -> None:
    """`program` linked in `directory` under its own name, said in one line. The same file there says nothing;
    another file there, a link to elsewhere among them, stays and is named; a link that fails names `program`."""
    name = os.path.basename(program)
    target = os.path.join(directory, name)
    if os.path.lexists(target):
        if not (os.path.exists(target) and os.path.samefile(target, program)):
            log(f"{name}: {target} is another file and stays: run {program}")
        return
    try:
        os.symlink(program, target)
    except OSError as exc:
        log(f"{name}: not linked in {directory} ({exc.strerror}): run {program}")
        return
    log(f"linked {name} in {directory}")


def _beside_nxs(scripts: str) -> Optional[str]:
    """The first PATH directory whose `nxs` is the tool's, where a command is found by its name, else the
    directory of the `nxs` that runs, where a path names it outside `scripts`; None where neither is. `scripts`
    itself, the directory pip wrote the commands in, is no candidate: its commands are the programs the links
    name."""
    own = os.path.join(scripts, "nxs")
    if not os.path.isfile(own):
        return None
    invoked = os.path.dirname(os.path.abspath(sys.argv[0])) if os.sep in sys.argv[0] else ""
    candidates = [invoked] if invoked and not _same_directory(invoked, scripts) else []
    for directory in (*_path(), *candidates):
        nxs = os.path.join(directory, "nxs")
        if os.path.isfile(nxs) and os.path.samefile(nxs, own):
            return directory
    return None


def _on_path(directory: str) -> bool:
    """Whether a PATH directory is `directory`."""
    return any(_same_directory(entry, directory) for entry in _path())


def _path() -> List[str]:
    """The absolute directories PATH names, in its order. An empty or relative entry names another directory
    in each shell, so it is left out."""
    return [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(entry)]


def _same_directory(first: str, second: str) -> bool:
    """Whether `first` and `second` are one existing directory."""
    return os.path.isdir(first) and os.path.isdir(second) and os.path.samefile(first, second)


def _tool_distribution() -> importlib.metadata.Distribution:
    """The tool's installed distribution. PackageNotFoundError in a source checkout, which installs none."""
    return importlib.metadata.distribution(DISTRIBUTION)


def _tool_programs() -> List[str]:
    """The tool's command files where its install wrote them, by name: each file of the distribution's record
    named for one of its console scripts. The record places them whatever scheme pip used, a user install's
    scripts among them. None in a source checkout, and none where the install kept no record of its files."""
    try:
        found = _tool_distribution()
    except importlib.metadata.PackageNotFoundError:
        return []
    names = {ep.name for ep in found.entry_points if ep.group == "console_scripts"}
    recorded = [os.path.normpath(str(found.locate_file(path))) for path in found.files or () if path.name in names]
    return sorted(program for program in set(recorded) if os.path.isfile(program))
