# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The role bodies every host shares. `setup` judges the boot, the system package's version and the access
to the buses, and writes no boot file: a boot-table change the installed files lack is its run's root step,
which the tool takes (`nxs.actions.session.root_step`), never nxsd. `boot` makes the change in its own
process as one privileged act. `up` runs after the links, writes each link's capture record at its
capture node, which a V4L2 session opens, and holds each link to its rate (`delivery.deliver`). On a port with
an NXS Hub the owner's bring-up runs `up` once for each camera link before the port's own, and the kernel skips
the run of a link that is down: such a run keeps its link as reached (`reach`), so a host's delivery check
counts the links that came up alone (`reached_rates`). `install` installs the system package and the system
files as one act. A host package's module lays its own bodies over these by role name, and each body says its
lines to its run's log (`Run.log`).

A role answers 0, `nxs.owner.REBOOT` where the machine takes the change at its next boot, or a negative errno.
`view` alone answers its window's command line (`nxs.host.view`). A package whose `boot` names no loader judges no
boot and changes none: its boot files are laid in the generation alone."""

from __future__ import annotations

import errno
import functools
import hashlib
import os
import platform
import time
from types import ModuleType
from typing import TYPE_CHECKING, Dict, Mapping, Set

from nxs import blocks, owner, store
from nxs.camera import delivery
from nxs.host import view
from nxs.finding import Finding, InfeasibleConfig
from nxs.host import boot as host_boot
from nxs.host import capture_node, record, system
from nxs.host.package import HostPackageError
from nxs.install import privileged
from nxs.install import system as system_package
from nxs.install.refusal import InstallError
from nxs.version import tool_base_version, tool_version

if TYPE_CHECKING:
    from nxs.compose import Program
    from nxs.host.boot import Change
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved
    from nxs.host.streams import Stream

#: The one command that repairs what `setup` refuses.
REPAIR = "nxs install"
#: What a wanted boot file the installed one differs from holds.
ANOTHER_TABLE = "another boot table than the generation's"
#: What a refused `--fdt` offers: the device trees a Jetson holds.
LIST_DTBS = "ls /boot/dtb /boot/*.dtb"
#: The command that installs the camera kernel package alone.
KERNEL_PACKAGE = "nxs host run install"
#: The role `nxs install` runs.
INSTALL = "install"
#: The directory of logind's drop-ins, which logind reads at its start alone: the machine takes one at its next boot.
LOGIND_DROP_INS = "/etc/systemd/logind.conf.d/"
#: The roles that take no root.
FORCED = (INSTALL,)
#: The roles that run on the root, in the owner's runner: `setup` before the links, `up` after them, and
#: `recover` on a consumer's error.
ON_ROOT = ("setup", "up", "recover")
#: The hook of a package's module that answers whether the host serves a port's capture, as a status pass asks
#: the readiness of a port refused at the host's own step: 0 where it serves, a negative errno where not.
READY = "ready"
#: The links each port's bring-up reached, by port, in the process that runs the roots: kept by each link's run
#: of `up` (`reach`), cleared by `setup` and by the port's own `up`. A port no link's run reached holds none.
REACHED: Dict[str, Set[str]] = {}


def programs(package: HostPackage, solved: HostSolved, module: ModuleType | None) -> Mapping[str, Program]:
    """The programs of `package` for the port `solved` reads, by role name, with `module`'s laid over them:
    each role the package lists that takes a root. A module's body is bound to the package and the port, and
    says its lines to its run's log, as `setup` and `boot` are (`_said`). A listed role with no body is
    refused. The module's hook `ready`, where it states one, is bound to the package and the port and answers
    the owner's readiness (`owner.READINESS`)."""
    said = {"setup": setup, "boot": boot, "up": up}
    said.update({role: getattr(module, role) for role in package.program_names() if hasattr(module, role)})
    bodies = {"view": functools.partial(view.view, package=package, solved=solved),
              **{role: functools.partial(_said, body, package=package, solved=solved) for role, body in said.items()}}
    listed = [role for role in package.program_names() if role not in FORCED]
    for role in listed:
        if role not in bodies:
            raise HostPackageError(f"{package.directory / 'programs.py'}: states no body for the role {role}")
    ready = getattr(module, READY, None)
    hooked = {owner.READINESS: lambda run: ready(package, solved)} if ready is not None else {}

    return {**{role: bodies[role] for role in listed}, **hooked}


