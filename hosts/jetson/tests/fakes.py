# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson on a fake machine (`nxs.tests.hosts.fakes`): what its package reads of the board before a
bring-up (`lay`), its boot files before a compose (`lay_boot`), what a fresh host holds for booting its camera
buses (`lay_fresh`), the booted kernel's view of a port's overlay (`booted`) and the kernel command line its boot
loader hands the kernel (`cmdline`). The booted view holds the device-tree module nodes, the camera bus's nodes
under its `of_node`, a subdevice for each module whose node a stream rides, and the capture service's count of
them. It names the paths it laid, which the next boot takes away."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from conformance.tests import booted as view
from conformance.tests.booted import DT_BASE, DT_PREFIX, Node
from conformance.tests.machine import script
from hosts.jetson import boot, tree, tuning

#: The capture service's run, as systemd keeps it on a Jetson, and the invocation it names.
INVOCATION = Path("run") / "systemd" / "units" / "invocation:nvargus-daemon.service"
INVOCATION_ID = "0123456789abcdef0123456789abcdef"
#: What the Jetson's capture stack answers a capture of a camera index it has none of: the count it holds.
NO_CAMERA = "Invalid camera device specified 255 specified, 0 max index"
#: The Jetson's boot entry before a compose: the operator's own label alone.
STOCK = ("TIMEOUT 30\nDEFAULT primary\n\nMENU TITLE L4T boot options\n\nLABEL primary\n"
         "      MENU LABEL primary kernel\n      LINUX /boot/Image\n      FDT /boot/dtb/kernel_tegra234-test.dtb\n"
         "      INITRD /boot/initrd\n      APPEND ${cbootargs} root=PARTUUID=abc rw\n")
EXTLINUX = boot.EXTLINUX
#: The base tree the operator's own label names, which the board holds.
STOCK_FDT = "/boot/dtb/kernel_tegra234-test.dtb"
#: The camera kernel package's mux overlay, which boots the camera connectors' buses.
MUX = "/boot/camera-dtbos/tegra234-p3767-camera-p3768-aliensense_general-mux-ch-overlay.dtbo"
#: A Jetson base tree's label of its module node N, the node `module<N>` of `tegra-camera-platform`.
_MODULE_LABEL = re.compile(r"&sensor_module(\d+)")
_MODULE_NODE = re.compile(r"module(\d+)")


def stands_in() -> tuple:
    """The tool's functions `stand_in` replaces, each a module and a name: the fetch of a vendor's override and the
    run of the capture daemon that writes a tuning."""
    return (tuning, "fetch"), (tuning, "_stopped")


def stand_in(root: Path) -> None:
    """The two in this process: a run fetches nothing, and has no daemon to write a mode's set. The rest of a port's
    tuning is the tool's: which table it is built for, where it lies and when it is current."""
    tuning.fetch = lambda url, sha256, say: root / f"{sha256}.isp"
    tuning._stopped = lambda *args: b"nito"


def lay(root: Path, package, tools: Path) -> None:
    """The board's release file at the package's first release, the capture stack's answer to a capture of no
    camera in `tools`, the capture service's run, laid long enough ago that it serves settled, with a journal that
    names no refused file, and the settings directory, which the install makes and a port's tuning goes into."""
    release = sorted(package.system_package().releases)[0]
    major, revision = release.split(".", 1)
    laid = package.on_machine(package.spec.release["file"])
    laid.parent.mkdir(parents=True, exist_ok=True)
    laid.write_text(f"# R{major} (release), REVISION: {revision}, GCID: 0, BOARD: generic, EABI: aarch64, DATE: 0\n")
    script(tools / "gst-launch-1.0", f"#!/bin/sh\necho '{NO_CAMERA}' >&2\nexit 1\n")
    script(tools / "journalctl", "#!/bin/sh\nexit 0\n")
    package.on_machine(tuning.SETTINGS).mkdir(parents=True, exist_ok=True)
    link = root / INVOCATION
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(INVOCATION_ID)
    os.utime(link, (0, 0), follow_symlinks=False)


def pinned_ns(keys: Dict[str, str]) -> Optional[int]:
    """The frame duration a session on the record of `keys` pins, its `frame_ns` (`pinned_frame` in
    `CaptureRequest.cpp`), which the capture stack writes into the head."""
    return int(keys["frame_ns"]) if "frame_ns" in keys else None


def lay_boot(root: Path, package, tools: Path) -> None:
    """The boot entry as it stands before a compose, the operator's label alone, and the base tree it names."""
    del root, tools
    _file(package.on_machine(EXTLINUX), STOCK.encode())
    _file(package.on_machine(STOCK_FDT), b"dtb")


def lay_fresh(package) -> None:
    """The camera kernel package's mux overlay in the boot directory, which a fresh host boots its camera buses
    with."""
    _file(package.on_machine(MUX), b"mux")


def cmdline(inside: Callable[[str], Path]) -> Optional[str]:
    """The kernel's command line the boot loader hands it from the machine's boot entry (`inside` lays a system
    path under the machine): the DEFAULT label's APPEND, its spacing folded; None where the entry holds none."""
    entry = inside(EXTLINUX)
    text = entry.read_text() if entry.is_file() else ""
    label = boot.default_label(text)
    block = next((b for b in ("\n" + text).split("\nLABEL ")[1:] if b.partition("\n")[0].strip() == label), "")
    words = next((line.split() for line in block.splitlines() if line.split()[:1] == ["APPEND"]), None)

    return " ".join(words[1:]) if words else None


