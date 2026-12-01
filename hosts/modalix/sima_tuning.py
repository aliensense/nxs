# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Each colour camera's tuning file for SiMa's 3A module, built on the
board from SiMa's installed generic one (`SIMA_TUNING`) at the media
pipeline's step of `up`, one file a camera, keyed by its capture node, from
the facts of its personality's part. SiMa's text stays as it is, but for its
sensor part: the sensor's name the camera door driver gives, and the
`sensor_config` block the door's units need (`SENSOR_CONFIG`). The four
black level tables take the sensor's level at the mode's depth where the
sensor's facts state one; elsewhere SiMa's levels stay, which the file's
sensor part says (`KEPT_BLACK`) and the host's report names
(`kept_black_level`). No file of SiMa's is in this package: the board's own
is read."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

#: SiMa's libcamera release the frame library builds against and the board runs.
LIBCAMERA_RELEASE = "2.1.3"
#: SiMa's generic tuning file, as its libcamera package installs it.
SIMA_TUNING = "/usr/share/libcamera/ipa/modalix/uncalibrated.yaml"
#: SiMa's 3A module and its library, which the frame library loads and links.
IPA_MODULE = "/usr/lib/aarch64-linux-gnu/libcamera/ipa/ipa_modalix.so"
LIBCAMERA = "/usr/lib/aarch64-linux-gnu/libcamera.so.0.7"
#: The sensor's name the module's `init` takes, the camera door driver's.
SENSOR = "nxs-csi2"
#: The unit of the exposure the module reads and asks: rows, since the camera
#: door's V4L2 exposure control counts lines.
EXPOSURE_UNIT = "rows"
#: The sensor part of a camera's file: the door counts the exposure in lines
#: and the analogue gain in millidecibels, takes a write on the next frame,
#: and serves no digital gain, so the module folds it into the analogue gain.
SENSOR_CONFIG = f"""sensor_config:
  v4l2_exposure_unit: {EXPOSURE_UNIT}  # the camera door's exposure control counts lines
  integration_time_apply_delay: 0
  analogue_gain:
    unit: dB  # the camera door counts the gain in millidecibels
    type: rational
    numerator_gain: 1000
    numerator_const: 0
    denominator_gain: 0
    denominator_const: 1
  digital_gain:
    unit: dB
    type: rational
    numerator_gain: 1000
    numerator_const: 0
    denominator_gain: 0
    denominator_const: 1
"""
#: The black level tables of SiMa's file: rows of (gain, level).
BLACK_LEVEL_TABLES = ("calibration_black_level_r", "calibration_black_level_gr", "calibration_black_level_gb",
                      "calibration_black_level_b")
#: The sensor part's note of a camera whose facts state no black level, with its port and link.
KEPT_BLACK = "  # nxs: {port} link {link} keeps SiMa's black levels: its sensor's facts state none\n"
_KEPT = re.compile(r"^  # nxs: (\S+) link (\S+) keeps SiMa's black levels", re.M)
#: One row of a black level table as SiMa's file writes it: `gain, level,`.
_ROW = re.compile(r"^(\s*\d+,\s*)(\d+)(,?\s*)$")


def missing(root: str = "/") -> Optional[str]:
    """The first of SiMa's files the hosted 3A needs that is absent under `root`, None when all are in place."""
    for path in (SIMA_TUNING, IPA_MODULE, LIBCAMERA):
        if not Path(root, path.lstrip("/")).exists():
            return path
    return None


def refusal(root: str = "/") -> Optional[str]:
    """Why a colour camera's 3A cannot run here, with the step, None where SiMa's files are in place."""
    path = missing(root)
    if path is None:
        return None
    return (f"SiMa's libcamera {LIBCAMERA_RELEASE} is not installed: {path} is missing\n"
            f"  - sudo apt-get install libcamera={LIBCAMERA_RELEASE}")


def tuning_text(source: str, black_level: int, port: str, link: str) -> str:
    """A camera's tuning file from SiMa's `source`: its `sensor:` line and
    its `sensor_config` block replaced, every level of its black level
    tables set to `black_level`, 0 keeping SiMa's with the note
    (`KEPT_BLACK`), the rest byte for byte. ValueError names a part
    SiMa's file lacks."""
    lines = source.splitlines(keepends=True)
    lines[_top_key(lines, "sensor")] = f"sensor: {SENSOR}\n"
    start = _top_key(lines, "sensor_config")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() and not lines[i][0].isspace()),
               len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    block = SENSOR_CONFIG + (KEPT_BLACK.format(port=port, link=link) if not black_level else "")
    lines[start:end] = block.splitlines(keepends=True)
    if black_level:
        for table in BLACK_LEVEL_TABLES:
            _set_levels(lines, table, int(black_level))
    return "".join(lines)


def kept_black_level(path: Path) -> Optional[str]:
    """The link the tuning file at `path` names as keeping SiMa's black levels, None for none or no file."""
    try:
        found = _KEPT.search(path.read_text())
    except OSError:
        return None
    return found.group(2) if found else None


def _top_key(lines: List[str], key: str) -> int:
    """The line of top-level `key` in SiMa's file; ValueError without it."""
    for i, line in enumerate(lines):
        if line.startswith(f"{key}:"):
            return i
    raise ValueError(f"{SIMA_TUNING} carries no {key}")


def _set_levels(lines: List[str], table: str, level: int) -> None:
    """Every level of black level table `table` set to `level`, its gains kept; ValueError without rows."""
    start = next((i for i, line in enumerate(lines) if line.lstrip().startswith(f"{table}: [")), None)
    rows = 0
    for i in range(start + 1, len(lines)) if start is not None else ():
        if lines[i].lstrip().startswith("]"):
            break
        match = _ROW.match(lines[i].rstrip("\n"))
        if match:
            lines[i] = f"{match.group(1)}{level}{match.group(3)}\n"
            rows += 1
    if not rows:
        raise ValueError(f"{SIMA_TUNING} carries no rows of {table}")
