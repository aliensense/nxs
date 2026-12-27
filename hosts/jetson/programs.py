# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's own programs on the root. `setup` runs the shared judgement of the boot, the system package
and the buses (`roles.setup`), then, before the links, the port's tuning built where the release reads one
and the installed one is not the port's table's (`tuning`): a build session opens a mode on the camera node,
so it runs before each link's configure and timing settle the head. `up` runs after the links: once
nvargus-daemon serves, the port's graph image and each stream's link's capture record at the id the running
service numbers it (`numbering`, `number`), with the service's run, and the delivery check holds each
stream's link the bring-up reached to the rate the root settled for it (`roles.reached_rates`). A run of `up`
for one link keeps that link as reached (`roles.reach`). `recover` restarts the capture service on a consumer's
error, and does nothing where a run newer than the one `up` read already serves: one service serves both
ports' roots. Each is bound to the package, the port and `say` (`roles.programs`). `setup`'s build and `up`
wait for a settled run of the service before they touch it, as the boot starts it beside nxsd. `ready`
answers whether one serves, as a status pass asks a port the host's own step refused, and answers no once
to a port refused for no run. `report` names the port's capture numbering and tuning for the host block's
report."""

from __future__ import annotations

import errno
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, Collection, Dict, List, Optional, Sequence, Set, Tuple

from nxs.camera import delivery
from nxs.finding import Finding
from nxs.host import record, roles
from nxs.host.capture_node import VIDEO4LINUX
from nxs.install.refusal import InstallError

from . import argus, jetson_frames, tree, tuning

if TYPE_CHECKING:
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved
    from nxs.owner import Run

#: Argus's locked request holds the exposure window and the gain the link's capture record states, 0 dB where
#: it states none, so a hold of the loop writes the values in effect into the record (`HostBlock.holds_record`).
LOCK_HOLDS_RECORD = True
#: The service's run each port's `up` last read, by port, in the process that runs the roots.
SERVED: Dict[str, str] = {}
#: The ports refused for a service that serves no run, each until its next readiness answer.
UNSERVED: Set[str] = set()
#: The sentences of a numbering nobody can name.
NO_COUNT = "the capture daemon names no count of its cameras, so it numbers no camera the tool can name"
NO_JOURNAL = ("the capture service's journal did not read, so the configurations it refused are unknown and "
              "it numbers no camera the tool can name")


def setup(run: Run, package: HostPackage, solved: HostSolved, say) -> int:
    """Judge the port's boot, the system package and the buses, then build the port's tuning before the
    links: the shared judgement's `REBOOT` or refusal, else 0 or the build's refusal."""
    rc = roles.setup(run, package, solved, say)

    return rc if rc != 0 else _tuned(package, solved, say)


def up(run: Run, package: HostPackage, solved: HostSolved, say) -> int:
    """Lay the port's graph image, write each stream's link's capture record and hold each link the bring-up
    reached to its rate once nvargus-daemon serves a settled run (`argus.awaited`): 0 or a refusal. A run for one
    link keeps it as reached: 0."""
    if roles.reach(run, solved):
        return 0
    rates = roles.reached_rates(solved)
    served = argus.awaited(package)
    if served is None:
        return _unserved(solved, say)
    SERVED[solved.port] = served
    UNSERVED.discard(solved.port)
    record.lay(solved)
    rc = _recorded(package, solved, argus.Reading(served), say)

    return rc if rc != 0 else delivery.deliver(solved.port, rates, say)


def ready(package: HostPackage, solved: HostSolved) -> int:
    """Whether the capture service serves a settled run (`argus.serving`), as a status pass asks the readiness
    of a port refused at the host's own step: 0, or `-EAGAIN` where it serves none yet. The first answer to a
    port refused for no run is `-EAGAIN` whatever serves by then, so a run that settles before the first pass
    still reads as a no and then a yes."""
    if solved.port in UNSERVED:
        UNSERVED.discard(solved.port)
        return -errno.EAGAIN

    return 0 if argus.serving(package) is not None else -errno.EAGAIN


def install(run: Run, package: HostPackage, say, source: Optional[str] = None) -> int:
    """`nxs install`'s program: lay the frame library of the release the machine runs (`jetson_frames.place`),
    then install the system package and the system files (`roles.install`). A release with no frame library
    is refused once the shared install answered, so the kernel package's refusal of a release comes first."""
    refused = jetson_frames.place(package)
    rc = roles.install(run, package, say, source)
    if refused is not None:
        raise InstallError(refused.fact, *refused.alternatives)

    return rc


