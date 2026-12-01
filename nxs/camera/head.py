# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera personality staged for one mode: the head a link's blocks
program. It reads the facts, the trailer and the timing law."""

from __future__ import annotations

import dataclasses
from typing import Dict, Mapping, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.blocks import Refused
from nxs.camera import laws as camera_laws
from nxs.camera.laws import CameraLaws
from nxs.camera.personalities import Personality
from nxs.camera.trailer import apply_gap
from nxs.description import Description
from nxs.finding import InfeasibleConfig
from nxs.personality import records
from nxs.image_program import load
from nxs.records.fields import (ACTION_PARAM, EXPOSURE_PARAM, FRAME_LENGTH_PARAM, FRAME_PERIOD_PARAM, FREERUN,
                                GAIN_PARAM, LINE_TIME_PARAM, MODE_PARAM, TRIGGER_PARAM)

Csi2DataType = NxsMap.Csi2DataType
#: The run parameters a head stages, in the order of `Head.params`.
RUN_PARAMS = (MODE_PARAM, TRIGGER_PARAM, ACTION_PARAM, LINE_TIME_PARAM, FRAME_PERIOD_PARAM, EXPOSURE_PARAM,
              GAIN_PARAM, FRAME_LENGTH_PARAM)
#: The trigger value a head converts a pulse at.
FAST = "fast"
#: A span of values, `(lo, hi, step)`.
Span = Tuple[int, int, int]


@dataclasses.dataclass(frozen=True)
class Head:
    """A personality at one mode: its name, image and CRC-32, the index of
    each run parameter of `RUN_PARAMS` in its image (None for one it does
    not declare), the mode's value, its free-run and fast trigger values,
    each row its camera map serves as `(index, kind)` by `ParamId`, each
    row's name and unit by its index, the span of its gain row in mdB,
    whether its family serves its own camera door (`native`), and what it
    declares too little of for a camera map where its image carries none
    (`trailer.apply_gap`)."""

    name: str
    crc: int
    image: bytes
    params: Tuple[Optional[int], ...]
    mode: int
    trigger_free: int
    trigger_fast: Optional[int]
    rows: Mapping[int, Tuple[int, int]]
    names: Mapping[int, Tuple[str, str]] = dataclasses.field(default_factory=dict)
    gains: Optional[Span] = None
    native: bool = False
    gap: Optional[Tuple[str, str, str]] = None

    def index(self, param: str) -> Optional[int]:
        """The index of run parameter `param` in the image, None where it declares none."""
        return self.params[RUN_PARAMS.index(param)]


def head(personality: Personality, mode: str) -> Head:
    """`personality` staged for mode `mode`. Refused for an image that is no
    cam personality's, one with no parameter records, no mode `mode`, or a
    trigger without its free run."""
    name = personality.name
    try:
        compiled = load(bytes(personality.image))
        staged = records.param_map(compiled.trailer)
        info = records.camera_map_info(compiled.trailer)
    except (ValueError, records.RecordError) as exc:
        raise Refused(f"{name}: {exc}") from exc
    _refuse_unstaged(name, staged, mode)
    declared = [param.name for param in compiled.params]
    rows, labels, gains = _map_rows(info)
    triggers = dict(staged.triggers)
    facts = _facts(personality.laws)
    return Head(name=name, crc=int(personality.crc), image=bytes(personality.image),
                params=tuple(declared.index(p) if p in declared else None for p in RUN_PARAMS),
                mode=int(staged.modes[mode]), trigger_free=int(triggers.get(FREERUN, 0)),
                trigger_fast=triggers.get(FAST), rows=rows, names=labels, gains=gains,
                native=facts is not None and camera_laws.serves_camera_door(camera_laws.family_for(facts)),
                gap=apply_gap(facts, declared) if info is None and facts is not None else None)


def _facts(found: Optional[CameraLaws]):
    """The facts a personality's laws bind, None for laws that bind none."""
    try:
        return found.facts() if found is not None else None
    except AttributeError:
        return None


def _refuse_unstaged(name: str, staged, mode: str) -> None:
    """Refuse a personality no head can stage: one that carries no parameter
    records, offers no `mode`, or takes a trigger without its free run."""
    if staged.mode_index is None:
        raise Refused(f"{name}: the personality carries no parameter records",
                      [f"the image of {name} compiled from its yaml and py pair"])
    if mode not in staged.modes:
        raise Refused(f"{name}: the personality offers no mode {mode!r}", sorted(staged.modes))
    triggers = dict(staged.triggers)
    if staged.trigger_index is not None and FREERUN not in triggers:
        raise Refused(f"{name}: the personality offers no {FREERUN!r} conversion",
                      [f"trigger {t}" for t in triggers])


def _map_rows(info) -> Tuple[Dict[int, Tuple[int, int]], Dict[int, Tuple[str, str]], Optional[Span]]:
    """The rows a camera map record serves (`info`, None for none): each
    row's index and kind by its `ParamId`, its name and unit by its index,
    and the span of its first ranged gain row."""
    rows: Dict[int, Tuple[int, int]] = {}
    labels: Dict[int, Tuple[str, str]] = {}
    gains: Optional[Span] = None
    for index, row in enumerate((info or {}).get("rows") or []):
        labels[index] = (str(row.name), str(row.unit or ""))
        rows.setdefault(int(row.id), (index, int(row.kind)))
        if int(row.id) == NxsMap.ParamId.GAIN_MDB and row.is_range and gains is None:
            lo, hi, step = (int(v) for v in row.values[:3])
            gains = (lo, hi, step)
    return rows, labels, gains


def _stated(laws: CameraLaws, name: str, mode: str) -> int:
    """The law `name` of mode `mode` as `laws` state it. InfeasibleConfig
    names the camera and the law when its law family states none."""
    law = getattr(laws, name, None)
    if law is None:
        raise InfeasibleConfig(f"{laws.facts().compatible} {mode}: its law family states no {name}, "
                               "and the periods are counted in its lines")
    return int(law(mode))


def periods(laws: CameraLaws, mode: str, frame_length: int) -> Tuple[int, int]:
    """The line and frame periods in ns of mode `mode` at `frame_length`
    lines, as `laws` state them at the port's line: the mode's line
    (`line_time_ns`) and, for a frame length of 0, its shortest frame
    (`frame_length_floor`). InfeasibleConfig names the camera and the law
    when its law family states none (`_stated`)."""
    line = _stated(laws, "line_time_ns", mode)
    floor = _stated(laws, "frame_length_floor", mode)
    return line, int(frame_length or floor) * line


def mipi(description: Description, mode: str) -> Tuple[int, int]:
    """The MIPI lanes and CSI-2 data type code (`Csi2DataType`) of mode
    `mode`, as the camera's laws state its facts. Refused for a data type
    the codes do not name."""
    found = description.laws.facts().modes[mode]
    data_type = str(found["mipi"]["data_type"])
    code = getattr(Csi2DataType, data_type, None)
    if code is None:
        raise Refused(f"{description.identity.compatible}: {mode} sends {data_type}, which no CSI-2 code names",
                      sorted(Csi2DataType._NAMES.values()))
    return int(found["geometry"]["lanes"]), int(code)
