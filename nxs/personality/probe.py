# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs personality check`'s probe: the line naming the strength a probe
declares and the values it asserts, and the refusal of a signature another
shipped personality of the same door asserts."""

from __future__ import annotations

from typing import Dict, List, Optional

import yaml
from nxs.store import load_yaml

from nxs import discovery
from nxs._generated_constants import NxsDriverImage
from nxs.discovery import CLICK
from nxs.personality.store import Personality
from nxs.image_model import ProbeAssertion


def _compiled(py_path: Optional[str], label: str):
    """The personality class at `py_path` compiled with its defaults, None
    when the file defines none or does not compile alone: a cam behaviour
    that imports only inside its NXS Hub's context is judged at upload."""
    from nxs.personality.dsl.base import ClickPersonality
    from nxs.discovery import source as personality_source

    if py_path is None:
        return None
    try:
        cls = personality_source.class_in(py_path, label)
    except personality_source.ResolveError:
        return None
    if cls is None or not issubclass(cls, ClickPersonality):
        return None
    try:
        return cls().compile({})
    except Exception:                  # noqa: BLE001
        # The compile's own refusal is the kind's finding; the probe has none to add.
        return None


def _shipped(kind: str) -> Dict[str, str]:
    """The shipped personalities of one door kind, name to module: the click
    personalities beside the tool, or the cam personalities of a source tree."""
    tree = discovery.CLICK_TREE if kind == CLICK else discovery.CAM_TREE
    if not tree.is_dir():
        return {}
    found = {}
    for entry in sorted(tree.iterdir()):
        if _of_kind(entry, kind):
            found[entry.name] = str(entry / f"{entry.name}.py")
    return found


def _of_kind(entry, kind: str) -> bool:
    """Whether a folder of a shipped tree is a personality of one door kind:
    its module and its facts beside it, the facts naming the kind. A folder
    led by `_` and facts that do not read are none."""
    py = entry / f"{entry.name}.py"
    yaml_path = entry / f"{entry.name}.yaml"
    if entry.name.startswith("_") or not py.is_file() or not yaml_path.is_file():
        return False
    try:
        doc = load_yaml(yaml_path.read_text(encoding="utf-8")) or {}
        return discovery.kind_of(doc, str(yaml_path)) == kind
    except (OSError, yaml.YAMLError, ValueError):
        return False


def _groups(assertions) -> List[List[ProbeAssertion]]:
    """A probe's assertions by read: the alternatives of each group."""
    found: Dict[int, List[ProbeAssertion]] = {}
    for assertion in assertions:
        found.setdefault(assertion.group, []).append(assertion)
    return list(found.values())


def _agree(mine: ProbeAssertion, other: ProbeAssertion) -> bool:
    """Two values of one read agree on the bits both masks read. A read of
    another width covers other bytes of the register map, so it proves nothing."""
    return mine.width == other.width and (mine.value ^ other.value) & mine.mask & other.mask == 0


def passes_on(assertions, part) -> bool:
    """Whether a probe that asserts `assertions` passes on the part `part`
    describes, another probe's assertions. Each read of the probe has an
    alternative that agrees with every read the part asserts of the same
    device and register, so two checks of one register both hold. Two masked
    values agree where they are equal on the bits both masks read, so `0x06`
    under `0xFE` passes on a part that reads `0x07`. A device or a register
    the part does not assert, or asserts at another width, is unknown, and
    no proof the probe passes there."""
    theirs = _groups(part)

    def holds(mine: ProbeAssertion) -> bool:
        reads = [group for group in theirs
                 if (group[0].device, group[0].register) == (mine.device, mine.register)]
        return bool(reads) and all(any(_agree(mine, other) for other in group) for group in reads)

    return all(any(holds(alternative) for alternative in group) for group in _groups(assertions))


def signature_findings(personality: Personality) -> List[str]:
    """A signature probe asserts reset values no other part shares: one
    that passes on the part of another shipped personality of the same door
    kind (`passes_on`) identifies neither."""
    compiled = _compiled(personality.py_path, personality.name)
    if compiled is None or compiled.probe_strength != NxsDriverImage.ProbeStrength.SIGNATURE:
        return []
    for name, py in _shipped(personality.kind).items():
        if name == personality.name:
            continue
        other = _compiled(py, f"shipped_{name}")
        if other is not None and passes_on(compiled.probe_assertions, other.probe_assertions):
            return [f"{personality.py_path}: shares its signature with {name}: a signature "
                    f"asserts reset values no other shipped personality asserts; assert another "
                    f"datasheet default, or declare PROBE_STRENGTH = 'presence'"]
    return []


def probe_line(personality: Personality) -> Optional[str]:
    """The check's line for the probe: its strength and what it asserts."""
    compiled = _compiled(personality.py_path, personality.name)
    if compiled is None:
        return None
    strength = NxsDriverImage.ProbeStrength._NAMES[compiled.probe_strength].lower()
    digits = 2 * int((compiled.bus_config or [{}])[0].get("addr_bytes", 1) or 1)
    asserted = ", ".join(_asserted(group, digits) for group in _groups(compiled.probe_assertions))

    return f"probe {strength}: asserts {asserted or 'the acknowledge alone'}"


def _read(reg: int, mask: int, digits: int) -> str:
    """A register as the probe line reads it, `digits` hex digits wide, with
    its mask unless the mask is of whole bytes, which reads the register as it is."""
    whole = mask > 0 and (mask + 1) & mask == 0 and mask.bit_length() % 8 == 0
    return f"0x{reg:0{digits}X}" if whole else f"0x{reg:0{digits}X} & 0x{mask:02X}"


def _asserted(group: List[ProbeAssertion], digits: int) -> str:
    """One read of the probe line: the register, the companion that answers
    it at its own address, and the value or the alternatives it asserts."""
    first = group[0]
    at = "" if first.device is None else f" at 0x{first.device:02X}"
    values = [f"0x{a.value:02X}" for a in group]
    shown = f"= {values[0]}" if len(values) == 1 else f"in {{{', '.join(values)}}}"
    return f"{_read(first.register, first.mask, digits)}{at} {shown}"
