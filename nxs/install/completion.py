# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The shell's tab completion that `nxs install` lays before nxsd's unit: argcomplete's registration of `nxs`
for bash, at the path bash's completion loader reads. zsh sources the same file after `compinit`. The
candidates come from the live parser on every keypress, so the file changes only with argcomplete itself."""

from __future__ import annotations

from typing import Optional

from nxs.install import privileged

#: Where bash's completion loader finds the tool's registration.
TARGET = "/etc/bash_completion.d/nxs"


def text() -> Optional[str]:
    """argcomplete's registration of `nxs` for bash; None where argcomplete is not installed."""
    try:
        from argcomplete.shell_integration import shellcode
    except ImportError:
        return None

    return shellcode(["nxs"], shell="bash")


def write() -> None:
    """The registration written through root where `TARGET` holds another text, with no line: the install's
    lines are the ones the manual prints. Nothing where it stands or where argcomplete is not installed.
    RootRefused where root cannot write it."""
    wanted = text()
    if wanted is None or privileged.read_text(TARGET) == wanted:
        return
    privileged.write_text(TARGET, wanted)


__all__ = ["TARGET", "text", "write"]