def _said(body, run, **bound) -> int:
    """`body` run with `bound`, its lines said to the log of `run` (`Run.log`)."""
    return body(run, say=run.log, **bound)


def setup(run, package, solved, say) -> int:
    """Judge the port's boot, the system package's version and the access to the buses: 0, `REBOOT` or a
    refusal. It writes no boot file. Where the machine holds any of the wanted files and an installed one
    differs from the wanted one, or none stands at its path, the change is the run's root step (`_root_step`),
    which the tool takes at its terminal or through `sudo -n`, and each entry it leaves out is said. Where they
    stand, the running boot judges them (`judged`). A machine that holds none of them boots through no entry the
    loader reads, and its boot cannot be judged. The links the port's last bring-up reached are cleared first
    (`REACHED`)."""
    REACHED.pop(solved.port, None)
    _refuse_closed_bus(package, solved)
    _refuse_other_system_package(package)
    change = boot_change(package, solved)
    if change is None:
        return 0
    if lacked(change) and any(change.installed.get(path) is not None for path in change.wanted):
        for line in change.dropped:
            say(f"{solved.port}: {line}")
        run.stage(_root_step(solved.port, change))
        return owner.REBOOT
    verdicts = judged(package, change).values()
    if False in verdicts:
        return owner.REBOOT
    if None in verdicts:
        say(f"{solved.port}: the boot cannot be judged")
    return 0


def boot(run, package, solved, say) -> int:
    """Make the boot-table change where the installed files differ: 0, `REBOOT` or `-EPERM` with the staged
    command said."""
    del run
    change = boot_change(package, solved)
    if change is None:
        return 0
    changed = lacked(change)
    if not changed:
        return 0
    if not privileged.apply(change.act, say).done:
        return -errno.EPERM
    _recorded(changed, change.wanted, store.LANDED)
    for line in ("boot table installed", *change.lines):
        say(f"{solved.port}: {line}")
    return owner.REBOOT


def up(run, package, solved, say) -> int:
    """Lay the port's graph image, write each stream's link's capture record at its capture node
    (`_capture_node`), then hold each link the bring-up reached to its rate (`delivery.deliver`): 0 or its
    refusal. A link with no capture node is refused in one line that names the row pinning it. A run for a link
    keeps it as reached and does nothing more (`reach`)."""
    if reach(run, solved):
        return 0
    rates = reached_rates(solved)
    record.lay(solved)
    for stream in solved.streams:
        link = solved.links.get(stream.index)
        if link is not None:
            node = _capture_node(package, solved, stream, link)
            record.write(package, solved, link, node, node=f"/dev/{capture_node.CAPTURE}{node}",
                         pattern=solved.patterns.get(stream.index), **solved.paced.get(stream.index, {}))

    return delivery.deliver(solved.port, rates, say)


def reach(run, solved) -> bool:
    """Keep the link the run `run` of `up` acts for as reached in the bring-up of the port `solved` reads, by its
    member (`blocks.member`): whether the run acts for a link. The port's own run acts for none."""
    if run.resource is None:
        return False
    REACHED.setdefault(solved.port, set()).add(blocks.member(run.resource))

    return True


def reached_rates(solved) -> dict[str, int]:
    """The rate of each stream's link of the port `solved` reads that its bring-up reached (`HostSolved.rates`),
    as its delivery check counts them, the reached links then cleared: every stream's link where no link's run
    reached the port, as on a lone head or a port whose image names no link."""
    rates = solved.rates()
    reached = REACHED.pop(solved.port, None)

    return rates if reached is None else {link: rate for link, rate in rates.items() if link in reached}


