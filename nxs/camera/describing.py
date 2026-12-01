# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The device that describes a connector's streams, read once at compose over its first Cyphal route
that answers: the output rows and the generation hash its registers serve (`nxs.records.describer`). The
read reaches the settle as root facts (`Described.facts`), and the camera family's files law keeps it as one
file of the generation (`KEPT`, `laid`), which a dry run and `describe` read back (`kept`). The root's record
pins the hash, which a holder reads again at its start (`nxs.holder`)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from nxs import blocks
from nxs.camera import described
from nxs.records.describer import CYPHAL, DEVICE, GENERATION, answered

#: The generation's file the read is kept in, by the root's name.
KEPT = "described/{root}.json"


@dataclasses.dataclass(frozen=True)
class Described:
    """One read of a describing device: its node's name, the bytes of its output rows and its generation hash."""

    device: str
    outputs: bytes
    generation: bytes

    def facts(self) -> Dict[str, str]:
        """The root facts the read reaches the settle as, each a hex string but the device's name."""
        return {described.OUTPUTS: self.outputs.hex(), GENERATION: self.generation.hex(), DEVICE: self.device}


def read(device: Any, where: str, opener: Callable[..., Any]) -> Described:
    """The output rows and the generation hash the declared device `device` (`schema.PodSpec`) serves over its
    first Cyphal route that `opener` (`nxs.personality.transports.open_cyphal`'s shape) opens and that answers, at the
    node-ID the route pins, else the factory default. `blocks.Refused` at `where` for a device that answers on
    no route, and for one that serves no `CSI` row of a camera's stream."""
    for route in (route for route in device.links if route.transport in CYPHAL):
        found = answered(route, opener)
        if found is None:
            continue
        outputs, generation = found
        if not described.camera_rows({described.OUTPUTS: outputs.hex()}):
            raise blocks.Refused(f"{where}: {device.name} serves no csi output row",
                                 ["compose it from its own declaration"], where=where)
        return Described(device=device.name, outputs=outputs, generation=generation)
    raise blocks.Refused(f"{where}: {device.name} describes its streams and answers on no route", ["plug its USB"],
                         where=where)


def laid(composed: Any) -> Dict[str, bytes]:
    """The file the generation keeps of the read the root `composed` was composed at, by its name: its device,
    its rows and its hash as JSON; none for a root composed at no read."""
    facts = composed.facts
    if described.OUTPUTS not in facts or DEVICE not in facts:
        return {}
    kept = {"device": facts[DEVICE], "outputs": facts[described.OUTPUTS], "generation": facts.get(GENERATION, "")}
    return {KEPT.format(root=composed.name): json.dumps(kept, sort_keys=True).encode()}


def kept(files: Mapping[str, Path], root: str) -> Optional[Described]:
    """The read the generation whose files are `files` (by name, `generations.View.files`) keeps of the root
    `root`; None where it keeps none."""
    path = files.get(KEPT.format(root=root))
    if path is None:
        return None
    doc = json.loads(Path(path).read_text())
    return Described(device=str(doc["device"]), outputs=bytes.fromhex(doc["outputs"]),
                     generation=bytes.fromhex(doc["generation"]))


__all__ = ["DEVICE", "Described", "GENERATION", "KEPT", "kept", "laid", "read"]