def numbering(package: HostPackage, reading) -> Tuple[Optional[List[str]], Optional[str]]:
    """The modules the running service numbers, in its order, from one reading of its run (`argus.Reading`),
    and a sentence where they are not every module the booted tree lists. The daemon numbers, in module
    order, the modules whose source it added as it started (`_added`). Its own count of its cameras, read
    only where the tree lists modules, proves that set. Where the count reads none or another number, or a
    short count's journal did not read, the numbering is unknown: no modules, and the sentence says why."""
    listed = tree.platform_modules(str(package.on_machine(tree.DT_MODULES)))
    cameras = reading.cameras() if listed else 0
    if cameras == len(listed):
        return [path for path, _devname, _badge in listed], None
    if cameras is None:
        return None, NO_COUNT
    added = _added(package, listed, reading)
    if added is None:
        return None, NO_JOURNAL
    if len(added) != cameras:
        return None, (f"the capture daemon numbers {cameras} of the tree's {len(listed)} cameras, and "
                      f"{len(added)} have a sensor and a configuration, so it numbers no camera the tool can name")

    return added, f"the capture daemon numbers {cameras} of the tree's {len(listed)} cameras"


def number(package: HostPackage, solved: HostSolved, among: Optional[Collection[str]] = None) -> Dict[int, int]:
    """The capture id of each of the port's channels, by its virtual channel: its node's rank among the
    modules `among`, the ones the running service numbers (`numbering`), or among every module the booted
    tree lists."""
    return tree.capture_ids(str(package.on_machine(solved.connector.bus)),
                            sysfs_i2c=str(package.on_machine(tree.SYSFS_I2C)),
                            modules=str(package.on_machine(tree.DT_MODULES)),
                            among=None if among is None else set(among))


def report(package: HostPackage, solved: HostSolved, seen) -> Dict[str, Any]:
    """The port's capture numbering as the booted tree gives it and its installed tuning file, as the host
    page names them; no tuning where none is installed."""
    badge = solved.connector.boot["badge"]
    built = sorted(found.name for found in package.on_machine(tuning.SETTINGS).glob(f"{badge}.*") if found.is_file())

    return {"capture_ids": number(package, solved), "tuning": str(tuning.SETTINGS / built[0]) if built else None}


def recover(run: Run, package: HostPackage, solved: HostSolved, say) -> int:
    """Restart nvargus-daemon for the port `solved` reads, unless a run newer than the one its `up` read
    already serves: 0 or a refusal."""
    seen, served = SERVED.get(solved.port), argus.invocation(package)
    if seen is not None and served not in (None, seen):
        return 0
    rc = argus.reset(say)
    if rc == 0:
        SERVED[solved.port] = argus.invocation(package)

    return rc


def _tuned(package: HostPackage, solved: HostSolved, say) -> int:
    """The port's tuning built where the release reads one and the installed one is not current, in `setup`
    before the links, since each session opens a mode on the camera node: 0 or the build's refusal. A port that
    carries no stream has no such node and builds none. The build stops and starts the capture service, so it
    waits for a run that serves first (`argus.awaited`)."""
    if not solved.streams or not tuning.required(package) or tuning.current(package, solved):
        return 0
    if argus.awaited(package) is None:
        return _unserved(solved, say)

    return tuning.build(package, solved, say, sensor_id=_sensor_id(package, solved))


