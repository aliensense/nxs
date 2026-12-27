# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's ISP tuning for a port: each pooled sensor's vendor override fetched by its digest, folded into
the capture stack's tuning for each mode of the port's capture table by nvargus-daemon in configuration mode,
and written under the module's badge. The build runs as the operator: the capture rule
(`system/capture.sudoers`) stops the service before it and starts it after, and the install makes the
settings directory the operator's. A port's tuning is current while its record names the table, the release
and the overrides it was built for."""

from __future__ import annotations

import dataclasses
import errno
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Mapping, Optional

from nxs import store
from nxs.finding import Finding

from . import slots
from .argus import CAPTURE_DAEMON_UNIT, DAEMON_SETTLE_S, REPAIR

if TYPE_CHECKING:
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved

#: Where the capture stack reads a module's tuning, by its badge.
SETTINGS = Path("/var/nvidia/nvcam/settings")
#: The capture daemon, run in configuration mode for the build.
DAEMON = "/usr/sbin/nvargus-daemon"
#: Where the daemon folds a vendor's override in, under the settings directory.
OVERRIDE = "camera_overrides.isp"
#: The environment that puts the daemon in configuration mode.
CONFIG_ENV = "NVCAMERA_NITO_PATH"
#: The badge's characters the daemon names the built file by.
BADGE_CHARS = 31
#: Seconds one mode's session gets to open.
SESSION_S = 15
#: Seconds a process the build started gets to end at SIGTERM before it is killed.
END_S = 8
#: Seconds a killed process gets to be reaped. A daemon that outlives it refuses its mode.
KILL_S = 4
#: Seconds the capture rule's stop or start of the service gets, past systemd's default stop bound of 90 s.
SERVICE_S = 128
#: The first L4T major that reads a built tuning; an older one needs none.
L4T_MAJOR = 39
#: The files NVIDIA's camera hotfix lays that the daemon's configuration mode needs. A stock image has none.
HOTFIX = ("/usr/sbin/nvcfg2nito", "/usr/lib/aarch64-linux-gnu/nvidia/libnvm_cam_tuning_l4t_cfg2nito.so",
          "/var/nvidia/nvcam/settings/template.nito")
#: What the daemon prints once it wrote a mode's parameter set.
WRITTEN = re.compile(r"written to\s+Knobset (\d+)")
#: The last lines of a mode's daemon log a refusal carries.
TAIL_LINES = 4
#: The capture rule's stop and start of the service, with no password asked.
STOP = ("sudo", "-n", "systemctl", "stop", CAPTURE_DAEMON_UNIT)
START = ("sudo", "-n", "systemctl", "start", CAPTURE_DAEMON_UNIT)


class Refused(RuntimeError):
    """A build refused: its finding."""


def required(package: HostPackage) -> bool:
    """Whether the machine's release reads a built tuning: L4T 39 on, or a release that does not read."""
    release = package.release()

    return release is None or int(release.split(".")[0]) >= L4T_MAJOR


def current(package: HostPackage, solved: HostSolved) -> bool:
    """Whether the port's installed tuning was built for its table, the release and the overrides."""
    badge = solved.connector.boot["badge"]
    record = package.on_machine(SETTINGS / f"nxs-{badge}.digest")
    built = package.on_machine(SETTINGS / f"{badge}.nito")

    return built.is_file() and record.is_file() and record.read_text().strip() == digest(package, solved)


def digest(package: HostPackage, solved: HostSolved) -> str:
    """The name of the port's tuning: its release, its capture table's rows and each override's digest."""
    facts = {"release": package.release(), "rows": [dataclasses.asdict(row) for row in solved.table],
             "overrides": {c: o["sha256"] for c, o in sorted(overrides(package, solved).items())}}

    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def overrides(package: HostPackage, solved: HostSolved) -> Dict[str, Mapping[str, str]]:
    """The vendor override the package's `sensors.yaml` names for each sensor the table pools, by its
    compatible: `override_url` and `sha256`."""
    sensors = slots.sensors(package.directory / slots.SENSORS.name)
    pooled = sorted({row.pool for row in solved.table})
    found = {c: (sensors.get(c.split(",", 1)[-1]) or {}).get("tuning") for c in pooled}

    return {c: tuning for c, tuning in found.items() if tuning}