def install(run, package, say, source=None) -> int:
    """Install the system package from `source`, else its release page, and the system files as one act: 0,
    `REBOOT` or `-EPERM` with the staged command said. The kernel the package left running, where its module
    names one (`_kernel`), is said with its step, and answers `REBOOT`, as does each logind drop-in logind has
    not read (`_unread`), whose write is recorded as staged in this boot before the act and as landed once the act
    is done. InstallError where the system package refuses (`_wanted`) or its install does."""
    del run
    spec = package.system_package()
    took = spec and system_package.install(spec, *_wanted(package, spec), source, say)
    act = system.act(package, privileged.operator())
    unread = _unread(package, act)
    lines, restart = _said_after(took, unread)
    # Staged before the act, as a boot file's root step is: a staged act the operator runs by hand lands it too.
    _staged(unread, act.files, {path: store.file_bytes(package.on_machine(path)) for path in unread})
    if not privileged.apply(privileged.merge(*_acts(took), act), say).done:
        return -errno.EPERM
    _recorded(unread, act.files, store.LANDED)
    for line in lines:
        say(line)
    if (running := _kernel(package)) is not None:
        say(running)
    return owner.REBOOT if restart or running is not None else 0


def _said_after(took, unread: list) -> tuple:
    """`(lines, restart)`: what an install says after its act, and whether the machine takes it at its next boot.
    That is the line of the system package's install `took` and its restart, and each logind drop-in of `unread`."""
    lines = took.line.splitlines() if _acts(took) else []
    for path in unread:
        lines += [f"{path}: logind takes it at the next boot", "  - sudo reboot"]

    return lines, bool(took and took.restart) or bool(unread)


def _recorded(paths, files: Mapping[str, bytes], kind: str) -> None:
    """Record each of `paths` as `kind` in this boot, with its bytes of `files` (`store.boot_file_written`)."""
    for path in paths:
        store.boot_file_written(path, files[path], kind)


def _staged(paths, files: Mapping[str, bytes], installed: Mapping[str, bytes | None]) -> None:
    """Record each of `paths` as staged in this boot (`_recorded`), but one whose `installed` bytes a record saw land
    (`_landed`). That record stays until other bytes land: the staged step may never be taken, and the bytes that
    stand are then judged by it again."""
    _recorded([path for path in paths if not _landed(path, installed.get(path))], files, store.STAGED)


def _landed(path: str, data: bytes | None) -> bool:
    """Whether the tool's record saw `data` land as the boot file at `path`, in this boot or an earlier one."""
    recorded = store.boot_file_boot(path, data) if data is not None else None

    return recorded is not None and recorded[1]


def _unread(package: HostPackage, act) -> list:
    """Each system file of `act` that logind reads at its start alone (`LOGIND_DROP_INS`) and has not read yet:
    its bytes the machine's file lacks, or the running boot did not take them (`_took`). Read before the act
    lands the files."""
    return [path for path, data in act.files.items() if path.startswith(LOGIND_DROP_INS)
            and (store.file_bytes(package.on_machine(path)) != data or waits(package, path))]


def install_program(package: HostPackage):
    """The body of `package`'s `install` program, the one `nxs install` and `nxs host run install` both run:
    the package's `programs` module's own `install` where it states one, else the shared `install`."""
    return getattr(package.module("programs"), INSTALL, None) or install


def _wanted(package: HostPackage, spec: system_package.SystemPackage) -> tuple:
    """`(release, version)`: the machine's release and this tool's, the two the system package `spec` is built
    for. InstallError where the release does not read (`system.machine_release`), and where this nxs is a source tree,
    which no release page serves."""
    name = spec.repository.split("/", 1)[1]
    release = system_package.machine_release(package.name, spec, package.release())
    if tool_base_version() is None:
        raise InstallError(f"this nxs is a source tree, and {name} is built for a release of nxs",
                           f"sudo apt install ./{name}_{release}_<arch>.deb")

    return release, tool_version()


