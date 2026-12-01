# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's media pipeline for a port, which its `up` sets once each stream's node is bound: the routing
node routes the port's streams, each stream's node takes its stream's format, and each stream's virtual
channel takes the format the nodes run on the receiver's pixel interface, the DMA bridge's channel and the
capture node. The receiver runs in camera mode, its pixel interfaces following each camera's line and frame.
A stream's format is its place's settled mode as a row of the port's capture table (`HostSolved.mode`)."""

from __future__ import annotations

import glob
import os
import re
import subprocess
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from nxs import store
from nxs.host import record
from nxs.host.capture_node import MONO, VIDEO4LINUX, format_text, media_code
from nxs.host.streams import Form

from . import numbering, sima_frames, sima_memory, sima_tuning
from .sima_overlay import ROUTE_OUTPUT, monochrome, routed

if TYPE_CHECKING:
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved
    from nxs.host.streams import Stream

#: A CSI port's receiver by its pod address in the base tree: the receiver's entity is
#: `csidev-<address>.csi`, and the port's DMA bridge is `vdma.<port>`. Pixel interface k of the receiver
#: takes virtual channel k on sink pad 2k, and the bridge's channel k takes it on pad k, stream k.
CSI_UNITS = {0: "40c0000", 1: "40c3000", 2: "40c6000", 3: "40c9000"}
#: A Bayer phase and depth's V4L2 pixel format, the capture node's name for it, and a monochrome door's.
FOURCC = {("rggb", 8): "RGGB", ("bggr", 8): "BA81", ("gbrg", 8): "GBRG", ("grbg", 8): "GRBG",
          ("rggb", 10): "RG10", ("bggr", 10): "BG10", ("gbrg", 10): "GB10", ("grbg", 10): "BA10",
          ("rggb", 12): "RG12", ("bggr", 12): "BG12", ("gbrg", 12): "GB12", ("grbg", 12): "BA12",
          (MONO, 8): "GREY", (MONO, 10): "Y10 ", (MONO, 12): "Y12 "}
#: A pad's format as media-ctl prints it: a Bayer code, or a monochrome door's.
_PAD_FORMAT = re.compile(r"fmt:(?:S([A-Z]{4})|Y)(\d+)_1X\d+/(\d+)x(\d+)")

#: One format a node runs: its Bayer phase (`MONO` for a monochrome door's), its depth, width and height.
Run = Tuple[str, int, int, int]


def apply(package: HostPackage, solved: HostSolved, run=subprocess) -> List[str]:
    """The media pipeline of the port `solved` reads, for each stream a camera link rides at its mode's row of
    the port's capture table, then each colour link's tuning file (`_tunings`). The lines to say; a
    RuntimeError names what the pipeline lacks, and SiMa's file the hosted 3A needs where a colour link
    rides, before any command runs."""
    port, csi = solved.port, int(solved.connector.boot["csi"])
    streams = _moded(solved)
    colour = any(not monochrome(stream) for stream, _row in streams.values())
    why = sima_tuning.refusal(str(package.on_machine("/"))) if colour else None
    if why is not None:
        raise RuntimeError(why)
    tools = _Tools(run)
    receiver = _receiver(csi)
    media, node = tools.media_device(package, receiver)
    entities = {name: tools.door(media, receiver, name, _client(package, solved, stream))
                for name, (stream, _row) in sorted(streams.items())}
    video4linux = str(package.on_machine(VIDEO4LINUX))
    ids = _capture_channels(csi, streams, numbering.capture_ids(video4linux, csi))
    tools.ctl(media, "-R", f'"nxs-{port}-route" ['
              + ", ".join(f"{stream.index}/0 -> {ROUTE_OUTPUT}/{stream.vc} [1]"
                          for _name, (stream, _row) in sorted(streams.items())) + "]")
    runs = tools.door_formats(media, streams, entities)
    _phase, depth, width, height = _receiver_run(runs, int(solved.connector.rows.get("formats", 1)))
    _capture_formats(runs)
    # The booted tree's capture nodes are every channel the host's ports carry.
    why = sima_memory.refusal(str(package.on_machine("/")), len(numbering.capture_nodes(video4linux)), width, height,
                              depth)
    if why is not None:
        raise RuntimeError(why)
    tools.channel_formats(media, csi, streams, runs, ids)
    # The control holds over the receiver's streams until a reboot, so the pipeline sets camera mode whatever
    # ran before it.
    tools.checked(["v4l2-ctl", "-d", node, "-c", "ipi_controller_mode=0"])
    _tunings(package, solved, streams, ids)

    return [f"{port}: {_taken(csi, streams, runs)}", f"{port}: the receiver runs in camera mode"]


