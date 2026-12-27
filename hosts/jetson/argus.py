# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's capture service, nvargus-daemon: its unit's state, the run that serves, one reading of that
run (`Reading`: its count of its cameras and the configuration files it refused), and its reset through the
operator's rule (`system/capture.sudoers`), which lets the operator restart the unit with no password."""

from __future__ import annotations

import errno
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

#: The Argus daemon every capture session goes through.
CAPTURE_DAEMON_UNIT = "nvargus-daemon.service"
#: Where systemd keeps the unit's InvocationID for the journal: a link whose target is the id,
#: replaced as each run of the unit starts.
INVOCATION_LINK = Path("/run/systemd/units") / f"invocation:{CAPTURE_DAEMON_UNIT}"
#: After a restart the daemon is polled for `active` this long, in these
#: steps, then settles this long before a session opens.
DAEMON_READY_S = 15.0
DAEMON_POLL_S = 0.5
DAEMON_SETTLE_S = 3.0
#: The reset the operator's rule allows: sudo asks no password and prompts for none.
RESET = ("sudo", "-n", "systemctl", "restart", CAPTURE_DAEMON_UNIT)
#: The command that lays the operator's rule.
REPAIR = "nxs install"
#: The count: the Argus source asked for a device past the daemon's last refuses naming the last index
#: (`… 255 specified, 1 max index` is two cameras), and waits this long for the refusal.
COUNT = ("gst-launch-1.0", "nvarguscamerasrc", "sensor-id=255", "num-buffers=1", "!", "fakesink")
COUNT_S = 20.0
MAX_INDEX = re.compile(rb"Invalid camera device specified \d+ specified, (-?\d+) max index")
#: What the daemon prints when a module's configuration file holds no parameter set for one of the
#: module's booted modes: it adds no source for the module, so it serves none of its cameras and numbers
#: the others without them. The block names the file and the first mode it missed.
REFUSED_CONFIGURATION = re.compile(r"match this camera module's sensor modes.*?"
                                   r"NITO file:\s*(\S+).*?Sensor mode:\s*(\d+)", re.S)
#: What journalctl says on stderr where its user reads no system unit's lines: it exits 0 on that user's
#: own journal, or names the permissions where no journal file opened.
JOURNAL_UNREAD = ("not seeing messages from other users and the system", "insufficient permissions")


class Reading:
    """One reading of the service's run `invocation`: its count of its cameras and the configuration files
    it refused, each taken where first asked and once. The count comes first where both are asked: a count
    the daemon answered made it read its modules' files, so its refusals are in its journal."""

    def __init__(self, invocation: str, run=subprocess) -> None:
        self._invocation = invocation
        self._run = run
        self._taken: Dict[str, Any] = {}

    @property
    def invocation(self) -> str:
        return self._invocation

    def cameras(self) -> Optional[int]:
        """The daemon's count of its cameras (`cameras`), None where it names none."""
        if "cameras" not in self._taken:
            self._taken["cameras"] = cameras(self._run)

        return self._taken["cameras"]

    def refused(self) -> Optional[Dict[str, int]]:
        """The configuration files the run refused (`refused`), None where its journal did not read."""
        if "refused" not in self._taken:
            self._taken["refused"] = refused(self._invocation, self._run)

        return self._taken["refused"]


def unit_state(run=subprocess) -> Tuple[str, str]:
    """nvargus-daemon's unit as systemd reads it: its `ActiveState` and the
    `Result` of its last run. A unit that waits for systemd's own restart
    after a failed run (`activating` in `SubState` `auto-restart`) reads
    `failed`: it is down between its runs, and its `Result` names the
    failed one. A masked unit (`LoadState` `masked`, which systemd reads
    inactive) reads `masked`: no start runs it. ("", "") where systemd
    answers neither, a host whose unit it does not read, and where systemd
    knows no such unit (`LoadState` `not-found`, which it reads inactive):
    nothing says the daemon is down."""
    try:
        shown = run.run(["systemctl", "show", "-p", "ActiveState", "-p", "SubState", "-p", "Result", "-p",
                         "LoadState", CAPTURE_DAEMON_UNIT], capture_output=True)
    except OSError:
        return "", ""
    if shown.returncode != 0:
        return "", ""
    values = {}
    for line in (shown.stdout or b"").decode(errors="replace").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    if "ActiveState" not in values or values.get("LoadState") == "not-found":
        return "", ""
    if values.get("LoadState") == "masked":
        return "masked", ""
    if values["ActiveState"] == "activating" and values.get("SubState") == "auto-restart":
        return "failed", values.get("Result", "")
    return values["ActiveState"], values.get("Result", "")


