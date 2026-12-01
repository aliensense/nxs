# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's capture stack's numbering: each channel's capture node, `/dev/video<N>` named
`raw-capture.<csi>.<vc>` by the receiver's video driver, whose index a link's session opens."""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import Dict, Tuple

#: The capture node of virtual channel k on CSI port N, as the receiver's video driver names it.
_CAPTURE_NODE = re.compile(r"^raw-capture\.(\d+)\.(\d+)$")


def capture_nodes(video4linux: str) -> Dict[Tuple[int, int], int]:
    """(CSI port, virtual channel) -> the index of its capture node,
    `/dev/video<N>` named `raw-capture.<csi>.<vc>`: every channel the
    booted tree carries."""
    nodes: Dict[Tuple[int, int], int] = {}
    for entry in sorted(glob.glob(os.path.join(video4linux, "video*"))):
        try:
            name = Path(entry, "name").read_text().strip()
        except OSError:
            continue
        match = _CAPTURE_NODE.match(name)
        if match:
            nodes[(int(match.group(1)), int(match.group(2)))] = int(os.path.basename(entry)[len("video"):])
    return nodes


def capture_ids(video4linux: str, csi: int) -> Dict[int, int]:
    """Virtual channel -> the index of its capture node on CSI port `csi` (`capture_nodes`)."""
    return {vc: node for (port, vc), node in capture_nodes(video4linux).items() if port == csi}
