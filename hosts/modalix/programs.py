# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's own programs on the root. `up` runs after the links: each stream's node, a camera door or a
passive node, bound to its driver, then the port's media pipeline (`pipeline`), each stream's link's capture
record at the index of its capture node, and the delivery check holds each stream's link the bring-up reached
to the rate the root settled for it (`roles.reached_rates`). A run of `up` for one link keeps that link as
reached (`roles.reach`). The pipeline writes each colour link's tuning file into the tuning directory, the package's
`frames.data`, which the frame library reads at its session's start. `recover` binds each node again. Each is
bound to the package, the port and `say` (`roles.programs`). `report` names the port's capture numbering for
the host block's report, and `kernel` the kernel the machine runs where the camera kernel package put its own
build in a boot slot and SiMa's still runs, which `install` says and `setup` refuses."""

from __future__ import annotations

import errno
import os
import platform
from typing import TYPE_CHECKING, Any, Dict

from nxs.camera import delivery
from nxs.finding import Finding
from nxs.host import record, roles
from nxs.host.capture_node import VIDEO4LINUX
from nxs.host.streams import Form

from . import numbering, pipeline, sima_frames, sima_tuning
from .boot import BOOT_SLOTS, UBOOT_ENV, uboot_env

if TYPE_CHECKING:
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved
    from nxs.host.streams import Stream
    from nxs.owner import Run

#: The I2C bus's probe, which the package's access rule gives the operator.
DRIVERS_PROBE = "/sys/bus/i2c/drivers_probe"
#: The camera kernel package's record of the slot its kernel lies in, the build mark its kernel's version
#: carries, and its script that puts the kernel into a slot and makes U-Boot boot it.
KERNEL_SLOT_STATE = "/var/lib/nxs-modalix/kernel-slot"
KERNEL_MARKER = "(nxs-modalix@"
KERNEL_SLOT = "/usr/lib/nxs-modalix/kernel-slot"
#: What a stream's node that has not bound tells the operator to read.
DMESG = "sudo dmesg | grep -e nxs-csi2 -e nxs-hub-route"


def up(run: Run, package: HostPackage, solved: HostSolved, say) -> int:
    """Bind each stream's node of the port `solved` reads, set the port's media pipeline, lay the port's graph
    image, write each stream's link's capture record, then hold each link the bring-up reached to its rate: 0
    or a refusal. A run for one link keeps it as reached: 0."""
    if roles.reach(run, solved):
        return 0
    rates = roles.reached_rates(solved)
    rc = _bind(package, solved, say)
    if rc != 0:
        return rc
    try:
        lines = pipeline.apply(package, solved)
    except RuntimeError as exc:
        say(Finding.parse(solved.port, str(exc)))
        return -errno.EIO
    for line in lines:
        say(line)
    record.lay(solved)
    ids = _ids(package, solved)
    for stream in solved.streams:
        if stream.index in solved.links and stream.vc in ids:
            record.write(package, solved, solved.links[stream.index], ids[stream.vc],
                         pattern=solved.patterns.get(stream.index), **solved.paced.get(stream.index, {}))

    return delivery.deliver(solved.port, rates, say)


def kernel(package: HostPackage) -> Finding | None:
    """The kernel the machine runs where the camera kernel package put its build, SiMa's with the receiver's
    fixes, into a boot slot and SiMa's build still runs, with the step that boots the package's: the reboot
    where U-Boot's `boot_path` names that slot, else the slot's install and the reboot. None where the package
    records no slot, and where its build runs."""
    slot = _read(package, KERNEL_SLOT_STATE).strip()
    if f"boot/{slot}" not in BOOT_SLOTS or KERNEL_MARKER in _read(package, "/proc/version"):
        return None
    env = uboot_env(tuple(package.on_machine(f"/{path}") for path in UBOOT_ENV))
    step = "sudo reboot" if env.get("boot_path") == f"/{slot}/" else f"sudo {KERNEL_SLOT} install && sudo reboot"

    return Finding("", f"{platform.release()} runs SiMa's build, without the receiver's fixes of the camera kernel "
                       f"package's build in /boot/{slot}", [step])


def _read(package: HostPackage, path: str) -> str:
    """The text of the machine's file at `path`, empty where none reads."""
    found = package.on_machine(path)

    return found.read_text(errors="replace") if found.is_file() else ""


def report(package: HostPackage, solved: HostSolved, seen) -> Dict[str, Any]:
    """The port's capture numbering as the host page names it, the index of each channel's capture node, and
    its colour links' tuning files (`_tuning`)."""
    ids = _ids(package, solved)

    return {"capture_ids": ids, "tuning": _tuning(ids)}


def _tuning(ids: Dict[int, int]) -> str | None:
    """The tuning file of each of the port's capture nodes that holds one, a link that keeps SiMa's black levels
    named beside its file (`sima_tuning.kept_black_level`); None where the port's nodes hold none."""
    files = [sima_frames.tuning_dir() / sima_frames.tuning_name(ids[vc]) for vc in sorted(ids)]
    named = [(path, sima_tuning.kept_black_level(path)) for path in files if path.is_file()]

    return ", ".join(f"{path}" + (f" (link {kept} keeps SiMa's black levels)" if kept else "")
                     for path, kept in named) or None


def recover(run: Run, package: HostPackage, solved: HostSolved, say) -> int:
    """Bind each stream's node of the port `solved` reads again: 0 or a refusal."""
    return _bind(package, solved, say)


def _ids(package: HostPackage, solved: HostSolved) -> Dict[int, int]:
    """The index of the capture node of each of the port's channels, by its virtual channel."""
    return numbering.capture_ids(str(package.on_machine(VIDEO4LINUX)), int(solved.connector.boot["csi"]))


def _bind(package: HostPackage, solved: HostSolved, say) -> int:
    """Each stream's node bound to its driver, the first refusal said: 0, `-ENODEV` for a node the probe
    leaves unbound, or `-EPERM` for a probe the machine refuses."""
    adapter = pipeline.adapter(package, solved.connector.bus)
    for stream in solved.streams:
        rc = _bound(package, solved, stream, f"{adapter}-{int(stream.addr):04x}", say)
        if rc != 0:
            return rc

    return 0


def _bound(package: HostPackage, solved: HostSolved, stream: Stream, client: str, say) -> int:
    """The node of `stream`, the I2C client `client`, bound to its driver. A node its overlay declares a mode
    for binds at boot. A door that declares none deferred its first probe while its camera map served no
    mode, so the kernel probes it again once the pod is up."""
    if _driven(package, client):
        return 0
    node = f"link {solved.links.get(stream.index, stream.index)}'s " + (
        "camera door" if stream.form == Form.DOOR else "passive node")
    try:
        _probe(package, client)
    except OSError as exc:
        say(Finding(solved.port, f"{node} {client} has not bound its driver, and its probe was refused: {exc}",
                    ["nxs install"]))
        return -errno.EPERM
    if not _driven(package, client):
        say(Finding(solved.port, f"{node} {client} has not bound its driver", [DMESG]))
        return -errno.ENODEV

    return 0


def _driven(package: HostPackage, client: str) -> bool:
    return package.on_machine(f"/sys/bus/i2c/devices/{client}/driver").exists()


def _probe(package: HostPackage, client: str) -> None:
    """Ask the kernel to probe the I2C client `client` again. The probe is opened as it stands, never made."""
    fd = os.open(package.on_machine(DRIVERS_PROBE), os.O_WRONLY)
    try:
        os.write(fd, client.encode())
    finally:
        os.close(fd)