def invocation(package) -> Optional[str]:
    """The run that serves on the package's machine, the InvocationID systemd keeps for the unit: a new one
    each time the daemon starts, None where none serves."""
    try:
        return os.readlink(package.on_machine(INVOCATION_LINK)) or None
    except OSError:
        return None


def started(package) -> Optional[float]:
    """When the run that serves began, the wall-clock time systemd laid its invocation link at, None where no
    run serves."""
    try:
        return os.lstat(package.on_machine(INVOCATION_LINK)).st_mtime
    except OSError:
        return None


def serving(package, clock=time.time) -> Optional[str]:
    """The run that serves where it has served `DAEMON_SETTLE_S`, its camera providers settled: its
    InvocationID, None where no run serves or the run is younger. It reads one link and starts no process, so
    a refused port's status pass asks it twice a second."""
    served, began = invocation(package), started(package)
    if served is None or began is None or clock() - began < DAEMON_SETTLE_S:
        return None

    return served


def awaited(package, sleep=None, clock=time.time) -> Optional[str]:
    """Wait up to `DAEMON_READY_S` for a run that serves (`serving`), polled every `DAEMON_POLL_S`: its
    InvocationID, None where none serves by then. The boot starts the capture service beside nxsd, so a
    bring-up at boot asks the service before it touches it."""
    sleep = sleep or time.sleep
    waited = 0.0
    while (served := serving(package, clock)) is None and waited < DAEMON_READY_S:
        sleep(DAEMON_POLL_S)
        waited += DAEMON_POLL_S

    return served


def cameras(run=subprocess) -> Optional[int]:
    """How many cameras the running daemon numbers, by the last index the Argus source's refusal names
    (`COUNT`). None where no such refusal reads back: no daemon, no source element, no answer in `COUNT_S`."""
    try:
        counted = run.run(list(COUNT), capture_output=True, timeout=COUNT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = MAX_INDEX.search(bytes(counted.stdout or b"") + bytes(counted.stderr or b""))

    return int(found.group(1)) + 1 if found else None


def refused(invocation: str, run=subprocess) -> Optional[Dict[str, int]]:
    """The configuration files the run `invocation` refused, each with the booted mode it missed
    (`REFUSED_CONFIGURATION`), from the run's journal. None where the journal did not read (a failed exit,
    or `JOURNAL_UNREAD` on its stderr): an empty read is then no proof that the run refused nothing."""
    try:
        journal = run.run(["journalctl", "--no-pager", "-o", "cat", f"_SYSTEMD_INVOCATION_ID={invocation}"],
                          capture_output=True)
    except OSError:
        return None
    said = (journal.stderr or b"").decode(errors="replace")
    if journal.returncode != 0 or any(hint in said for hint in JOURNAL_UNREAD):
        return None
    text = (journal.stdout or b"").decode(errors="replace")

    return {path: int(mode) for path, mode in REFUSED_CONFIGURATION.findall(text)}


def reset(say, run=subprocess, sleep=time.sleep) -> int:
    """Restart nvargus-daemon through the operator's rule and wait until it reads active (`ready`): 0,
    `-EPERM` once a refusal of the rule is said with the install that lays it, else `ready`'s codes."""
    from nxs.finding import Finding

    result = run.run(list(RESET), capture_output=True)
    if result.returncode != 0:
        lines = [line.strip() for line in (result.stderr or b"").decode(errors="replace").splitlines()]
        why = next((line for line in lines if line), f"exit {result.returncode}")
        say(Finding("nvargus-daemon", f"cannot restart: {why}", [REPAIR]))
        return -errno.EPERM

    return ready(run, sleep)


def ready(run=subprocess, sleep=time.sleep) -> int:
    """Wait until nvargus-daemon reads active, then a settle for its camera providers: 0, `-ETIMEDOUT`
    where it did not read active in `DAEMON_READY_S`."""
    waited = 0.0
    while unit_state(run)[0] != "active":
        if waited >= DAEMON_READY_S:
            return -errno.ETIMEDOUT
        sleep(DAEMON_POLL_S)
        waited += DAEMON_POLL_S
    sleep(DAEMON_SETTLE_S)

    return 0
