# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A head named by trial: the first candidate personality whose probe names a
camera of a root. Each candidate types the camera in the root's image, and
the owner runs that image on the hold the caller keeps open: the link's
head reset, then its join, which reaches the head's probe. The candidates
are the shipped cam personalities this host holds, the declared camera
first, then by the strength of their probes (`candidates`). A presence
probe that answers names the head as a guess."""

from __future__ import annotations

import dataclasses
import os
import re
from typing import Iterable, List, NamedTuple, Optional, Tuple

from nxs import blocks, roots
from nxs._generated_constants import NxsMap
from nxs.camera import personalities
from nxs.camera.port import PortView
from nxs.description import DescriptionError
from nxs.owner import Owner
from nxs.image_program import load
from nxs.roots import RootView

#: The probe verdicts that name a head: a register that names the part, or its datasheet reset values.
NAMED = (NxsMap.ProbeVerdict.IDENTIFIED, NxsMap.ProbeVerdict.CONSISTENT)
#: The schedules a trial runs for the camera's link, in their order.
TRIED = ("head-reset", "join")


class Tried(NamedTuple):
    """What a trial names of a head."""

    #: The candidate that names the head, None for none.
    named: Optional[str]
    #: Whether `named` is a guess: a presence probe's answer, which cannot identify a head.
    guess: bool
    #: The reason of each candidate that did not run, then the guess's line.
    lines: Tuple[str, ...]


def trial(view: RootView, hold, camera: str, candidates) -> Tried:
    """The first candidate of `candidates` whose probe identifies the head of the camera `camera` of the
    root `view` or finds it consistent, else the first a presence probe answers, as a guess. Each
    candidate runs on `hold`, which the caller opened and keeps, so the trial opens none."""
    resource = _resource(view, camera)
    if resource is None:
        return Tried(None, False, ())
    lines: List[str] = []
    guess = None
    for candidate in candidates:
        verdict, reason = _verdict(view, hold, camera, candidate, resource)
        if verdict in NAMED:
            return Tried(candidate, False, tuple(lines))
        guess = guess or (candidate if verdict == NxsMap.ProbeVerdict.ANSWERS else None)
        lines += [f"  {reason}"] if reason else []
    if guess is None:
        return Tried(None, False, tuple(lines))

    return Tried(guess, True, (*lines, f"{guess}: answers; a guess, its probe cannot identify a head"))


def candidates(own: Optional[str] = None, first: Optional[str] = None) -> List[str]:
    """The compatible of each shipped cam personality this host holds but `own`, the one its pod runs,
    each once: `first`, the declared camera, where it is one, then the strongest probe first
    (`ProbeStrength` in the image's header). A personality whose facts do not read or that builds no
    image is no candidate."""
    found: dict = {}
    for name in personalities.names():
        try:
            facts = personalities.facts_of(name)
            held = (personalities.held(name) if facts is not None and personalities.shipped(facts)
                    and facts.compatible != own else None)
        except (DescriptionError, ValueError):
            continue
        if held is not None:
            found.setdefault(facts.compatible, int(load(held.image).probe_strength))
    ordered = sorted(found, key=lambda compatible: -found[compatible])

    return [first, *(one for one in ordered if one != first)] if first in found else ordered


def _verdict(view: RootView, hold, camera: str, candidate: str, resource: str) -> Tuple[Optional[int], str]:
    """The probe verdict the camera's head gives with the camera typed `candidate` (`NxsMap.ProbeVerdict`),
    and the reason where it did not run: the root's refusal of that type, else the refusal of a schedule
    that ended before a probe. None and no reason where no probe ran."""
    typed = dataclasses.replace(view.composition, types={**view.composition.types, camera: candidate})
    try:
        composed = roots.compose(view.graph, view.root, typed)
    except blocks.Refused as refusal:
        return None, f"{candidate}: {refusal}"
    heard: List[str] = []
    block = blocks.find(view.node(view.root.owner).type)
    owner = Owner(composed, hold, block.programs(composed), say=heard.append, transient=True)
    for schedule in TRIED:
        rc = owner.run(schedule, resource).rc
        if rc < 0 and _probed(heard, camera) is None:
            return None, f"{schedule}: {heard[-1] if heard else os.strerror(-rc)}"
    return _probed(heard, camera), ""


def _resource(view: RootView, camera: str) -> Optional[str]:
    """The resource of the link whose camera is `camera`: the NXS Hub's port it rides. None for a camera on no link."""
    return next((link.port for link in PortView.of(view).links
                 if link.camera is not None and link.camera.node == camera), None)


def _probed(lines: Iterable[str], camera: str) -> Optional[int]:
    """The last probe verdict the run's `lines` say of the block `camera`, None for none."""
    said = re.compile(rf"^{re.escape(camera)}: probe (?P<verdict>\d+)$")
    found = [m for m in (said.match(line) for line in lines) if m is not None]
    return int(found[-1]["verdict"]) if found else None
