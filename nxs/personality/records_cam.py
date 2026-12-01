# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What the cam trailer's encoder reads: a cam personality's facts as plain
rows (`CamFacts`). The facts are the mapping `cam-personality.schema.json`
pins; beside them ride what the facts' law family derives from them, the
modes the pod's program offers, the kernel control rows, the apply law and
the capture table's rows, and the family's own part of the trailer
(`FamilyRecords`). The DSL builds them (`nxs.camera.trailer`); the encoder
reads nothing else."""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError
from nxs.personality.records_law import ApplyLaw, ControlRow

#: A decoded CONTROLS row: (control name, addr, width, order, form, parameters).
DecodedControl = Tuple[str, int, int, int, int, Tuple[int, ...]]


@dataclasses.dataclass(frozen=True)
class FamilyRecords:
    """A law family's part of the cam trailer, which the family states in its
    own module (its `records()`) and the codec runs as data. `name` is the
    family as `meta.chip` names it and `laws_id` the id its LAWS record
    opens with: the contract's `LawFamily` id of a tree family, or a free
    id for a family of its own. `mode_timing` names the facts key of each timing slot of a
    MODES row in slot order (None for a slot the family does not use), and
    `retired_timing` the keys a slot of an earlier image carries, which the
    encoder refuses and the decoder drops. `alive_register` names the
    register the alive poll reads, None for the facts' own (`program.alive_reg`,
    else `meta.device_id_reg`). `program_registers` names the register each
    block of the PROGRAM record writes (`adbit`, `blklevel`). `encode_laws`
    gives the LAWS payload behind the id from the facts, `decode_laws` the
    `(limits, mode waits)` it carries, and `decode_facts(doc, rows)` the
    facts the CONTROLS rows give back, the registers they name among them."""

    name: str
    laws_id: int
    encode_laws: Callable[["CamFacts"], bytes]
    decode_laws: Callable[[bytes], Tuple[Dict[str, Any], List[Tuple[int, Dict[str, int]]]]]
    decode_facts: Callable[[Dict[str, Any], Sequence[DecodedControl]], None]
    mode_timing: Tuple[Optional[str], ...] = ()
    retired_timing: FrozenSet[str] = frozenset()
    alive_register: Optional[str] = None
    program_registers: Mapping[str, str] = dataclasses.field(default_factory=dict)

    def __post_init__(self) -> None:
        """RecordError where `laws_id` is neither the contract's id of this
        family (`LawFamily`, by its name in lower case) nor an id free for a
        family of its own."""
        held = NxsMap.LawFamily._NAMES.get(self.laws_id, "").lower()
        free = range(NxsMap.LAW_FAMILY_FREE_FIRST, NxsMap.LAW_FAMILY_FREE_LAST + 1)
        if held == self.name or (not held and self.laws_id in free):
            return
        refusal = (f"{self.laws_id} is the contract's {held}" if held else
                   f"a family of its own takes the ids {free.start} to {free.stop - 1}")
        raise RecordError(f"the {self.name} family declares law family id {self.laws_id}, and {refusal}")


@dataclasses.dataclass(frozen=True, eq=False)
class CamFacts:
    """A cam personality's facts and what its law family derives from them:
    `facts` in the schema's shape, `pod_modes` the modes the pod's program
    offers in `mode` value order, `family` the law family the facts bind,
    `controls` its kernel control rows, `law` its apply law (None when the
    family derives none), `capture` the capture table's rows with their
    line length and top rate in place (empty when the facts carry no
    `capture` section) and `records` the family's part of the trailer
    (None for a family that states none)."""

    name: str
    facts: Mapping[str, Any]
    pod_modes: Tuple[str, ...]
    family: str
    controls: Tuple[ControlRow, ...] = ()
    law: Optional[ApplyLaw] = None
    capture: Tuple[Mapping[str, Any], ...] = ()
    records: Optional[FamilyRecords] = None

    def raw(self, key: str) -> Any:
        """A top-level section of the facts, None when absent."""
        return self.facts.get(key)

    def program_modes(self) -> List[str]:
        """The modes the pod's program offers; a mode's `mode` value is its
        index here."""
        return list(self.pod_modes)

    @property
    def compatible(self) -> str:
        return str(self.facts["meta"]["compatible"])

    @property
    def role(self) -> str:
        return str(self.facts["meta"]["role"])

    @property
    def registers(self) -> Dict[str, Any]:
        return dict(self.facts.get("registers") or {})

    @property
    def limits(self) -> Dict[str, Any]:
        return dict(self.facts.get("limits") or {})

    @property
    def limits_source(self) -> Dict[str, str]:
        return {k: str(v) for k, v in (self.facts.get("limits_source") or {}).items()}

    @property
    def modes(self) -> Dict[str, Any]:
        """Every declared mode by name, the pod's and the host's own."""
        return dict(self.facts.get("modes") or {})
