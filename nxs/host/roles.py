# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The role bodies every host shares. `setup` judges the boot, the system package's version and the access
to the buses, and writes no boot file: a boot-table change the installed files lack is its run's root step,
which the tool takes (`nxs.actions.session.root_step`), never nxsd. `boot` makes the change in its own
process as one privileged act. `up` runs after the links and writes each link's capture record at its
capture node, which a V4L2 session opens. `install` installs the system package and the system files as
one act. A host package's module lays its own bodies over these by role name.

A role answers 0, `nxs.owner.REBOOT` where the machine takes the change at its next boot, or a negative errno. A
package whose `boot` names no loader judges no boot and changes none: its boot files are laid in the
generation alone."""

from __future__ import annotations

import errno
import functools
import hashlib
import os
import platform
from types import ModuleType
from typing import TYPE_CHECKING, Mapping

from nxs import owner, store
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
#: The roles that take no root.
FORCED = (INSTALL,)
#: The roles that run on the root, in the owner's runner: `setup` before the links, `up` after them, and
#: `recover` on a consumer's error.
ON_ROOT = ("setup", "up", "recover")


def programs(package: HostPackage, solved: HostSolved, module: ModuleType | None, say) -> Mapping[str, Program]:
    """The programs of `package` for the port `solved` reads, by role name, with `module`'s laid over them:
    each role the package lists that takes a root. A module's body is bound to the package, the port and
    `say` as `setup` and `boot` are. A listed role with no body is refused."""
    bodies = {"setup": functools.partial(setup, package=package, solved=solved, say=say),
              "boot": functools.partial(boot, package=package, solved=solved, say=say),
              "up": functools.partial(up, package=package, solved=solved, say=say),
              "view": functools.partial(view.view, package=package, solved=solved)}
    bodies.update({role: functools.partial(getattr(module, role), package=package, solved=solved, say=say)
                   for role in package.program_names() if hasattr(module, role)})
    listed = [role for role in package.program_names() if role not in FORCED]
    for role in listed:
        if role not in bodies:
            raise HostPackageError(f"{package.directory / 'programs.py'}: states no body for the role {role}")
    return {role: bodies[role] for role in listed}


def setup(run, package, solved, say) -> int:
    """Judge the port's boot, the system package's version and the access to the buses: 0, `REBOOT` or a
    refusal. It writes no boot file. Where the machine holds any of the wanted files and an installed one
    differs from the wanted one, or none stands at its path, the change is the run's root step (`_root_step`),
    which the tool takes at its terminal or through `sudo -n`, and each entry it leaves out is said. Where they
    stand, the running boot judges them (`took`). A machine that holds none of them boots through no entry the
    loader reads, and its boot cannot be judged."""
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
    judged = [took(package, change, path) for path in change.wanted]
    if False in judged:
        return owner.REBOOT
    if None in judged:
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
    for path in changed:
        store.boot_file_written(path, change.wanted[path])
    for line in ("boot table installed", *change.lines):
        say(f"{solved.port}: {line}")
    return owner.REBOOT


def up(run, package, solved, say) -> int:
    """Lay the port's graph image, then write each stream's link's capture record at its capture node
    (`_capture_node`): 0. A link with no capture node is refused in one line that names the row pinning it."""
    del run, say
    record.lay(solved)
    for stream in solved.streams:
        link = solved.links.get(stream.index)
        if link is not None:
            node = _capture_node(package, solved, stream, link)
            record.write(package, solved, link, node, node=f"/dev/{capture_node.CAPTURE}{node}",
                         pattern=solved.patterns.get(stream.index), **solved.paced.get(stream.index, {}))

    return 0


def install(run, package, say, source=None) -> int:
    """Install the system package from `source`, else its release page, and the system files as one act: 0,
    `REBOOT` or `-EPERM` with the staged command said. The kernel the package left running, where its module
    names one (`_kernel`), is said with its step, and answers `REBOOT`. InstallError where the system package refuses
    (`_wanted`) or its install does."""
    del run
    spec = package.system_package()
    took = spec and system_package.install(spec, *_wanted(package, spec), source, say)
    act = system.act(package, privileged.operator())
    if not privileged.apply(privileged.merge(*_acts(took), act), say).done:
        return -errno.EPERM
    for line in took.line.splitlines() if _acts(took) else ():
        say(line)
    if (running := _kernel(package)) is not None:
        say(running)
    return owner.REBOOT if (took and took.restart) or running is not None else 0


def _wanted(package: HostPackage, spec: system_package.SystemPackage) -> tuple:
    """`(release, version)`: the machine's release and this tool's, the two the system package `spec` is built
    for. InstallError where the release does not read, and where this nxs is a source tree, which no release
    page serves."""
    name = spec.repository.split("/", 1)[1]
    release = package.release()
    if release is None:
        raise InstallError(f"{package.name}: its release does not read, and {name} is built per release",
                           f"https://github.com/{spec.repository}/releases")
    if tool_base_version() is None:
        raise InstallError(f"this nxs is a source tree, and {name} is built for a release of nxs",
                           f"sudo apt install ./{name}_{release}_<arch>.deb")

    return release, tool_version()


def _acts(took) -> tuple:
    """The act the system package's install made, none where it stays or none is stated."""
    return (took.act,) if took and took.act is not None else ()