def _unserved(solved: HostSolved, say) -> int:
    """Refuse the port for a capture service that serves no run, with its reset, and hold the port's next
    readiness answer at no (`ready`): `-EIO`."""
    say(Finding(solved.port, "nvargus-daemon serves no run", [" ".join(argus.RESET)]))
    UNSERVED.add(solved.port)

    return -errno.EIO


def _sensor_id(package: HostPackage, solved: HostSolved) -> int:
    """The capture source the tuning's sessions open: the port's lowest capture id, 0 where the booted tree
    numbers none."""
    ids = number(package, solved)

    return min(ids.values()) if ids else 0


def _recorded(package: HostPackage, solved: HostSolved, reading, say) -> int:
    """Write each stream's link's capture record at the id the running service numbers it, with the
    service's run, and drop the record of a link it numbers no camera for, so no session opens another
    port's camera for the link's: 0, or a refusal where the numbering is unknown or the service refused the
    port's configuration."""
    among, said = numbering(package, reading)
    if among is None:
        say(Finding(solved.port, said, [f"nxs describe {solved.port}"]))
        return -errno.EIO
    ids = number(package, solved, among)
    placed = [(stream, solved.links[stream.index]) for stream in solved.streams if stream.index in solved.links]
    for stream, link in placed:
        if stream.vc in ids:
            record.write(package, solved, link, ids[stream.vc], run=reading.invocation,
                         pattern=solved.patterns.get(stream.index), **solved.paced.get(stream.index, {}))
        else:
            record.path(solved.port, link).unlink(missing_ok=True)
    numbered = [f"link {link} on capture {ids[stream.vc]}" for stream, link in placed if stream.vc in ids]
    refusal = _refusal(package, solved, reading) if len(numbered) < len(placed) else None
    if refusal is not None:
        say(Finding(solved.port, refusal, [f"nxs describe {solved.port}"]))
        return -errno.EIO
    if said is not None:
        say(f"{solved.port}: {said}" + (": " + ", ".join(numbered) if numbered else ""))

    return 0


def _refusal(package: HostPackage, solved: HostSolved, reading) -> Optional[str]:
    """The sentence of a configuration file under the port's badge the service's run refused, on a release
    that reads a built tuning: the daemon then adds no source for the port's modules. None where it refused
    none of the port's."""
    refused = (reading.refused() or {}) if tuning.required(package) else {}
    badge = solved.connector.boot["badge"]
    for path, mode in refused.items():
        if PurePath(path).stem == badge:
            return (f"the capture service refused {path}: it holds no parameter set for booted mode {mode}, "
                    f"so the service serves none of {solved.port}'s cameras and numbers the other ports' "
                    f"without them")

    return None


def _added(package: HostPackage, listed: Sequence[Tuple[str, str, str]], reading) -> Optional[List[str]]:
    """The listed modules the daemon added a source for as it started, by their node paths: those whose
    subdevice the kernel registered and, on a release that reads a built tuning, whose badge has its file
    and no refusal in the run's journal. None where that journal did not read."""
    registered = _registered(package)
    live = [(path, badge) for path, devname, badge in listed if devname in registered]
    if not tuning.required(package):
        return [path for path, _badge in live]
    refused = reading.refused()
    if refused is None:
        return None
    left_out = {PurePath(path).stem for path in refused}
    settings = package.on_machine(tuning.SETTINGS)

    return [path for path, badge in live
            if badge not in left_out and any(found.is_file() for found in settings.glob(f"{badge}.*"))]


def _registered(package: HostPackage) -> set:
    """The names of the subdevices the machine's kernel registered (`<driver> <bus>-<addr>`)."""
    names = set()
    for entry in package.on_machine(VIDEO4LINUX).glob("v4l-subdev*"):
        try:
            names.add((entry / "name").read_text().strip())
        except OSError:
            continue

    return names