def _acts(took) -> tuple:
    """The act the system package's install made, none where it stays or none is stated."""
    return (took.act,) if took and took.act is not None else ()


def _root_step(port: str, change: Change) -> owner.RootStep:
    """The root step that installs `change`: its act staged (`privileged.stage`), its line naming each wanted
    file the installed ones lack (`lacked`). Each is recorded as staged in this boot (`_staged`): the record
    names the wanted bytes, so it judges the file only once the act has landed them, and the step's taker records
    those bytes landed where the step is done (`RootStep.lands`)."""
    script = privileged.stage(change.act) / privileged.SCRIPT
    files = lacked(change)
    _staged(files, change.wanted, change.installed)
    line = f"{port}: {', '.join(files)} {'holds' if len(files) == 1 else 'hold'} {ANOTHER_TABLE}"

    return owner.RootStep(line, ("sh", str(script)), change.act.name,
                          tuple((path, hashlib.sha256(change.wanted[path]).hexdigest()) for path in files))


def boot_change(package: HostPackage, solved: HostSolved) -> Change | None:
    """The boot-table change of the port `solved` reads, as `package`'s loader makes it for the generation's
    declared ports (`HostSolved.declared`) from the boot files of the port and of each one beside it, so the
    step of each port installs the same entry; None where the package names no loader. A port that carries no
    stream boots no file, since the host's own entry boots its bus: none of its own, and none beside another's.
    Its change is None too, unless it drops an entry, such as the overlay of a port that left."""
    loader = package.loader()
    if loader is None:
        return None
    files = {name: data for each in (*solved.beside, solved) if each.streams
             for name, data in package.files(each).items()}
    change = loader.change(solved.port, files, solved.declared)

    return change if solved.streams or change.dropped else None


def entry_change(package: HostPackage, fdt: str | None) -> Change | None:
    """The host's own change of its boot entry, outside any port's, as `package`'s loader makes it for the base
    device tree `fdt` names (`nxs compose --fdt`); None where the loader makes none."""
    loader = package.loader()
    stated = getattr(loader, "entry", None)

    return None if stated is None else stated(fdt)


def fdt_refusal(package: HostPackage, fdt: str | None) -> Finding | None:
    """The refusal of `nxs compose --fdt` naming `fdt` where no file stands there on the machine, or the host's
    loader names no device tree (its `NAMES_FDT`); None where it stands, and for none."""
    if fdt is None:
        return None
    if not getattr(package.loader(), "NAMES_FDT", False):
        return Finding("", f"--fdt {fdt}: the {package.name} host's boot entry names no device tree")
    if not package.on_machine(fdt).is_file():
        return Finding("", f"--fdt {fdt}: no such file, and the boot entry names only a base DTB on disk",
                       [LIST_DTBS])

    return None


def entry_step(change: Change) -> owner.RootStep:
    """The root step that installs the host's own change of its boot entry (`entry_change`)."""
    return _root_step("host", change)


def lacked(change: Change) -> list[str]:
    """The wanted files of `change` the installed ones lack, by the machine's path."""
    return [path for path, wanted in change.wanted.items() if change.installed.get(path) != wanted]


def stands(package: HostPackage, fdt: str | None) -> bool:
    """Whether the machine's boot entry holds what a compose with `fdt` wants of it now: the change asked again
    lacks no file, or the loader makes none. False where the package refuses the change, whose line is the next
    compose's to say."""
    try:
        change = entry_change(package, fdt)
    except InfeasibleConfig:
        return False

    return change is None or not lacked(change)


def _capture_node(package: HostPackage, solved: HostSolved, stream: Stream, link: str) -> int:
    """The number of the capture node of `link`: the one the declaration pins in the link's row
    (`capture_node.row_name`), else the one the driver of the subdevice at the stream's address registers
    (`capture_node.find_capture`). Refused where neither stands."""
    row = capture_node.row_name(solved.port, None if solved.direct else link)
    if row in solved.staged:
        return int(solved.staged[row])
    bus = solved.connector.bus
    found = capture_node.find_capture(str(package.on_machine(bus)), int(stream.addr),
                                      str(package.on_machine(capture_node.VIDEO4LINUX)))
    if found is None:
        raise InfeasibleConfig(f"{solved.port}/{link}: no capture node stands under the subdevice at "
                               f"0x{int(stream.addr):02x} on {bus}: pin it in the host's row {row}")

    return found