def _root_step(port: str, change: Change) -> owner.RootStep:
    """The root step that installs `change`: its act staged (`privileged.stage`), its line naming each wanted
    file the installed ones lack (`lacked`). Each is recorded as this boot's write (`store.boot_file_written`):
    the record names the wanted bytes, so it judges the file only once the act has landed them."""
    script = privileged.stage(change.act) / privileged.SCRIPT
    files = lacked(change)
    for path in files:
        store.boot_file_written(path, change.wanted[path])
    line = f"{port}: {', '.join(files)} {'holds' if len(files) == 1 else 'hold'} {ANOTHER_TABLE}"

    return owner.RootStep(line, ("sh", str(script)), change.act.name)


def boot_change(package: HostPackage, solved: HostSolved) -> Change | None:
    """The boot-table change of the port `solved` reads, as `package`'s loader makes it for the generation's
    declared ports (`HostSolved.declared`) from the boot files of the port and of each one beside it, so the
    step of each port installs the same entry; None where the package names no loader."""
    loader = package.loader()
    if loader is None:
        return None
    files = {name: data for each in (*solved.beside, solved) for name, data in package.files(each).items()}

    return loader.change(solved.port, files, solved.declared)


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
    installs for its release, and where the package's build of the kernel does not run (`_kernel`)."""
    spec = package.system_package()
    if spec is not None and not system_package.current(spec, package.release(), tool_version()):
        raise InfeasibleConfig(f"no camera kernel package for {platform.release()}", alternatives=[KERNEL_PACKAGE])
    if (running := _kernel(package)) is not None:
        raise InfeasibleConfig(running.fact, alternatives=list(running.alternatives))


def _kernel(package: HostPackage) -> Finding | None:
    """The kernel the machine runs where it is not the build the system package put in place, with its step,
    as the package's module names it (`kernel(package)`); None where it names none."""
    stated = getattr(package.module("programs"), "kernel", None)

    return stated(package) if stated is not None else None


def took(package: HostPackage, change: Change, path: str) -> bool | None:
    """Whether the running boot took the wanted file at `path` (`boot.took`), by the tool's record of its
    write, the boot's id and start, and the file's time on the machine."""
    installed = change.installed.get(path)
    boot_id = store.boot_file_boot(path, installed) if installed is not None else None
    written = host_boot.Written(boot_id, hashlib.sha256(installed).hexdigest()) if boot_id is not None else None
    stamp = package.on_machine(path)
    modified = stamp.stat().st_mtime if stamp.exists() else None
    return host_boot.took(installed, change.wanted[path], written,
                          host_boot.Boot(store.boot_id(), store.boot_started(), modified))