def build(package: HostPackage, solved: HostSolved, say, sensor_id: int = 0, run=subprocess,
          sleep=time.sleep) -> int:
    """Build and install the port's tuning, the service stopped around it: 0 or a refusal."""
    try:
        fetched = {c: fetch(o["override_url"], o["sha256"], say) for c, o in overrides(package, solved).items()}
        built = _stopped(package, solved, fetched, sensor_id, run, sleep)
    except Refused as refused:
        say(refused.args[0])
        return -errno.EIO
    except PermissionError as refused:
        say(refused.args[0])
        return -errno.EPERM
    badge = solved.connector.boot["badge"]
    _installed(package.on_machine(SETTINGS / f"{badge}.nito"), built)
    _installed(package.on_machine(SETTINGS / f"nxs-{badge}.digest"), (digest(package, solved) + "\n").encode())
    say(f"{solved.port}: tuning {SETTINGS / f'{badge}.nito'} built for {len(solved.table)} modes")

    return 0


def fetch(url: str, sha256: str, say) -> Path:
    """The vendor override at `url` in the operator's store under its digest, fetched once."""
    target = _store() / f"{sha256}.isp"
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == sha256:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    say(f"tuning: fetching the vendor override {url}")
    try:
        data = urllib.request.urlopen(url).read()
    except OSError as exc:
        raise Refused(Finding("tuning", f"cannot fetch {url} ({exc})",
                              [f"copy the file to {target} by hand (sha256 {sha256}), then nxs up"])) from exc
    if hashlib.sha256(data).hexdigest() != sha256:
        raise Refused(Finding("tuning", f"{url}: sha256 {hashlib.sha256(data).hexdigest()}, the host package "
                                        f"names {sha256}"))
    target.write_bytes(data)

    return target


def _installed(path: Path, data: bytes) -> None:
    """`path` holding `data`, renamed into place in the settings directory, which the operator owns: a file
    of root's there is replaced, where an open of it for writing is refused."""
    staged = path.with_name(f".{path.name}.nxs")
    staged.write_bytes(data)
    os.replace(staged, path)


def _stopped(package: HostPackage, solved: HostSolved, fetched: Mapping[str, Path], sensor_id: int, run,
             sleep) -> bytes:
    """The built tuning's bytes, each mode's session run with the service stopped, and the service started
    again whatever the sessions did. A stop that outlives `SERVICE_S` refuses the build."""
    try:
        stopped = run.run(list(STOP), capture_output=True, timeout=SERVICE_S)
    except subprocess.TimeoutExpired as late:
        _start(run)
        raise Refused(Finding(solved.port, f"nvargus-daemon: did not stop in {SERVICE_S} s")) from late
    if stopped.returncode != 0:
        why = (stopped.stderr or b"").decode(errors="replace").strip() or f"exit {stopped.returncode}"
        raise PermissionError(Finding(solved.port, f"nvargus-daemon: cannot stop: {why}", [REPAIR]))
    try:
        with tempfile.TemporaryDirectory() as home:
            causes = {n: _session(package, n, row, fetched.get(row.pool), sensor_id, Path(home), run, sleep)
                      for n, row in enumerate(solved.table)}
            missing = [n for n, cause in causes.items() if cause is not None]
            if missing:
                raise Refused(_without_hotfix(package, solved)
                              or Finding(solved.port, _unwritten(missing, len(solved.table), causes[missing[0]])))
            return (Path(home) / f"{solved.connector.boot['badge'][:BADGE_CHARS]}.nito").read_bytes()
    finally:
        package.on_machine(SETTINGS / OVERRIDE).unlink(missing_ok=True)
        _start(run)


def _start(run) -> None:
    """The capture rule's start of the service, in `SERVICE_S`. A start that fails or outlives it leaves the
    service down, and the port's `up` then refuses on `nvargus-daemon serves no run`."""
    try:
        run.run(list(START), capture_output=True, timeout=SERVICE_S)
    except subprocess.TimeoutExpired:
        return


