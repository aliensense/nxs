# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The unit `nxs install` writes and enables as its last step (`write`): nxsd runs as the operator, started
from the tool's own environment, with the state store the installing shell reads. An owner block adds its own
drop-in beside it among its system files. An install that replaces a package of another build stops nxsd of
the earlier unit first (`stop`)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, List, Optional

from nxs.install import commands, privileged
from nxs.install.privileged import Act
from nxs.install.refusal import InstallError

#: The unit's file name.
NAME = "nxsd.service"
#: The directory systemd reads an administrator's units from.
DIRECTORY = "/etc/systemd/system"
#: More starts than the burst within the interval leave the unit failed, which ends a crash loop.
START_LIMIT_INTERVAL_S = 600
START_LIMIT_BURST = 10
#: How long systemd waits for a stopping nxsd before it kills what is left: a flash or a model push is one
#: step of tens of seconds, and a kill under it leaves the block it writes half written.
STOP_TIMEOUT_S = 180


def text(executable: Path, operator: str) -> str:
    """The unit's text: `executable` started as `operator`, with no flag and no environment of its own.

    Raises:
        ValueError: An executable that is no absolute path (systemd's PATH lacks the tool's environment), or
            an operator that is root or no one word.
    """
    return _text(executable, operator, None)


def act(executable: Path, operator: str) -> Act:
    """The act that writes the unit for `operator`, enables it and starts nxsd on it."""
    return _act(executable, operator, None)


def _text(executable: Path, operator: str, state_home: Optional[str]) -> str:
    """The unit's text (`text`) with `state_home`, the installing shell's `XDG_STATE_HOME`, as its one
    `Environment=` line, so nxsd reads the store that shell reads where no provisioned store stands
    (`nxs.store.state_dir`); no line for none.

    Raises:
        ValueError: An executable that is no absolute path (systemd's PATH lacks the tool's environment), an
            operator that is root or no one word, or a state home of more than one line.
    """
    if not executable.is_absolute():
        raise ValueError(f"{executable}: the unit starts nxsd by an absolute path")
    if operator in ("", "root") or operator.split() != [operator]:
        raise ValueError(f"{operator!r}: no operator the unit can run as")

    return ("[Unit]\n"
            "Description=Aliensense NXS daemon\n"
            "After=network.target\n"
            f"StartLimitIntervalSec={START_LIMIT_INTERVAL_S}\n"
            f"StartLimitBurst={START_LIMIT_BURST}\n"
            "\n"
            "[Service]\n"
            f"User={operator}\n"
            f"{_environment(state_home)}"
            f"ExecStart={executable}\n"
            "Restart=on-failure\n"
            "RestartSec=5\n"
            f"TimeoutStopSec={STOP_TIMEOUT_S}\n"
            "\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n")


def _act(executable: Path, operator: str, state_home: Optional[str]) -> Act:
    """The act that writes the unit for `operator` and `state_home` (`_text`), enables it and starts nxsd on it."""
    return Act(name="nxsd-unit", files={f"{DIRECTORY}/{NAME}": _text(executable, operator, state_home).encode()},
               modes={},
               commands=(("systemctl", "daemon-reload"), ("systemctl", "enable", NAME),
                         ("systemctl", "restart", NAME)))


def write(say: Callable[[str], None]) -> None:
    """The unit of the tool's own `nxsd` (`commands.program`) for the operator and the shell's
    `XDG_STATE_HOME` where it is set and not empty, as the store reads it (`_text`), written and enabled in one
    privileged act, then nxsd restarted on it, said in one line. An install that holds no `nxsd`, as a source checkout, writes
    none and says so. InstallError with the act's one command where no terminal can ask for root, and with the
    fact where the operator is root."""
    nxsd = commands.program("nxsd")
    if nxsd is None:
        say(f"{NAME}: this tool's install holds no nxsd command, so no unit is written")
        return
    try:
        laid = _act(Path(nxsd), privileged.operator(), os.environ.get("XDG_STATE_HOME") or None)
    except ValueError as exc:
        raise InstallError(str(exc), "nxs install") from exc
    said: List[str] = []
    applied = privileged.apply(laid, said.append)
    if not applied.done:
        raise InstallError(said[0], applied.command)
    say(f"{NAME}: written and enabled, and nxsd restarted on this install")


def stop(say: Callable[[str], None]) -> None:
    """nxsd of an earlier install's unit stopped in one privileged act, said in no line, so no row it starts
    reads a package the install replaces; `write`'s restart starts it again. Nothing where no unit is written.
    InstallError with the act's one command where no terminal can ask for root."""
    if not (Path(DIRECTORY) / NAME).exists():
        return
    said: List[str] = []
    applied = privileged.apply(Act(name="nxsd-stop", files={}, modes={}, commands=(("systemctl", "stop", NAME),)),
                               said.append)
    if not applied.done:
        raise InstallError(said[0], applied.command)


def _environment(state_home: Optional[str]) -> str:
    """The unit's `Environment=` line of `state_home`, quoted so systemd reads its bytes as they are; nothing
    for none.

    Raises:
        ValueError: A state home of more than one line, which no line of the unit can hold.
    """
    if state_home is None:
        return ""
    if "\n" in state_home or "\r" in state_home:
        raise ValueError(f"{state_home!r}: no state home the unit's one line can hold")
    quoted = state_home.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'Environment="XDG_STATE_HOME={quoted}"\n'
