# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A facts file's side of the cam trailer: the DSL hands the trailer's
codec (`nxs.personality.records`) a facts file as plain rows (`cam_facts`),
the facts with what their law family derives and the family's own part of
the trailer (`FamilyRecords`), and reads a pod's trailer back as a facts
file (`decode_trailer`, `facts_from_trailer`) by the families installed
beside the cam personalities. The codec reads the contract alone; the law
families and the capture facts are read here."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from nxs.camera import laws
from nxs.camera.capture_facts import derived_rows
from nxs.camera.facts import Facts
from nxs.personality import records
from nxs.personality.records import CamFacts, RecordError
from nxs.records.fields import ContractError


def cam_facts(facts: Facts, nxs_hub=None) -> CamFacts:
    """`facts` as the trailer's codec reads it: its facts, the modes
    its pod program offers, its law family with the kernel control rows and
    the apply law that family derives, and its capture rows. ``nxs_hub`` is the
    NXS Hub the facts file belongs to, whose serializer tail the capture rows'
    top rate counts; without it the rows carry the sensor's own bound.
    RecordError names a family that cannot derive its control rows."""
    family = laws.family_for(facts)
    try:
        controls = tuple(laws.control_rows(facts))
    except (KeyError, ContractError) as e:
        raise RecordError(f"{facts.name}: the {family} family "
                          f"cannot derive its control rows: {e}") from None
    surface = laws.bind(facts)
    law = surface.apply_law() if hasattr(surface, "apply_law") else None
    capture = tuple(capture_rows(facts, nxs_hub)) if facts.raw("capture") else ()

    return CamFacts(name=facts.name, facts=facts.facts(),
                    pod_modes=tuple(facts.program_modes()), family=family,
                    controls=controls, law=law, capture=capture, records=_records(facts))


def capture_rows(facts: Facts, nxs_hub=None, lanes: Optional[int] = None) -> List[Dict]:
    """The facts file's capture rows on a port of `lanes` CSI lanes
    (`capture_facts.derived_rows`), derived by the laws of these facts as
    the product ships them, never those of the personality their compatible
    resolves to (another one of the same sensor may sit in the store); with
    no ``nxs_hub``, by the family its facts name."""
    bound = laws.laws(facts.product()) if nxs_hub is not None else None
    # The NXS Hub's lane law for one camera, none for an NXS Hub whose hooks state none.
    hooks = getattr(nxs_hub, "hooks", None) if lanes is not None else None
    lane_law = getattr(hooks(), "lane_ceiling", None) if hooks is not None else None
    return derived_rows(lane_law, facts, bound if bound is not None else laws.bind(facts), lanes)


def encode_trailer(facts: Facts, params=None, nxs_hub=None,
                   bound_ms=None) -> List[Tuple[int, bytes]]:
    """The `(type, bytes)` records of a sensor facts file
    (`records.encode_trailer` over `cam_facts`). `params` is the compiled
    image's parameter table, ``nxs_hub`` the NXS Hub the facts file belongs to and
    ``bound_ms`` the compiled program's bound per commit kind."""
    records.facts_records(plain_facts(facts), params)

    return records.encode_trailer(cam_facts(facts, nxs_hub), params, bound_ms)


def decode_trailer(trailer: Sequence[Tuple[int, bytes]]) -> Dict[str, Any]:
    """The facts mapping a personality's trailer records describe
    (`records.decode_trailer`), each family's part read by the family the
    LAWS record names among those installed (`laws.family_records`)."""
    return records.decode_trailer(trailer, laws.family_records)


def law_family(trailer: Sequence[Tuple[int, bytes]]) -> Optional[str]:
    """The law family a trailer's LAWS record names, None for a trailer that
    names none or one no installed family declares."""
    return records.law_family(trailer, laws.family_records)


def facts_from_trailer(data: bytes, name: Optional[str] = None) -> Facts:
    """The `Facts` a pod's trailer bytes describe (count byte
    included, as `read_personality_info` serves it); `name` overrides the
    facts file name the IDENTITY record carries."""
    doc, served = records.trailer_facts(data, laws.family_records)

    return Facts.from_data(doc, name or served)


def mode_values(facts: Facts) -> Dict[str, int]:
    """Mode name -> the `mode` enum value the image dispatches on."""
    return records.mode_values(plain_facts(facts))


def trigger_values(facts: Facts) -> Dict[str, int]:
    """Trigger preset name -> the `trigger` enum value that selects its
    conversion (`records.trigger_values`)."""
    return records.trigger_values(plain_facts(facts))


def check_params(facts: Facts, params) -> None:
    """Refuse a compiled parameter table whose `mode` or `trigger` values
    the facts file does not name (`records.check_params`)."""
    records.check_params(plain_facts(facts), params)


def plain_facts(facts: Facts) -> CamFacts:
    """`facts` as the codec reads it for what needs nothing its family
    derives: the facts, the pod modes, the family's name and its part of
    the trailer."""
    return CamFacts(name=facts.name, facts=facts.facts(),
                    pod_modes=tuple(facts.program_modes()),
                    family=laws.family_for(facts), records=_records(facts))


def _records(facts: Facts):
    """The part of the cam trailer of the family the facts name; RecordError
    for a family the loader does not offer or one that states none."""
    family = laws.family_for(facts)
    try:
        return laws.records_of(family)
    except ContractError as exc:
        raise RecordError(f"{facts.name}: {exc}") from None


def _controls_gap(missing: Sequence[str], name: str) -> Optional[Tuple[str, str, str]]:
    """The gap (`apply_gap`) of the facts `name` that lack the controls `missing`, None where they lack none."""
    if not missing:
        return None
    if len(missing) == 1:
        return f"declares no {missing[0]} control", "it", f"the {missing[0]} control in {name}'s facts"
    named = f"{', '.join(missing[:-1])} and {missing[-1]}"
    return f"declares no {named} controls", "them", f"the {named} controls in {name}'s facts"


def apply_gap(facts: Facts, params: Sequence[str]) -> Optional[Tuple[str, str, str]]:
    """What a cam personality declares too little of for its image to carry
    a camera map, in its author's terms, as `(what it lacks, what needs
    them, where they go)`. The family's `APPLY_CONTROLS` the facts name
    none of, where the family derives its apply law from those controls;
    else the apply parameters its class declares none of, where the law
    stages them. None where the image carries the map, and where the family
    derives no law and names no control for it."""
    from nxs.personality.records_family import _APPLY_VALUES

    surface = laws.bind(facts)
    if not hasattr(surface, "apply_law"):
        wanted = getattr(laws.family(laws.family_for(facts)), "APPLY_CONTROLS", ())
        declared = facts.raw("controls") or {}
        return _controls_gap([name for name in wanted if name not in declared], facts.name)
    if surface.apply_law().frame_length is not None and not set(params) & set(_APPLY_VALUES):
        named = ", ".join(_APPLY_VALUES[:-1]) + f" or {_APPLY_VALUES[-1]}"
        return (f"declares no {named} parameter", "one",
                f"the {named} parameter in {facts.name}'s class, declare_parameter()")
    return None
