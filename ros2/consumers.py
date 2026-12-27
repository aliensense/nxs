# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `ros2` node's rows, its block's plan as a consumer of each root it takes a source from: a camera
node for each link's raw frames drawn into `frames`, an encoded node for each encoder's output drawn there,
and a sample bridge for each NXS Pod's samples drawn into `records`. A frames row reads the link, the frame
library, its data directory and the link's resource from the offer of the host's output it comes from
(`nxs.camera.frames_offer`), so a source whose origin offers no link in a root has no row there. Each row runs
the node's start (`start`), which applies the ROS 2 environment the node's install recorded, so no row carries
it, only the record's path (`start.ENVIRONMENT`): a camera node's start binds the link's frames socket and
hands it to the node, and the others' run their program (`start.RUN`). The programs lie in the install's
prefix."""

from __future__ import annotations

import os
import sys
from typing import Mapping, Optional, Tuple

from nxs.compose import Plan
from nxs.consumers import Consumer, link_claim
from nxs.root_consumers import RESOURCE, Source

from . import ros2_package

#: The inputs: a link's or an encoder's frames, and an NXS Pod's samples.
FRAMES, RECORDS = "frames", "records"
#: The row of the topics' leading namespace, and the words it takes.
TOPIC_BASE = "topic_base"
TOPIC_BASES = ("nxs",)
#: The package's camera node and encoded node.
CAMERA_NODE, ENCODED_NODE = "camera_node", "encoded_node"
#: Where a camera node reads a link's calibration, one camera_info_manager YAML per link.
CAMERA_INFO_DIR = "/etc/aliensense/camera_info"
#: The tool's command, whose `ros2` runs the sample bridge and whose sets a camera node's parameters run.
TOOL = "nxs"
#: The encoding a camera node publishes unless its command line names another.
NODE_ENCODING = "rgb8"
#: The module every row starts, as the tool's interpreter runs it.
START = ("-m", "aliensense_nxs_ros2.start")
#: The start's word for a row that runs a program other than the camera node (`start.RUN`).
RUN = "--run"
#: The start's word for the record of the ROS 2 environment it applies (`start.ENVIRONMENT`).
ENVIRONMENT = "--environment"


def plan(solved) -> Optional[Plan]:
    """The node's rows in the root `solved` is planned in, by its sources: None where no source gives one."""
    base = TOPIC_BASES[int(solved.declared.get(TOPIC_BASE, 0))]
    # The recorded environment names the install's prefix, and the start applies it.
    env = ros2_package.recorded() or {}
    rows = [row for source in solved.sources.get(FRAMES, ()) if (row := _frames(source, base, env)) is not None]
    rows += [_bridge(source, base) for source in solved.sources.get(RECORDS, ())]

    return Plan(runner="", consumers=tuple(rows)) if rows else None


def node(name: str, env: Mapping[str, str]) -> str:
    """The package's program `name` in the prefix its install builds for the distribution `env` names."""
    return str(ros2_package.install_prefix(env) / "lib" / ros2_package.PACKAGE / name)


def start_line() -> Tuple[str, ...]:
    """The start's leading words of each row: the tool's interpreter, the module and the record the node's
    install wrote, as this shell finds it, so the start reads that record under nxsd's environment."""
    return (sys.executable, *START, ENVIRONMENT, str(ros2_package.record_path()))


def tool() -> str:
    """The tool's command: the entry point running where it is `nxs`, else its name on the path."""
    running = os.path.abspath(sys.argv[0])

    return running if os.path.basename(running) == TOOL else TOOL


def _frames(source: Source, base: str, env: Mapping[str, str]) -> Optional[Consumer]:
    """The row of a frames source: a camera node where a link's output is the source, an encoded node where
    an encoder's is; None where its origin offers no link."""
    if "link" not in source.offer:
        return None
    if source.end != source.origin:
        return _encoded(source, base, env)

    return _camera(source, base, env)


def _camera(source: Source, base: str, env: Mapping[str, str]) -> Consumer:
    """The camera node of the link a host's output offers, run by its start: its frames, its calibration and its
    resource row."""
    offer = source.offer
    port, link = offer["port"], offer["link"]
    data = ("--frames-data", offer["frames_data"]) if offer.get("frames_data") else ()
    row = ("--resource", str(source.row)) if source.row is not None else ()
    made = offer.get("format") or NODE_ENCODING
    encoding = ("--encoding", made) if made != NODE_ENCODING else ()
    argv = (*start_line(), node(CAMERA_NODE, env), port, link, "--topic-base", base, "--camera-info",
            f"file://{CAMERA_INFO_DIR}/{port}_{link}.yaml", "--frames", offer["frames"], *data, *row, *encoding,
            "--set-command", tool())

    return Consumer(f"ros2-{port}-{link}", argv, resource=_resource(source), claim=link_claim(port, link))


def _encoded(source: Source, base: str, env: Mapping[str, str]) -> Consumer:
    """The encoded node of an encoder's output, in the namespace of the link it encodes."""
    link = f"{source.offer['port']}/{source.offer['link']}"
    argv = (*start_line(), RUN, node(ENCODED_NODE, env), *source.end, "--link", link, "--topic-base", base)

    return Consumer(f"ros2-{source.end[0]}", argv, resource=_resource(source))


def _bridge(source: Source, base: str) -> Consumer:
    """The sample bridge of an NXS Pod's samples, the pod by its node's name."""
    pod = source.end[0]

    return Consumer(f"ros2-{pod}", (*start_line(), RUN, tool(), "ros2", "--pod", pod, "--topic-base", base),
                    resource=_resource(source))


def _resource(source: Source) -> Optional[str]:
    """The name of the resource a source's offer names, None where it names none."""
    named = source.offer.get(RESOURCE)

    return named[1] if named else None


__all__ = ["CAMERA_NODE", "ENCODED_NODE", "FRAMES", "RECORDS", "TOPIC_BASE", "TOPIC_BASES", "node", "plan",
           "start_line", "tool"]
