# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix on a fake machine (`nxs.tests.hosts.fakes`): what its package reads of the board before a bring-up
(`lay`), its boot files before a compose (`lay_boot`) and the booted kernel's view of a port's overlay
(`booted`). A fresh host holds nothing more to boot its camera buses, since the package carries its bus overlay,
and no file of the machine holds the command line U-Boot hands the kernel. The booted view holds the bound
drivers of the nodes whose overlay declares their modes, the bus's probe, the media graph the receiver's drivers
register and a capture node for each raw channel the overlay enables. It names the paths it laid, which the next
boot takes away."""

from __future__ import annotations

import json
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Dict, List, Tuple

from conformance.tests import booted as view
from conformance.tests.booted import Node
from conformance.tests.machine import script
from hosts.modalix import pipeline
from nxs.tests.test_host_sima_tuning import _install

#: The Modalix's boot slots, and the carrier's own camera overlay U-Boot boots before a compose.
SLOTS = ("/boot/boot-0", "/boot/boot-1")
CARRIER = "modalix-carrier-som.dtbo"
UBOOT_ENV = "/boot/uboot.env"
#: U-Boot's `fw_setenv NAME VALUE`, saving the one variable in the plain layout: a CRC32, then its strings.
FW_SETENV = """#!{python}
import struct, sys, zlib
body = f"{{sys.argv[1]}}={{sys.argv[2]}}".encode() + b"\\0\\0"
open("{env}", "wb").write(struct.pack("<I", zlib.crc32(body)) + body)
"""
#: The Modalix base tree's labels of a CSI port's receiver, its DMA bridge and a raw capture node
#: of its video driver, `raw<csi><vc>in`.
_RECEIVER_LABEL = re.compile(r"&csi(\d+)")
_BRIDGE_LABEL = re.compile(r"&v4l2vdma(\d+)")
_RAW_LABEL = re.compile(r"&raw(\d)(\d)in")
_ROUTE_NODE = re.compile(r"nxs-\w+-route")
#: The camera mux branch a Modalix port's nodes sit on, by its path in the base tree.
_BRANCH = re.compile(r"&\{/nxs-cam-i2cmux/i2c@\d+\}")
#: The media graph a Modalix machine's `media-ctl` answers from, beside its device.
MEDIA = Path("dev") / "media0"
MEDIA_GRAPH = Path("run") / "media0.json"
#: `media-ctl` on a fixture machine: `-e` names an entity's device node, `-R` takes a route, `-V` keeps a pad's
#: format and `--get-v4l2` reads it back.
MEDIA_CTL = """#!{python}
import json, sys
graph = json.load(open("{graph}"))
args = sys.argv[1:]
while args and args[0] == "-d":
    args = args[2:]
op, arg = args[0], args[1]
if op == "-e":
    if arg not in graph["entities"]:
        sys.exit(f"Entity '{{arg}}' not found")
    print(graph["entities"][arg])
elif op == "-V":
    pad, _sep, fmt = arg.partition(" [")
    graph["pads"][pad.split("/")[0]] = "[" + fmt
    json.dump(graph, open("{graph}", "w"))
elif op == "--get-v4l2":
    print(graph["pads"].get(arg, ""))
"""


def lay(root: Path, package, tools: Path) -> None:
    """The board's system package status at the package's first release, and SiMa's libcamera files its colour
    links' 3A needs."""
    del tools
    release = sorted(package.system_package().releases)[0]
    laid = package.on_machine(package.spec.release["file"])
    laid.parent.mkdir(parents=True, exist_ok=True)
    laid.write_text(f"Package: simaai-palette-modalix\nStatus: install ok installed\nVersion: {release}\n")
    _install(root)


def lay_boot(root: Path, package, tools: Path) -> None:
    """The boot slots, U-Boot's environment naming the carrier's own camera overlay alone, and its
    `fw_setenv` in `tools`."""
    del root
    for slot in SLOTS:
        package.on_machine(slot).mkdir(parents=True)
    env = package.on_machine(UBOOT_ENV)
    env.parent.mkdir(parents=True, exist_ok=True)
    env.write_bytes(uboot_env(CARRIER))
    script(tools / "fw_setenv", FW_SETENV.format(python=sys.executable, env=env))


