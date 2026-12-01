# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The apply law as plain rows: what a camera's apply writes and the bounds
it clamps to (`ApplyLaw`), the registers it names (`RegSpec`), and one
kernel control row (`ControlRow`). A law family derives them from a cam
personality's facts (`nxs.camera.laws`); the CAMERA_MAP and CONTROLS records
and the compiler read them, and nothing here reads a family."""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Optional, Tuple

#: One kernel control row: (control name, register name, form, parameters).
ControlRow = Tuple[str, str, int, Tuple[int, ...]]


@dataclasses.dataclass(frozen=True)
class RegSpec:
    """A sensor register the apply writes: its address, its width in
    bytes and its byte order."""

    addr: int
    width: int
    little: bool

    @classmethod
    def of(cls, registers: Dict[str, Any], name: str) -> "RegSpec":
        """The spec of the declared register `name`."""
        spec = registers[name]
        return cls(addr=int(str(spec["addr"]), 0), width=int(spec.get("width", 1)),
                   little=str(spec.get("order", "le")) != "be")


@dataclasses.dataclass(frozen=True)
class ApplyLaw:
    """What one apply writes and the bounds it clamps to.

    The frame length is clamped to `frame_length_min..frame_length_max`,
    and under `frame_length_floors`, one floor per pod mode in `mode`
    value order, to the running mode's own floor.
    The exposure, in lines, is clamped to `exposure_min` from below and,
    on an inverted-shutter part, to the frame length less
    `exposure_margin` from above; the shutter register then takes
    `frame_length - lines`, floored at `shs_floor`. A part whose exposure
    register counts lines directly takes the lines as they are. The gain
    register takes `value * gain_num // gain_den`, capped at
    `gain_reg_max`; the value itself is in the capture stack's unit,
    `gain_min..gain_max` by `gain_step`, `gain_factor` units per decibel.
    `line_times_ns` is each pod mode's line period in `mode` value order,
    what the camera map converts its microseconds with. A part names its
    black-level register with its DN bounds, its flip register with the
    bit of each axis, and the status probe its temperature reads from;
    the camera map offers the field for each one named. A native head
    converts and writes in its own logic: its law names no register
    (`frame_length`, `shutter` and `gain` are None, and the map stages no
    apply parameter) and lists in `serves` the fields the head offers
    beyond the three, `black_level`, `flips` and `temperature`. It also
    keeps its bounds in microseconds as its facts state them, the rows the
    camera map serves: the exposure's floor and margin, the longest frame
    and each pod mode's shortest. A law of lines leaves them empty."""

    hold: Optional[RegSpec]
    frame_length: Optional[RegSpec]
    shutter: Optional[RegSpec]
    gain: Optional[RegSpec]
    frame_length_min: int
    frame_length_max: int
    exposure_min: int
    exposure_margin: int
    shs_floor: int
    shutter_inverted: bool
    gain_num: int
    gain_den: int
    gain_reg_max: int
    gain_min: int
    gain_max: int
    gain_step: int
    gain_factor: int
    stream_gate: bool
    frame_length_floors: Tuple[int, ...] = ()
    line_times_ns: Tuple[int, ...] = ()
    black_level: Optional[RegSpec] = None
    black_level_min: int = 0
    black_level_max: int = 0
    flips: Optional[RegSpec] = None
    flip_x_bit: int = 0
    flip_y_bit: int = 1
    temperature: Optional[str] = None
    serves: Tuple[str, ...] = ()
    exposure_min_us: int = 0
    exposure_margin_us: int = 0
    frame_period_max_us: int = 0
    frame_periods_min_us: Tuple[int, ...] = ()