def _refuse_closed_bus(package: HostPackage, solved: HostSolved) -> None:
    """Refuse the port where this process cannot open its connector's bus on the machine."""
    bus = solved.connector.bus
    if not os.access(package.on_machine(bus), os.R_OK | os.W_OK):
        raise InfeasibleConfig(f"{solved.port}: {bus} does not open for {privileged.operator()}",
                               alternatives=[REPAIR])


def _refuse_other_system_package(package: HostPackage) -> None:
    """Refuse the machine where its system package, the camera kernel package, is not the one this tool
    installs for its release, and where the package's build of the kernel does not run (`_kernel`). Where a
    newer build kept from the tool's release page waits to be installed, the refusal is the line the install
    says of it (`system.waiting`)."""
    spec = package.system_package()
    if spec is not None and not system_package.current(spec, package.release(), tool_version()):
        fact = (system_package.waiting(spec, package.release(), tool_version())
                or f"no camera kernel package for {platform.release()}")
        raise InfeasibleConfig(fact, alternatives=[KERNEL_PACKAGE])
    if (running := _kernel(package)) is not None:
        raise InfeasibleConfig(running.fact, alternatives=list(running.alternatives))


def _kernel(package: HostPackage) -> Finding | None:
    """The kernel the machine runs where it is not the build the system package put in place, with its step,
    as the package's module names it (`kernel(package)`); None where it names none."""
    stated = getattr(package.module("programs"), "kernel", None)

    return stated(package) if stated is not None else None


def judged(package: HostPackage, change: Change) -> dict[str, bool | None]:
    """Whether the running boot took each file `change` wants (`took`), by its path, for a caller that asks the
    reboot where one waits. A file that waits stands as wanted, so one no record of the tool saw land is recorded as
    landed in this boot: the next boot reads that record, not the file's time, which another writer of the file, as
    of U-Boot's environment, may move in every boot."""
    verdicts = {path: took(package, change, path) for path in change.wanted}
    for path in (path for path, taken in verdicts.items() if taken is False):
        if not _landed(path, change.wanted[path]):
            store.boot_file_written(path, change.wanted[path], store.LANDED)

    return verdicts


def took(package: HostPackage, change: Change, path: str) -> bool | None:
    """Whether the running boot took the wanted file at `path` of `change` (`_took`), dated by each file the
    loader writes it into (`stamps`), as both copies of an environment whose writer writes one."""
    stamps = getattr(package.loader(), "stamps", lambda key: (key,))(path)
    return _took(package, path, change.installed.get(path), change.wanted[path], stamps)


def waits(package: HostPackage, path: str) -> bool:
    """Whether the file that stands at `path` waits for the next boot: the running boot did not take it (`_took`)."""
    data = store.file_bytes(package.on_machine(path))

    return _took(package, path, data, data) is False


def _took(package: HostPackage, path: str, installed: bytes | None, wanted: bytes,
          stamps: tuple = ()) -> bool | None:
    """Whether the running boot took `wanted` at `path`, where `installed` stands (`boot.took`), by the tool's
    record of the boot that staged it or saw it land, the boot's id and start, the time of the last written of
    `stamps` on the machine, else of `path`, and the present."""
    recorded = store.boot_file_boot(path, installed) if installed is not None else None
    written = host_boot.Written(recorded[0], hashlib.sha256(installed).hexdigest(), recorded[1]) if recorded else None
    laid = [package.on_machine(stamp) for stamp in stamps or (path,)]
    modified = max((stamp.stat().st_mtime for stamp in laid if stamp.exists()), default=None)
    return host_boot.took(installed, wanted, written,
                          host_boot.Boot(store.boot_id(), store.boot_started(), modified, time.time()))