def uboot_env(dtbos: str) -> bytes:
    """U-Boot's environment naming `dtbos` alone, in the plain layout."""
    body = f"dtbos={dtbos}".encode() + b"\0\0"
    return struct.pack("<I", zlib.crc32(body)) + body


def booted(root: Path, package, solved, sources: Dict[str, bytes]) -> List[Path]:
    """The booted Modalix's view of the port `solved` reads: each camera node of the port's mux branch whose
    overlay declares its modes bound to its driver, the bus's probe, the media graph of the receiver, the DMA
    bridge, the routing node and each camera node, a subdevice of each, and a capture node of each raw
    channel the overlay enables. The paths it laid."""
    overlays = [found for source in sources.values() for found in view.parse(source.decode())]
    adapter = pipeline.adapter(package, solved.connector.bus)
    entities, raw = [], []
    for target, body in overlays:
        named, channels = _labelled(target)
        entities += named + [found.name for found in body.each() if _ROUTE_NODE.fullmatch(found.name)]
        entities += _branch_clients(root, adapter, target, body)
        raw += channels
    probe = root / "sys" / "bus" / "i2c" / "drivers_probe"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text("")
    nodes = view.subdevices(root, entities)
    _raw_captures(root, raw)
    graph = _media_graph(root, entities, nodes)
    script(root / "bin" / "media-ctl", MEDIA_CTL.format(python=sys.executable, graph=graph))
    script(root / "bin" / "v4l2-ctl", "#!/bin/sh\nexit 0\n")
    return [root / "sys" / "bus" / "i2c", root / "sys" / "class" / "video4linux", graph, root / MEDIA]


def _labelled(target: str) -> Tuple[List[str], List[str]]:
    """The media entities and the raw capture channels a Modalix overlay's target label names: a CSI port's
    receiver, its DMA bridge or a raw capture node of its video driver."""
    if _RECEIVER_LABEL.fullmatch(target):
        return [f"csidev-{pipeline.CSI_UNITS[int(_RECEIVER_LABEL.fullmatch(target).group(1))]}.csi"], []
    if _BRIDGE_LABEL.fullmatch(target):
        return [f"vdma.{_BRIDGE_LABEL.fullmatch(target).group(1)}"], []
    if _RAW_LABEL.fullmatch(target):
        return [], ["raw-capture.{}.{}".format(*_RAW_LABEL.fullmatch(target).groups())]
    return [], []


def _branch_clients(root: Path, adapter: str, target: str, body: Node) -> List[str]:
    """The media entity of each camera node on the port's mux branch, each bound to its driver where its overlay
    declares its modes; none for another target."""
    if not _BRANCH.fullmatch(target):
        return []
    entities = []
    for node in body.children:
        client = f"{adapter}-{node.cell('reg'):04x}"
        entities.append(f"nxs-csi2 {client}")
        if "aliensense,modes" in node.props:
            (root / "sys" / "bus" / "i2c" / "devices" / client / "driver").mkdir(parents=True, exist_ok=True)
    return entities


def _raw_captures(root: Path, raw: List[str]) -> None:
    """A capture node registered under each of `raw`, numbered after the ones registered before."""
    for k, name in enumerate(raw, len(view.entries(root, "video"))):
        entry = root / "sys" / "class" / "video4linux" / f"video{k}"
        entry.mkdir(parents=True, exist_ok=True)
        (entry / "name").write_text(name + "\n")


def _media_graph(root: Path, entities: List[str], nodes: List[str]) -> Path:
    """The media device and the graph `media-ctl` answers from, each of `entities` at its device node among
    `nodes`: the graph's path."""
    # One media device holds every port's receiver, as the booted tree's capture chains share it.
    graph = root / MEDIA_GRAPH
    held = json.loads(graph.read_text()) if graph.is_file() else {"entities": {}, "pads": {}}
    held["entities"].update(zip(entities, nodes))
    graph.parent.mkdir(parents=True, exist_ok=True)
    graph.write_text(json.dumps(held))
    (root / MEDIA).write_text("")
    return graph