def _without_hotfix(package: HostPackage, solved: HostSolved) -> Optional[Finding]:
    """The first file of NVIDIA's camera hotfix the machine lacks, with the step that lays it; None where each
    is there. Asked where a build left a mode unwritten, since the daemon's log names no such cause, and never
    before a build."""
    absent = next((file for file in HOTFIX if not package.on_machine(file).is_file()), None)
    if absent is None:
        return None

    return Finding(solved.port, f"the capture daemon's configuration mode on L4T {package.release()} needs "
                                f"NVIDIA's camera hotfix ({absent} is absent)",
                   ["install NVIDIA's camera hotfix (Integration & Operation Manual, section 3.2)"])


def _unwritten(missing: List[int], modes: int, cause: str) -> str:
    """The refusal's fact: the modes no parameter set was written for, and why for the first of them."""
    fact = f"no parameter set was written for mode {', '.join(str(n) for n in missing)} of {modes}"

    return f"{fact}: {cause}" if cause else fact


def _session(package: HostPackage, n: int, row, vendor: Path | None, sensor_id: int, home: Path, run,
             sleep) -> Optional[str]:
    """Mode `n`'s session on a daemon of its own in configuration mode, the mode's sensor's override placed
    where the daemon folds it in: None where the daemon wrote the mode's parameter set, else why not
    (`_cause`). A daemon that exited before the session ends the mode with no session run. The set is
    written as the session starts, so no frame has to come. A daemon that does not end (`_ended`) refuses
    the mode whatever its log says."""
    override = package.on_machine(SETTINGS / OVERRIDE)
    if vendor is not None:
        override.write_bytes(vendor.read_bytes())
    else:
        override.unlink(missing_ok=True)
    log = home / f"daemon-{n}.log"
    with log.open("wb") as out:
        daemon = run.Popen([DAEMON], cwd=home, stdout=out, stderr=subprocess.STDOUT,
                           env={**os.environ, "HOME": str(home), CONFIG_ENV: "CONFIG"})
        sleep(DAEMON_SETTLE_S)
        exited = daemon.poll() is not None
        if not exited:
            _opened(run, n, row, sensor_id)
        if not _ended(daemon):
            return f"mode {n}'s daemon did not end at SIGTERM in {END_S} s nor at SIGKILL in {KILL_S} s"
    text = log.read_text(errors="replace")

    return None if n in {int(m) for m in WRITTEN.findall(text)} else _cause(n, text, exited)


def _opened(run, n: int, row, sensor_id: int) -> None:
    """Mode `n`'s session at the row's default rate, under `timeout`: SIGTERM at `SESSION_S`, SIGKILL
    `END_S` later. A session that outlives both and `KILL_S` is left, and the daemon's log judges the mode."""
    rate = max(1, int(row.default_fps or row.max_fps or 30))
    try:
        run.run(["timeout", "-k", str(END_S), str(SESSION_S), "gst-launch-1.0", "nvarguscamerasrc",
                 f"sensor-id={int(sensor_id)}", f"sensor-mode={n}", "num-buffers=2", "!",
                 f"video/x-raw(memory:NVMM),width={row.width},height={row.height},framerate={rate}/1", "!",
                 "fakesink"], capture_output=True, timeout=SESSION_S + END_S + KILL_S)
    except subprocess.TimeoutExpired:
        return


def _ended(daemon) -> bool:
    """Whether `daemon` ended: at SIGTERM in `END_S`, else at SIGKILL in `KILL_S`. One that outlives both
    holds the camera past the build, which then refuses."""
    for stop, bound in ((daemon.terminate, END_S), (daemon.kill, KILL_S)):
        stop()
        try:
            daemon.wait(timeout=bound)
            return True
        except subprocess.TimeoutExpired:
            continue

    return False


def _cause(n: int, text: str, exited: bool) -> str:
    """Why mode `n`'s daemon, whose log is `text`, wrote no parameter set: whether it exited before its
    session, and its log's last `TAIL_LINES` lines. Empty where it ran and logged nothing."""
    lines = [line.strip() for line in text.splitlines() if line.strip()][-TAIL_LINES:]
    said = "".join(f"\n    {line}" for line in lines)
    if exited:
        return f"mode {n}'s daemon exited before its session" + (f", its log ends:{said}" if said else "")

    return f"mode {n}'s daemon log ends:{said}" if said else ""


def _store() -> Path:
    """The operator's store of fetched overrides."""
    return store.home_dir() / "tuning" / "overrides"
