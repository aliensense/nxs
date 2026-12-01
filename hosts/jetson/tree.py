# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What the booted device tree states of a camera port's capture: a bus's adapter, the enabled
`tegra-camera-platform` modules and the capture id each of the port's channels takes, read through
/sys/bus/i2c/devices/i2c-N/of_node. Each reader takes its paths, so a program reads a machine's tree under
its root (`HostPackage.on_machine`)."""

from __future__ import annotations

import os
import re
from typing import Collection, List, Optional, Tuple

from nxs.host.capture_node import bus_index

SYSFS_I2C = "/sys/bus/i2c/devices"
DT_MODULES = "/proc/device-tree/tegra-camera-platform/modules"
DT_BASE = "/sys/firmware/devicetree/base"


def _read(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as fh:
            return fh.read().rstrip(b"\0").decode()
    except (OSError, UnicodeDecodeError):
        return None


def _u32(path: str) -> Optional[int]:
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    return int.from_bytes(raw[:4], "big") if len(raw) >= 4 else None


def platform_modules(modules: str = DT_MODULES) -> List[Tuple[str, str, str]]:
    """The enabled `tegra-camera-platform` modules of the booted tree in
    module order: each one's sensor node path under the tree's base, its
    devname (`<driver> <bus>-<addr>`, the name its subdevice registers
    under) and its badge. [] when the tree lists none."""
    try:
        names = sorted((n for n in os.listdir(modules) if re.fullmatch(r"module\d+", n)),
                       key=lambda n: int(n[6:]))
    except OSError:
        return []
    found = []
    for name in names:
        mdir = os.path.join(modules, name)
        if (_read(os.path.join(mdir, "status")) or "okay") != "okay":
            continue
        sysfs = _read(os.path.join(mdir, "drivernode0", "sysfs-device-tree")) or ""
        found.append((sysfs.split("devicetree/base/", 1)[-1],
                      _read(os.path.join(mdir, "drivernode0", "devname")) or "",
                      _read(os.path.join(mdir, "badge")) or ""))
    return found


def capture_ids(bus: str, sysfs_i2c: str = SYSFS_I2C,
                modules: str = DT_MODULES,
                dt_base: str = DT_BASE,
                among: Optional[Collection[str]] = None) -> dict:
    """The capture ids the booted tree gives a port's links, {vc: id}: a channel's
    id is its sensor node's rank among the enabled `tegra-camera-platform`
    modules, or among those whose node path `among` names (the ones the
    capture stack numbers). Empty when the tree is silent."""
    index = bus_index(bus)
    if index is None:
        return {}
    nodes_by_vc = _sensor_nodes(os.path.join(sysfs_i2c, f"i2c-{index}", "of_node"))
    if not nodes_by_vc:
        return {}
    order = [path for path, _devname, _badge in platform_modules(modules)
             if among is None or path in among]
    return {vc: order.index(path) for vc, path in nodes_by_vc.items() if path in order}


def _sensor_nodes(node: str) -> dict:
    """The tree path of each sensor node under a bus's `of_node`, by the virtual channel its endpoint names,
    {vc: path}; empty where the bus's node does not read."""
    try:
        real = os.path.realpath(node)
        children = sorted(os.listdir(node))
    except OSError:
        return {}
    tail = real.split("devicetree/base/", 1)[-1]
    nodes_by_vc = {}
    for child in children:
        vc = _u32(os.path.join(node, child, "ports", "port@0", "endpoint", "vc-id"))
        if vc is not None:
            nodes_by_vc[vc] = f"{tail}/{child}"
    return nodes_by_vc
