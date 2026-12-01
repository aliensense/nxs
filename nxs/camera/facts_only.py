# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The description of a camera whose facts ship no program: an NXS Camera
serves its own map and runs no program of ours, so no personality is held
for it (`personalities.held`) and its facts alone describe it."""

from __future__ import annotations

from typing import Optional

from nxs.camera import personalities
from nxs.camera.dsl import HEAD_PORTS
from nxs.camera.laws import CameraLaws
from nxs.description import REQUIRED, Description, DescriptionError
from nxs.personality.pins import CHROMACITY, HOST_ADDRESS
from nxs.personality.description_pod import ADDRESS
from nxs.records.identity import IdentityHead


def described(node_type: str) -> Optional[Description]:
    """The description the facts of the cam personality `node_type` names give (`from_facts`), by its
    name or its sensor's compatible; None for a type no cam personality is.

    Raises:
        DescriptionError: Facts that do not read, or laws this host cannot bind.
    """
    facts = personalities.facts_of(node_type)
    if facts is None:
        return None
    try:
        return from_facts(facts)
    except Exception as exc:        # noqa: BLE001 (laws this host cannot bind)
        raise DescriptionError(f"{node_type}: its personality does not build: {exc}") from exc


def from_facts(facts) -> Description:
    """A cam personality that ships facts and laws and no program, as its
    facts describe it: a camera with its head connector `csi`, its address,
    its mode row naming the modes its facts list, its output's clock lane
    (`personalities.with_facts_rows`), and its laws."""
    meta = facts.raw("meta") or {}
    try:
        address = int(str(meta.get("i2c_addr", 0)), 0)
    except ValueError:
        address = 0
    identity = IdentityHead(address=address, compatible=facts.compatible, product=facts.name)
    bare = Description(identity=identity, ports=HEAD_PORTS, rows=(),
                       pins=((ADDRESS,) if address else ()) + (REQUIRED, CHROMACITY, HOST_ADDRESS), laws=_laws(facts))

    return personalities.with_facts_rows(bare, facts)


def _laws(facts):
    """The laws the facts bind (`CameraLaws`), None for a head with no
    family and no physics module; the options they narrow register with the
    options hook for the facts' compatible."""
    from nxs.suite import options

    bound = CameraLaws.of(facts)
    if bound is not None and hasattr(bound, "options"):
        options.register(facts.compatible, bound.options)

    return bound
