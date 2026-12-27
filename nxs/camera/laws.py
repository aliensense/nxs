# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The laws a cam personality's facts bind. A law family is code beside the
cam personalities, `<family>/<family>.py` with no facts file, parameterized
by the facts alone (registers, limits, trigger, sync, test_pattern,
program), so the same laws run from facts a pod served. `meta.chip` names
a sensor's family. The package discovery finds and loads a family and a
head's physics module (`nxs.discovery`), which the camera package hands
this module as its loader when it loads (`use_loader`): the laws name a
family and never look for one. A family module's `bind(facts)` returns the family bound to the
facts, which names what it offers (`surface()`) and the kernel controls it
derives (`control_rows()`). What it offers includes `options(view)`, the
options a declaration may set on its camera, which the description of
a camera's facts registers with the options hook (`nxs.camera.facts_only`).
A camera's description carries its laws as `CameraLaws`, the one way
another block's code reads them.

The apply law is the contract between a family and the compiler: the
constants a camera personality's `apply` action compiles into the block the
pod runs under the sensor's group hold. Its rows (`ApplyLaw`, `RegSpec`,
`ControlRow`) are the contract's (`nxs.personality.records_law`), which a
family derives here and the trailer's records carry.

The interfaces a block's description publishes for the family's laws to
read stand in their own module (`nxs.camera.port_laws`)."""

from __future__ import annotations

from types import ModuleType, SimpleNamespace
from typing import Any, Dict, List, Optional

from nxs._generated_constants import NxsMap
from nxs.camera.facts import Facts
# The families name the apply law's rows through this module.
from nxs.personality.records_law import ApplyLaw, ControlRow, RegSpec  # noqa: F401
from nxs.records.fields import ContractError

#: The law families by id, the first byte of a camera personality's `LAWS`
#: record: the tree's at 1 to 3, a family outside the tree at
#: `LAW_FAMILY_FREE_FIRST` to `LAW_FAMILY_FREE_LAST`.
LawFamily = NxsMap.LawFamily

#: The family of a facts file whose facts name none.
GENERIC = "generic"
#: The family of a head that programs its own sensor and serves the camera
#: map alone, the NXS Camera.
NATIVE = "native"
#: The frame laws of a family whose rate is a frame length, by the names
#: another block's code calls them: a mode's line in the clock that counts
#: it (`line_length(mode)`, `line_clock_hz()`), one line's period
#: (`line_time_ns(mode)`), the frame length a free-run rate takes
#: (`frame_length(fps, mode)`), the rate a frame length runs at
#: (`rate(frame_length, mode)`), the shortest frame a mode runs
#: (`frame_length_floor(mode)`) and the refusal of a frame length the
#: family's law does not admit (`check_frame_length(frame_length, mode)`).
#: A family whose modes run at the rate their tables set binds none.
FRAME_LAWS = ("line_length", "line_clock_hz", "line_time_ns", "frame_length", "rate",
              "frame_length_floor", "check_frame_length")


# ── the families' loader ─────────────────────────────────────────────

#: The loader of the families and the physics modules: the package
#: discovery, which the camera package hands over when it loads.
_loader: Optional[Any] = None


def use_loader(loader: Any) -> None:
    """Take `loader` as the one that finds and loads the families
    (`family(name)`, `families()`) and a head's physics module
    (`physics(facts)`)."""
    global _loader
    _loader = loader


def _the_loader() -> Any:
    if _loader is None:
        raise ContractError("the law families load through the package discovery, and none is "
                            "loaded: import nxs.discovery")
    return _loader


def serves_camera_door(chip: str) -> bool:
    """Whether the law family `chip` names declares that its heads serve the
    camera door themselves (`SERVES_CAMERA_DOOR`); False for no family."""
    if not chip:
        return False
    try:
        return bool(getattr(family(chip), "SERVES_CAMERA_DOOR", False))
    except ContractError:
        return False


def family(name: str) -> ModuleType:
    """The module of the family `name` (the loader's `family`). ContractError
    names the families offered when none carries the name."""
    return _the_loader().family(name)


def families() -> List[str]:
    """Every family the loader offers, by name."""
    return _the_loader().families()


def records_of(name: str):
    """The family `name`'s part of the cam trailer (`FamilyRecords`), the
    one its module states (`records()`); ContractError for a family that
    states none."""
    module = family(name)
    if not hasattr(module, "records"):
        raise ContractError(f"the {name} family states no records of its own (records())")
    return module.records()


def _declared(name: str):
    """The records the family `name` states, None for a family that states
    none or does not load."""
    try:
        return records_of(name)
    except ContractError:
        return None


def family_records(laws_id: Optional[int]):
    """The part of the cam trailer of the family whose LAWS record opens
    with `laws_id`, the generic family's for a trailer that names none;
    RecordError names the id when no family the loader offers declares it,
    or two do."""
    from nxs.records.fields import RecordError

    if laws_id is None:
        return records_of(GENERIC)
    offered = families()
    declaring = [found for found in map(_declared, offered)
                 if found is not None and found.laws_id == int(laws_id)]
    if len(declaring) != 1:
        held = f"{' and '.join(r.name for r in declaring)} declare it" if declaring else "none declares it"
        raise RecordError(f"the trailer names law family id {laws_id}, and of the families beside "
                          f"the cam personalities ({', '.join(offered)}) {held}")
    return declaring[0]


# ── binding the facts ────────────────────────────────────────────────────

def family_for(facts) -> str:
    """The family name a facts file binds: `meta.chip`, generic when absent."""
    meta = facts.raw("meta") or {}
    return str(meta.get("chip") or GENERIC)


def bind(facts) -> SimpleNamespace:
    """The family the facts name bound to them: a namespace of bound
    callables that answers `getattr`, `dir`, and `inspect.signature` like a
    physics module."""
    return SimpleNamespace(**family(family_for(facts)).bind(facts).surface())


def laws(facts, lines: Optional[Dict[str, int]] = None) -> Optional[Any]:
    """A facts file's laws: the family its facts name, or the generic one
    for facts a pod served, bound to the view of a port that runs `lines`
    (mode -> line length in the family's clock, `Facts.at_lines`). Facts
    naming no family take their own physics module, the `<name>.py` beside
    them, with the facts as its `FACTS`; None for a head with neither. A
    behaviour class beside facts naming no family is refused by file
    (`nxs_hubs.NxsHubError`)."""
    if (facts.raw("meta") or {}).get("chip") or facts.from_pod:
        return bind(facts.at_lines(lines))
    return _the_loader().physics(facts)


class CameraLaws:
    """The laws a camera publishes for compile time, as its description
    carries them (`Description.laws`): its facts' family, or its own
    physics module, bound to its facts, at a port's view once `at_lines`
    lays the port's lines over them. A block that reads a camera's laws
    holds this and never loads the camera's module. Every law the facts
    bind answers by its name with its own signature, and AttributeError
    names one they do not bind: the rate ceiling and floor (`fps_ceiling`,
    `fps_floor`), the MIPI contract (`export_mipi_contract`), the frame
    laws of a family whose rate is a frame length (`FRAME_LAWS`, each in
    the family's own clock) and the laws of its parameters."""

    def __init__(self, facts, lines: Optional[Dict[str, int]] = None,
                 bound: Optional[Any] = None) -> None:
        self._facts = facts
        self._lines = dict(lines) if lines else None
        self._bound = bound

    @classmethod
    def of(cls, facts) -> Optional["CameraLaws"]:
        """The laws `facts`'s facts bind (`laws`), None for a head
        with no family and no physics module."""
        bound = laws(facts)
        return cls(facts, bound=bound) if bound is not None else None

    def at_lines(self, lines: Optional[Dict[str, int]]) -> "CameraLaws":
        """The laws at the view of a port that runs `lines` (mode -> line
        length in the family's clock); these laws for no lines."""
        if not lines:
            return self
        return CameraLaws(self._facts, lines)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        if self._bound is None:
            self._bound = laws(self._facts, lines=self._lines)
        if self._bound is None:
            raise AttributeError(f"{self._facts.compatible} binds no laws")
        return getattr(self._bound, name)


def control_rows(facts) -> List[ControlRow]:
    """The kernel control table's rows for a facts file, register names
    unresolved; a control the facts file lacks the facts for is absent."""
    return family(family_for(facts)).bind(facts).control_rows()


def apply_law(facts: Dict[str, Any], name: str) -> ApplyLaw:
    """The apply law of a facts file given as its YAML mapping, the facts a
    personality module compiles against; ContractError when the family
    lacks the facts for one."""
    surface = bind(Facts.from_data(facts, name))
    if not hasattr(surface, "apply_law"):
        raise ContractError(f"{name}: the {family_for(surface.facts())} family "
                            f"derives no apply law from these facts")
    return surface.apply_law()


# ── the part a camera's head carries ─────────────────────────────────────

#: The parts a sensor comes in: a colour filter array over its pixels, or none.
CHROMACITIES = ("color", "mono")


def served_part(code: int) -> Optional[str]:
    """The part a camera's `PART` row reads, `color` or `mono`; None for
    UNKNOWN and for a code past the registry."""
    from nxs._generated_constants import Personality

    return {Personality.SensorPart.COLOUR: "color", Personality.SensorPart.MONO: "mono"}.get(int(code))


def chromacity(facts, declared: Optional[str] = None, served: Optional[int] = None) -> str:
    """The part on a camera's head, `color` or `mono`. The part the head's
    camera door serves comes first: `served` is its `PART` row's `LIVE`,
    which the pod reads with the personality's part probe. A door that
    serves UNKNOWN leaves it to the declared camera parameter, the pin. Else the
    part the facts declare (`meta.chromacity`, colour when absent).
    ContractError names a declared part the law does not know."""
    if declared is not None and declared not in CHROMACITIES:
        raise ContractError(f"{facts.compatible}: chromacity {declared!r} names no part "
                            f"({', '.join(CHROMACITIES)})")
    part = served_part(served) if served is not None else None
    if part is not None:
        return part
    if declared is not None:
        return declared
    return str((facts.raw("meta") or {}).get("chromacity", CHROMACITIES[0]))


# ── the frame sync a camera's NXS Hub runs ───────────────────────────────

#: The row an NXS Hub declares its frame sync in, the value that runs its generator, the value that takes the
#: pulse arriving on its trigger pin, and the values that pace its heads by one pulse.
SYNC_ROW = "sync_source"
SYNC_FSYNC, SYNC_EXTERNAL = 1, 2
SYNC_PACED = (SYNC_FSYNC, SYNC_EXTERNAL)
#: The NXS Hub's row of the rate its frame sync pulses at, in mfps.
SYNC_RATE_ROW = "sync_fps"
#: The rows an NXS Hub declares the gain its cameras run at in, and the exposure that gain locks them at in
#: free run.
GAIN_ROW, EXPOSURE_ROW = "gain", "exposure"


def unexposed(nxs_hub: Any) -> bool:
    """Whether the NXS Hub `nxs_hub` (a `Peer`) declares a gain beside no exposure but 0, which free run
    refuses (`nxs.camera.solve.gain`)."""
    return GAIN_ROW in nxs_hub.declared and not int(nxs_hub.declared.get(EXPOSURE_ROW, 0))


def free_way(nxs_hub: Any) -> str:
    """The way out of a frame sync on the NXS Hub `nxs_hub` (a `Peer`), worded as it composes when declared:
    `nodes.<nxs-hub>.parameters.sync_source: free`, with its exposure where it declares a gain and none
    (`unexposed`)."""
    at = f"nodes.{nxs_hub.node}.parameters"

    return f"{at}.{SYNC_ROW}: free" + (f", with {at}.{EXPOSURE_ROW}" if unexposed(nxs_hub) else "")