def _tunings(package: HostPackage, solved: HostSolved, streams: Dict[str, Tuple[Stream, object]],
             ids: Dict[int, int]) -> None:
    """Each colour link's tuning file, written into the tuning directory under its capture node's name from
    SiMa's installed file with the sensor's black level at the mode's depth (`sima_tuning`); a monochrome
    link's node keeps none."""
    directory = sima_frames.tuning_dir()
    source = None
    for name, (stream, row) in sorted(streams.items()):
        target = directory / sima_frames.tuning_name(ids[stream.vc])
        if monochrome(stream):
            target.unlink(missing_ok=True)
            continue
        source = source if source is not None else package.on_machine(sima_tuning.SIMA_TUNING).read_text()
        level = record.black_level(solved, stream.index, int(row.bit_depth))
        try:
            text = sima_tuning.tuning_text(source, level, solved.port, name)
        except ValueError as exc:
            raise RuntimeError(f"link {name}'s tuning file: {exc}") from exc
        store.write_store_file(target, text)


def adapter(package: HostPackage, bus: str) -> int:
    """The I2C adapter number the port's bus alias names on the machine; -1 where it names none, so no
    client of it binds."""
    found = re.search(r"i2c-(\d+)$", os.path.realpath(package.on_machine(bus)))

    return int(found.group(1)) if found else -1


class _Tools:
    """The V4L2 tools the pipeline runs, through `run`."""

    def __init__(self, run) -> None:
        self._run = run

    def media_device(self, package: HostPackage, receiver: str) -> Tuple[str, str]:
        """The media device whose graph holds the receiver, and the receiver's sub-device node."""
        for media in sorted(glob.glob(os.path.join(package.on_machine("/dev"), "media*"))):
            node = self.entity(media, receiver)
            if node is not None:
                return media, node
        raise RuntimeError(f"no media graph holds {receiver} with its device node: the port's "
                           f"capture chain has not bound whole\n"
                           f"  - sudo dmesg | grep -i -e csi -e vdma -e nxs-hub-route")

    def door(self, media: str, receiver: str, link: str, client: Tuple[str, str]) -> str:
        """A link's bound node, the I2C client and what it is, in the receiver's media graph."""
        entity = f"nxs-csi2 {client[0]}"
        if self.entity(media, entity) is None:
            raise RuntimeError(f"link {link}'s {client[1]} {entity} is not in {receiver}'s media "
                               f"graph\n  - sudo dmesg | grep -e nxs-csi2 -e nxs-hub-route")
        return entity

    def door_formats(self, media: str, streams: Dict[str, Tuple[Stream, object]],
                     entities: Dict[str, str]) -> Dict[str, Run]:
        """Each link's node set to its stream's row, then the format each runs, as its pad reads back."""
        for name, entity in entities.items():
            stream, row = streams[name]
            declared = (MONO if monochrome(stream) else row.pixel_phase, row.bit_depth, row.width, row.height)
            self.ctl(media, "-V", f'"{entity}":0 [fmt:{format_text(declared)} field:none]')

        return {name: self.pad_format(media, f'"{entity}":0') for name, entity in entities.items()}

    def channel_formats(self, media: str, csi: int, streams: Dict[str, Tuple[Stream, object]],
                        runs: Dict[str, Run], ids: Dict[int, int]) -> None:
        """Each stream's virtual channel at the format its node runs: the receiver's pixel interface, the DMA
        bridge's channel and the capture node, in the channels' order."""
        receiver, bridge = _receiver(csi), f"vdma.{csi}"
        # The camera kernel package's video driver writes a capture node's format to its own channel of the
        # DMA bridge and its own pixel interface, so a monochrome door's code and a colour door's stay apart
        # in any order.
        for vc, name in sorted((stream.vc, name) for name, (stream, _row) in streams.items()):
            _phase, _depth, width, height = runs[name]
            pad_format = f"[fmt:{format_text(runs[name])} field:none]"
            self.ctl(media, "-V", f'"{receiver}":{2 * vc}/0 {pad_format}')
            self.ctl(media, "-V", f'"{bridge}":{vc}/{vc} {pad_format}')
            self.checked(["v4l2-ctl", "-d", f"/dev/video{ids[vc]}", f"--set-fmt-video=width={width},"
                          f"height={height},pixelformat={FOURCC[runs[name][:2]]}"])

    def pad_format(self, media: str, pad: str) -> Run:
        """A pad's raw format: its Bayer phase, `MONO` for a monochrome door's, then its depth, width and
        height."""
        out = self.ctl(media, "--get-v4l2", pad)
        match = _PAD_FORMAT.search(out)
        if not match:
            raise RuntimeError(f"{pad} reports no raw format: {out.strip() or 'nothing'}")
        phase = match.group(1).lower() if match.group(1) else MONO
        return phase, int(match.group(2)), int(match.group(3)), int(match.group(4))

    def entity(self, media: str, name: str) -> Optional[str]:
        """The device node of an entity of the media graph, None when the graph has no such entity."""
        lines = self.ctl(media, "-e", name).strip().splitlines()
        return lines[0] if lines and lines[0].startswith("/dev/") else None

    def ctl(self, media: str, *args: str) -> str:
        return self.checked(["media-ctl", "-d", media, *args])

    def checked(self, argv: List[str]) -> str:
        """A V4L2 tool's output; a RuntimeError names its failure."""
        try:
            proc = self._run.run(argv, capture_output=True, text=True)
        except OSError as exc:
            raise RuntimeError(f"{argv[0]} does not run ({exc.strerror or exc})\n"
                               f"  - sudo apt install v4l-utils") from exc
        if proc.returncode != 0:
            why = (proc.stderr or "").strip() or (proc.stdout or "").strip() or f"exit {proc.returncode}"
            raise RuntimeError(f"{' '.join(argv)}: {why.splitlines()[-1]}")
        return proc.stdout or ""


