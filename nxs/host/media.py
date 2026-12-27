# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The V4L2 tools a host's media pipeline runs, `media-ctl` over a media graph and `v4l2-ctl` over a node, each
through one `run` seam (`MediaTools`), and a pad's raw format as media-ctl prints it (`PAD_FORMAT`). A host
package's pipeline builds its own steps on them."""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from nxs.host.capture_node import MONO

#: A pad's format as media-ctl prints it: a Bayer code, or a monochrome door's.
PAD_FORMAT = re.compile(r"fmt:(?:S([A-Z]{4})|Y)(\d+)_1X\d+/(\d+)x(\d+)")
#: The package the V4L2 tools install from.
TOOLS_PACKAGE = "v4l-utils"

#: One format a node runs: its Bayer phase (`MONO` for a monochrome door's), its depth, width and height.
Run = Tuple[str, int, int, int]


class MediaTools:
    """The V4L2 tools, run through `run` (`subprocess` or a test's stand-in)."""

    def __init__(self, run) -> None:
        self._run = run

    def pad_format(self, media: str, pad: str) -> Run:
        """A pad's raw format: its Bayer phase, `MONO` for a monochrome door's, then its depth, width and
        height."""
        out = self.ctl(media, "--get-v4l2", pad)
        match = PAD_FORMAT.search(out)
        if not match:
            raise RuntimeError(f"{pad} reports no raw format: {out.strip() or 'nothing'}")
        phase = match.group(1).lower() if match.group(1) else MONO
        return phase, int(match.group(2)), int(match.group(3)), int(match.group(4))

    def entity(self, media: str, name: str) -> Optional[str]:
        """The device node of an entity of the media graph, None when the graph has no such entity."""
        lines = self.ctl(media, "-e", name).strip().splitlines()
        return lines[0] if lines and lines[0].startswith("/dev/") else None

    def ctl(self, media: str, *args: str) -> str:
        """media-ctl's output over the media device `media` (`checked`)."""
        return self.checked(["media-ctl", "-d", media, *args])

    def checked(self, argv: List[str]) -> str:
        """A V4L2 tool's output; a RuntimeError names its failure."""
        try:
            proc = self._run.run(argv, capture_output=True, text=True)
        except OSError as exc:
            raise RuntimeError(f"{argv[0]} does not run ({exc.strerror or exc})\n"
                               f"  - sudo apt install {TOOLS_PACKAGE}") from exc
        if proc.returncode != 0:
            why = (proc.stderr or "").strip() or (proc.stdout or "").strip() or f"exit {proc.returncode}"
            raise RuntimeError(f"{' '.join(argv)}: {why.splitlines()[-1]}")
        return proc.stdout or ""
