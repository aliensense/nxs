# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device's model partition in its convergence (SW-34, SW-35): the model
the partition holds is read, and the pinned bytes are pushed where it
holds another."""

from __future__ import annotations

import errno
import hashlib
from pathlib import Path
from typing import Mapping, Sequence, Tuple

from nxs.personality.client import exc_detail
from nxs.personality.device_errors import DeviceRefused

#: What the pods step names when the installed assets do not carry a model's bytes.
ASSETS_NEXT = "nxs install"


def converge_model(transport, report, models: Sequence[Mapping[str, str]], would: str,
                   dry_run: bool) -> bool:
    """The pod's model partition brought to the model its personalities
    run (SW-34), before the panel runs. The model the partition holds is
    read from the pod's `FILE` cells, and where it holds another the
    pinned bytes are pushed through the model session, their hash checked
    first. A partition holds one model, so a panel that names two fails the
    pod, as does a pod that refuses the push and a route that carries no
    model. True when the partition holds the model, or the panel names none."""
    wanted = {(str(m["name"]), str(m["sha256"])): m for m in models}
    if not wanted:
        return True
    if len(wanted) > 1:
        named = ", ".join(f"{name} {digest[:12]}" for name, digest in sorted(wanted))
        return _fail(report, f"its personalities run {len(wanted)} models ({named}), and its "
                             f"partition holds one")
    (name, digest), entry = next(iter(wanted.items()))
    said = f"model {name} {digest[:12]}"
    try:
        held = transport.read_model()
    except DeviceRefused as e:
        return _fail(report, f"{said}: {e}")
    except OSError as e:
        if e.errno != errno.ENOTSUP:
            raise
        return _fail(report, f"{said}: {report.link} carries no model, which an NXS Pod takes over I²C")
    if held == (name, digest):
        return True
    was = f"{held[0]} {held[1][:12]}" if held else "none"
    report.actions.append(f"{would}push {said} (the partition holds {was})")
    if dry_run:
        return True

    return _pushed(transport, report, entry, said, (name, digest))


def _pushed(transport, report, entry: Mapping[str, str], said: str, model: Tuple[str, str]) -> bool:
    """Whether the pod took the pinned bytes of `model` (its name and SHA-256), read from `entry`'s
    path, `said` naming it in the pod's report: bytes it cannot read or of another SHA-256 fail the
    pod before the push, as does a pod that refuses the push."""
    name, digest = model
    try:
        data = Path(entry["path"]).read_bytes()
    except OSError as e:
        return _fail(report, f"{said}: {exc_detail(e)}", ASSETS_NEXT)
    if hashlib.sha256(data).hexdigest() != digest:
        return _fail(report, f"{said}: {entry['path']} holds other bytes", ASSETS_NEXT)
    try:
        transport.push_model(name, digest, data)
    except DeviceRefused as e:
        return _fail(report, f"{said}: {e}")
    return True


def _fail(report, fact: str, *alternatives: str) -> bool:
    """The pod's report failed with `fact`, its alternatives on the lines
    after it as the pods step prints them. False."""
    report.ok = False
    report.error = "\n    ".join([fact, *(f"  - {alt}" for alt in alternatives)])
    return False