def _moded(solved: HostSolved) -> Dict[str, Tuple[Stream, object]]:
    """The streams of the port a camera link rides, by link, each with its mode's row of the port's table;
    a RuntimeError names a link that runs no mode or a mode without a row."""
    moded = {}
    for stream in routed(solved.port, solved.streams):
        name, placed = solved.links.get(stream.index), solved.placed.get(stream.index, {})
        if name is None:
            continue
        if not placed.get("mode"):
            raise RuntimeError(f"link {name} runs no mode")
        found = solved.mode(stream.index)
        if found is None:
            raise RuntimeError(f"link {name}: the port's mode table carries no row for {placed['mode']}")
        moded[name] = (stream, found[1])

    return moded


def _client(package: HostPackage, solved: HostSolved, stream: Stream) -> Tuple[str, str]:
    """The I2C client of the node of `stream` on the port's adapter, and what it is."""
    what = "camera door" if stream.form == Form.DOOR else "passive node"
    return f"{adapter(package, solved.connector.bus)}-{int(stream.addr):04x}", what


def _capture_channels(csi: int, streams: Dict[str, Tuple[Stream, object]], ids: Dict[int, int]) -> Dict[int, int]:
    """The capture node of each virtual channel of CSI port `csi` (`numbering.capture_ids`); a RuntimeError
    names a stream's channel without one."""
    for name, (stream, _row) in sorted(streams.items()):
        if stream.vc not in ids:
            raise RuntimeError(f"virtual channel {stream.vc} of link {name} has no capture node "
                               f"raw-capture.{csi}.{stream.vc}\n  - sudo dmesg | grep -i v4l2")
    return ids


def _receiver(csi: int) -> str:
    """The media entity of CSI port `csi`'s receiver."""
    return f"csidev-{CSI_UNITS[csi]}.csi"


def _receiver_run(runs: Dict[str, Run], formats: int) -> Run:
    """The one format the links' nodes run, as their pads read back; a RuntimeError names two links that run
    another data type or size. Compose refuses declared modes of more formats than the connector's `formats`
    row takes (`table.refuse_capture`), so this names a door that runs another mode than its link declares."""
    # The receiver programs every pixel interface with one data type, so the links share a depth and a size.
    # A monochrome door's code rides the same RAW type as a Bayer one's.
    if len({run[1:] for run in runs.values()}) > formats:
        (a, run_a), (b, run_b) = sorted(runs.items())[:2]
        raise RuntimeError(f"links {a} and {b} run {format_text(run_a)} and "
                           f"{format_text(run_b)}, and the receiver's pixel interfaces share one "
                           f"data type and size\n  - declare one mode on both links")
    return next(iter(runs.values()))


def _capture_formats(runs: Dict[str, Run]) -> None:
    """A RuntimeError for a code the nodes run that no capture node's pixel format names (`FOURCC`)."""
    for phase, depth in {run[:2] for run in runs.values()}:
        if (phase, depth) not in FOURCC:
            raise RuntimeError(f"a capture node takes no {media_code(phase, depth)}")


def _taken(csi: int, streams: Dict[str, Tuple[Stream, object]], runs: Dict[str, Run]) -> str:
    """The capture nodes the pipeline set, each with the format it takes: one format for them all where the
    links run one."""
    nodes = [(f"raw-capture.{csi}.{stream.vc} (link {name})", runs[name])
             for name, (stream, _row) in sorted(streams.items())]
    if len(set(runs.values())) == 1:
        verb = "take" if len(nodes) > 1 else "takes"
        return f"{' and '.join(node for node, _run in nodes)} {verb} {format_text(nodes[0][1])}"
    return " and ".join(f"{node} takes {format_text(run)}" for node, run in nodes)
