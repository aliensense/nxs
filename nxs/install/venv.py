# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The tool's environment given back to its owner by `nxs install`, before the wheels. A path another user owns
there, as the caches a run of the tool's Python under sudo leaves, refuses the owner's pip and pipx when they
remove it. The install finds each such path, names its count and owners in one line, and gives them back in one
privileged act (`chown -R`) to the user and group that own the environment's directory. The tool run by an
interpreter of no environment gives nothing back."""

from __future__ import annotations

import os
import pwd
import sys
from typing import Callable, Dict, List, Optional

from nxs.install import privileged
from nxs.install.privileged import Act
from nxs.install.refusal import InstallError

#: The act's name, the word its no-terminal line starts with.
NAME = "venv"


def give_back(say: Callable[[str], None]) -> None:
    """Each path of the tool's environment that another user owns given back to the environment's owner in one
    privileged act, said in one line; nothing where the owner owns every path. InstallError with the act's one
    command where no terminal can ask for root."""
    prefix = environment()
    found = foreign(prefix) if prefix is not None else {}
    if not found:
        return
    info = os.lstat(prefix)
    topmost = sorted(path for path in found if os.path.dirname(path) not in found)
    act = Act(name=NAME, files={}, modes={},
              commands=(("chown", "-R", "-h", f"{info.st_uid}:{info.st_gid}", *topmost),))
    said: List[str] = []
    applied = privileged.apply(act, said.append)
    if not applied.done:
        raise InstallError(said[0], applied.command)
    owners = ", ".join(sorted({_user(uid) for uid in found.values()}))
    say(f"{prefix}: {len(found)} entries of {owners} given back to {_user(info.st_uid)}")


def environment() -> Optional[str]:
    """The directory of the tool's environment, None where its interpreter runs in none."""
    return sys.prefix if sys.prefix != sys.base_prefix else None


def foreign(prefix: str) -> Dict[str, int]:
    """Each path under `prefix` whose owner is not the owner of `prefix`, with that owner's id. A link is read as
    itself, never followed."""
    owner = _uid(prefix)
    found: Dict[str, int] = {}
    for directory, below, names in os.walk(prefix):
        for name in (*below, *names):
            path = os.path.join(directory, name)
            if (uid := _uid(path)) != owner:
                found[path] = uid
    return found


def _uid(path: str) -> int:
    """The id of the user who owns `path`, a link read as itself."""
    return os.lstat(path).st_uid


def _user(uid: int) -> str:
    """The name of the user `uid`, its number where the machine names none."""
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


__all__ = ["NAME", "environment", "foreign", "give_back"]
