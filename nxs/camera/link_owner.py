# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera link's plain owner, `nxs-camera-owner`: the owner of one link's frames on a host with no ROS 2,
which the camera family's wheel carries beside libnxs. Its command line reads the link's frames offer
(`frames_offer.KEYS`): the port, the link, the frame library and its data directory, and the format the owner
hands the link's part out in, with the row of the link's resource. A starter adds the listener it hands over."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Mapping, Optional

from nxs import _libnxs

#: The program's file beside libnxs.
EXECUTABLE = "nxs-camera-owner"
#: The format the owner hands out unless its command line names another.
FORMAT = "rgb8"


def installed() -> Optional[Path]:
    """`nxs-camera-owner` beside libnxs, None where it does not lie there or no libnxs is found."""
    try:
        owner = _libnxs.library_path().parent / EXECUTABLE
    except _libnxs.LibraryMissing:
        return None

    return owner if owner.is_file() else None


def argv(owner: Path, offer: Mapping[str, Any], row: Optional[int]) -> List[str]:
    """The command line of the plain owner at `owner` for the link the frames `offer` names, its resource at
    `row`: the link, its frame library, its data directory where the offer names one, the row where one is
    given, and the format where it is not `FORMAT`."""
    out = [str(owner), offer["port"], offer["link"], "--frames", offer["frames"]]
    if offer.get("frames_data"):
        out += ["--frames-data", offer["frames_data"]]
    if row is not None:
        out += ["--resource", str(int(row))]
    if (offer.get("format") or FORMAT) != FORMAT:
        out += ["--format", offer["format"]]

    return out


__all__ = ["EXECUTABLE", "FORMAT", "argv", "installed"]