def booted(root: Path, package, solved, sources: Dict[str, bytes]) -> List[Path]:
    """The booted Jetson's view of the port `solved` reads: each module node the overlays enable under the
    tree's `tegra-camera-platform`, the camera bus's nodes under its `of_node`, a registered subdevice of each
    module whose node a stream rides, and the capture service's count of those. The paths it laid."""
    overlays = [found for source in sources.values() for found in view.parse(source.decode())]
    on_bus = {child.name: (target, child) for target, body in overlays for child in body.children
              if child.child("ports") is not None and child.cell("reg") is not None}
    ridden = {int(stream.addr) for stream in solved.streams}
    laid_modules = root / tree.DT_MODULES.lstrip("/")
    registered, of_node = _laid_modules(root, laid_modules, _modules(overlays), on_bus, ridden)
    laid = [laid_modules.parent, root / "sys" / "class" / "video4linux"]
    if of_node is not None:
        laid += _laid_bus(root, package, solved, on_bus, of_node)
    view.subdevices(root, registered)
    named = {(entry / "name").read_text().strip() for entry in view.entries(root, "v4l-subdev")}
    _count(root / "bin", package.on_machine(tuning.SETTINGS),
           [badge for _path, devname, badge in tree.platform_modules(str(laid_modules)) if devname in named])
    return laid


def _modules(overlays: List[Tuple[str, Node]]) -> Dict[int, Node]:
    """The module nodes the overlays enable, by number: a target `&sensor_module<N>` and a node `module<N>`."""
    modules: Dict[int, Node] = {}
    for target, body in overlays:
        if _MODULE_LABEL.fullmatch(target):
            _merge(modules, int(_MODULE_LABEL.fullmatch(target).group(1)), body)
        for found in body.each():
            if _MODULE_NODE.fullmatch(found.name):
                _merge(modules, int(found.name[len("module"):]), found)
    return modules


def _laid_modules(root: Path, laid_modules: Path, modules: Dict[int, Node], on_bus: Dict[str, Tuple[str, Node]],
                  ridden: Set[int]) -> Tuple[List[str], Optional[Tuple[str, Path]]]:
    """Each module node laid under `laid_modules`: the device names of the modules whose bus node a stream
    rides, and the bus's target and `of_node` directory from the first module on the bus, None for none."""
    registered, of_node = [], None
    for number, module in sorted(modules.items()):
        view.write(module, laid_modules / f"module{number}")
        found = _on_bus(module, on_bus)
        if found is None:
            continue
        driver, path, (target, node) = found
        of_node = of_node or (target, root / DT_BASE / Path(path[len(DT_PREFIX):]).parent)
        if node.cell("reg") in ridden:
            registered.append(driver.text("devname"))
    return registered, of_node


def _on_bus(module: Node, on_bus: Dict[str, Tuple[str, Node]]) -> Optional[Tuple[Node, str, Tuple[str, Node]]]:
    """A module's driver node, the booted tree path it names and the bus node at that path, None where it names
    no node of the bus."""
    driver = module.child("drivernode0") or Node("drivernode0")
    path = driver.text("sysfs-device-tree")
    if not path.startswith(DT_PREFIX) or Path(path).name not in on_bus:
        return None
    return driver, path, on_bus[Path(path).name]


def _laid_bus(root: Path, package, solved, on_bus: Dict[str, Tuple[str, Node]],
              of_node: Tuple[str, Path]) -> List[Path]:
    """The camera bus's nodes of the overlay's target laid under the `of_node` directory, and the bus's
    `of_node` link to it: the paths it laid."""
    target, directory = of_node
    for _name, (on, node) in on_bus.items():
        if on == target:
            view.write(node, directory / node.name)
    index = tree.bus_index(str(package.on_machine(solved.connector.bus)))
    link = root / tree.SYSFS_I2C.lstrip("/") / f"i2c-{index}" / "of_node"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(directory)
    return [root / DT_BASE / directory.relative_to(root / DT_BASE).parts[0], link.parent]


def _merge(modules: Dict[int, Node], number: int, body: Node) -> None:
    held = modules.setdefault(number, Node(f"module{number}"))
    held.props.update(body.props)
    held.children += [child for child in body.children if held.child(child.name) is None]


def _count(tools: Path, settings: Path, badges: List[str]) -> None:
    """The capture service's count of its cameras, as the Argus source's refusal of an index past its last names it:
    one for each registered module, by its badge, whose tuning lies in `settings` when it is asked. The service adds
    no source for a module without one."""
    tuned = "".join(f"ls '{settings}/{badge}.'* > /dev/null 2>&1 && last=$((last + 1))\n" for badge in badges)
    script(tools / "gst-launch-1.0", f"#!/bin/sh\nlast=-1\n{tuned}echo \"Invalid camera device specified 255 "
                                     f"specified, $last max index\" >&2\nexit 1\n")


def _file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
