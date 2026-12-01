# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What `nxs personality check` says of where a personality runs once its
image is built: the probe's line and a camera map's gap, which it prints as
facts, and a camera map with no stream row, which it refuses."""

from __future__ import annotations

from typing import Optional


def streamless_line(name: str, compiled) -> Optional[str]:
    """The refusal of camera personality `name` whose camera map serves no
    stream row: every camera serves one, which its park and its start
    commit (`ParamId.STREAM`). None for one that serves it, an image with no
    camera map and a precompiled image."""
    from nxs._generated_constants import NxsMap
    from nxs.personality import records

    info = records.camera_map_info(compiled.trailer) if compiled is not None else None
    if info is None or any(int(row.id) == int(NxsMap.ParamId.STREAM) for row in info["rows"]):
        return None
    return f"{name} serves no stream row, and every camera serves one: its park and its start commit it"


def print_run_facts(personality, compiled) -> None:
    """The facts of where the personality runs: the probe's line, then the camera map's."""
    from nxs.personality.probe import probe_line
    line = probe_line(personality)
    if line is not None:
        print(f"  {line}")
    if (line := _unmapped_line(personality, compiled)) is not None:
        print(f"  {line}")


def _unmapped_line(personality, compiled) -> Optional[str]:
    """The fact of a camera personality whose image carries no camera map,
    in the words `nxs compose` refuses a bare head of it with
    (`trailer.apply_gap`); None for one whose image carries it, an image of
    no camera head and a precompiled image. It is a fact about where the personality runs,
    printed as the probe's line is, and the check still passes."""
    from nxs.camera.facts import Facts
    from nxs.camera.trailer import apply_gap
    from nxs.records.fields import CAMERA_MAP, TrailerRecord

    held = {int(kind) for kind, _payload in compiled.trailer} if compiled is not None else set()
    if TrailerRecord.CAMERA_HEAD not in held or CAMERA_MAP in held:
        return None
    gap = apply_gap(Facts.from_data(personality.doc, personality.name), [p.name for p in compiled.params])
    lacks = gap[0] if gap is not None else "carries no camera map in its image"
    return f"{personality.name} {lacks}, so it runs on no head without an NXS Pod"
