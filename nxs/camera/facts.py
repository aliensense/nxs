# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Facts loading and the raw-step builders chip modules compose with. A
chip's facts emit raw step dicts in the engine's YAML shape, so a composed plan
is itself a valid config. Codenames DES, SER, SEN map onto the ``ADR_*`` aliases."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from nxs.store import load_yaml

from nxs.records.fields import FREERUN, ContractError, to_int


# Canonical device codenames and their corpus alias names; EXP is the
# carrier's port expander, which takes raw writes alone.
DES = "DES"
SER = "SER"
SEN = "SEN"
EXP = "EXP"

ROLE_TO_ALIAS: Dict[str, str] = {
    DES: "ADR_DESERIALIZER",
    SER: "ADR_SERIALIZER",
    SEN: "ADR_SENSOR",
    EXP: "ADR_EXPANDER",
}


@dataclass(frozen=True)
class MipiContract:
    """What a sensor emits on its MIPI output for a chosen mode; exported by the
    sensor facts file, consumed by the serdes layer."""

    lanes: int
    rate_mbps: int
    data_type: str  # "RAW10" | "RAW12" | ...
    bit_depth: int
    width: int
    height: int
    fps: float
    trigger_input: Optional[str] = None  # e.g. "XTRIG1"
    embedded_lines: int = 0


def _split_reg16(reg16: int) -> tuple[str, str]:
    """Split a 16-bit register address into the corpus reg/offset strings."""
    return f"0x{(reg16 >> 8) & 0xFF:02X}", f"0x{reg16 & 0xFF:02X}"


def w(
    role: str,
    reg16: int,
    value: int | List[int],
    sleep_ms: int = 0,
    comment: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a raw device-write step for ``role`` (DES / SER / SEN) at the 16-bit
    ``reg16``; ``value`` is a byte or a list of bytes."""
    reg, offset = _split_reg16(reg16)
    step: Dict[str, Any] = {
        "device": ROLE_TO_ALIAS[role],
        "reg": reg,
        "offset": offset,
        "value": (
            [f"0x{v & 0xFF:02X}" for v in value]
            if isinstance(value, list)
            else f"0x{value & 0xFF:02X}"
        ),
    }
    if sleep_ms:
        step["sleep_ms"] = sleep_ms
    if comment:
        step["comment"] = comment
    return step


def raw(
    role: str,
    data: List[int],
    sleep_ms: int = 0,
    comment: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a raw write step for ``role``: ``data`` sent as one transaction
    with no register framing, the first byte a one-byte register's address
    on a part such as the port expander."""
    step: Dict[str, Any] = {
        "raw": ROLE_TO_ALIAS[role],
        "value": [f"0x{v & 0xFF:02X}" for v in data],
    }
    if sleep_ms:
        step["sleep_ms"] = sleep_ms
    if comment:
        step["comment"] = comment
    return step


def wait_ms(ms: int) -> Dict[str, Any]:
    """Build a raw wait command step."""
    return {"cmd": "CMD_WAIT_MILLIS", "args": [1, ms]}


def expect(
    role: str,
    reg16: int,
    value: int,
    mask: int = 0xFF,
    timeout_ms: int = 0,
    poll_ms: int = 50,
    comment: Optional[str] = None,
    soft: bool = False,
) -> Dict[str, Any]:
    """Build a raw expect step (polled when timeout_ms > 0). ``soft`` makes it a
    settle poll: the engine moves on at the deadline with a warning."""
    reg, offset = _split_reg16(reg16)
    step: Dict[str, Any] = {
        "expect": ROLE_TO_ALIAS[role],
        "reg": reg,
        "offset": offset,
        "value": f"0x{value & 0xFF:02X}",
    }
    if mask != 0xFF:
        step["mask"] = mask
    if timeout_ms:
        step["timeout_ms"] = timeout_ms
        step["poll_ms"] = poll_ms
    if soft:
        if not timeout_ms:
            raise ValueError("a soft expect needs timeout_ms > 0")
        step["soft"] = True
    if comment:
        step["comment"] = comment
    return step


def retry(
    times: int,
    steps: List[Dict[str, Any]],
    delay_ms: int = 0,
    on_fail: str = "abort",
    comment: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a raw retry-block step."""
    step: Dict[str, Any] = {"retry": times, "steps": steps}
    if delay_ms:
        step["delay_ms"] = delay_ms
    if on_fail != "abort":
        step["on_fail"] = on_fail
    if comment:
        step["comment"] = comment
    return step


def resolve_mode(facts, token: str) -> str:
    """A mode token (exact name or WxH geometry) to a mode the pod program
    offers; ambiguity, unknowns, and a mode the program does not offer
    raise InfeasibleConfig listing what it does."""
    from nxs.finding import InfeasibleConfig

    offered = facts.program_modes()
    if token in facts.modes:
        if token not in offered:
            raise InfeasibleConfig(
                f"mode {token!r}: {facts.unoffered_reason(token)}",
                alternatives=list(offered))
        return token
    matches, unoffered = _geometry_matches(facts, token, offered)
    if len(matches) == 1:
        return matches[0]

    raise _no_mode(facts, token, offered, matches, unoffered)


def _token_geometry(token: str) -> Tuple[str, Optional[int]]:
    """`(WxH, depth)` of a geometry token: `WxH-rawN` names the depth where
    two modes share a geometry (`mode_token`), -1 for a depth that is no
    number, None for a token without one."""
    geometry = token.lower().replace("×", "x")
    if "-raw" not in geometry:
        return geometry, None
    geometry, _, suffix = geometry.partition("-raw")

    return geometry, int(suffix) if suffix.isdigit() else -1


def _geometry_matches(facts, token: str, offered) -> Tuple[List[str], List[str]]:
    """The modes of the token's geometry and depth: `(offered, not offered)`."""
    geometry, depth = _token_geometry(token)
    matches: List[str] = []
    unoffered: List[str] = []
    for name, mode in facts.modes.items():
        geo = mode.get("geometry") or {}
        if f"{geo.get('width')}x{geo.get('height')}" == geometry and depth in (None, int(geo.get("bit_depth", -1))):
            (matches if name in offered else unoffered).append(name)

    return matches, unoffered


def _no_mode(facts, token: str, offered, matches: List[str], unoffered: List[str]):
    """The refusal of a token no single offered mode answers: several
    matches, matches the program does not offer, or none."""
    from nxs.finding import InfeasibleConfig

    modes = facts.modes
    have = sorted({f"{modes[n]['geometry']['width']}x{modes[n]['geometry']['height']}"
                   for n in offered if modes[n].get("geometry")})
    if matches:
        return InfeasibleConfig(f"{token!r} matches several modes", alternatives=sorted(matches))
    if unoffered:
        why = "; ".join(f"{n}: {facts.unoffered_reason(n)}" for n in unoffered)
        return InfeasibleConfig(
            f"{token!r} names no mode the NXS Pod program offers ({why})",
            alternatives=have + list(offered))

    return InfeasibleConfig(f"no mode {token!r}", alternatives=have + list(offered))


def mode_label(facts, name: str) -> str:
    """How a mode is named to a person: `1920x1080 RAW10`."""
    mode = facts.modes.get(name) or {}
    geo = mode.get("geometry") or {}
    dt = (mode.get("mipi") or {}).get("data_type") or f"RAW{geo.get('bit_depth', '?')}"
    return f"{geo.get('width')}x{geo.get('height')} {dt}"


def mode_token(facts, name: str) -> str:
    """The token a `mode=` set takes for a mode: its geometry, or the geometry
    with the depth when another mode shares it (WxH-rawN)."""
    geo = facts.modes[name].get("geometry") or {}
    token = f"{geo.get('width')}x{geo.get('height')}"
    shared = [n for n, m in facts.modes.items()
              if f"{(m.get('geometry') or {}).get('width')}x"
              f"{(m.get('geometry') or {}).get('height')}" == token]
    if len(shared) > 1:
        token += f"-raw{geo.get('bit_depth')}"
    return token


#: The per-mode timing keys a bench measures; a facts file never states
#: them, and a pod-served facts file decoded from an image drops them.
EXPERIMENTAL_TIMING_KEYS = frozenset({
    "vmax_clean", "vmax_jump_threshold", "trigger_vmax", "framerate_cap",
    "exposure_us", "gain"})


def register_widths(meta: Dict[str, Any]) -> Tuple[int, int]:
    """`(reg_bits, val_bits)`: the register address and value widths a
    chip's `meta` states for its bus, each the cam-personality schema's
    default where the chip states none."""
    from nxs import schemas

    shape = schemas.load(schemas.CAM_PERSONALITY)["properties"]["meta"]["properties"]
    return (int(meta.get("reg_bits", shape["reg_bits"]["default"])),
            int(meta.get("val_bits", shape["val_bits"]["default"])))


def experimental_timing_keys(data: Dict[str, Any]) -> List[str]:
    """`<mode>.<key>` for every experimental timing key a facts file mapping
    states, and `limits.<name>` for every limit sourced `experimental`."""
    found: List[str] = []
    for name, mode in (data.get("modes") or {}).items():
        timing = (mode or {}).get("timing") or {}
        found += [f"{name}.{k}" for k in sorted(EXPERIMENTAL_TIMING_KEYS & set(timing))]
    found += [f"limits.{k}" for k, v in (data.get("limits_source") or {}).items()
              if str(v) == "experimental"]
    return found


def _refuse_experimental_keys(data: Any, path: Path) -> None:
    # A yaml that is not a mapping is the schema's to refuse.
    found = experimental_timing_keys(data) if isinstance(data, dict) else []
    if found:
        raise ContractError(
            f"{path}: a facts file states bench-measured values {found}; "
            f"it carries the datasheet's and the driver's facts alone")


def _deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    """Merge `over` over a base: mappings merge key by key, anything else
    replaces outright."""
    merged = dict(base)
    for key, value in over.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


class Facts:
    """One chip's facts file: the YAML facts plus its blob library; the law
    family ``meta.chip`` names (or a paired ``<chip>.py`` module) holds the
    computed laws."""

    def __init__(self, root: Path) -> None:
        """Load the facts file in ``root`` (``<dirname>.yaml`` and ``blobs/``)."""
        self._root = root
        # The facts file a port's view (`at_lines`) lays its lines over; a
        # personality never compiles from a view.
        self._plain: Optional["Facts"] = None
        path = root / f"{root.name}.yaml"
        data = load_yaml(path.read_text())
        # The yaml carries transcription; a bench-measured key in it would
        # ship a measurement as the part.
        _refuse_experimental_keys(data, path)
        # The facts file schema is the loader's first gate: an unknown key or
        # a malformed value is refused here, naming the file.
        from nxs import schemas
        problems = schemas.findings(data, schemas.CAM_PERSONALITY, where=str(path))
        if problems:
            raise ContractError("; ".join(problems))
        self._data: Dict[str, Any] = data
        self._blob_cache: Dict[str, Dict[str, Any]] = {}
        self._check_provenance(path)

    @classmethod
    def from_data(cls, data: Dict[str, Any], name: str) -> "Facts":
        """A facts file from a YAML-shaped mapping with no directory behind
        it (one a pod served): the schema gates it, it carries no blobs,
        and its limits name no sources."""
        from nxs import schemas
        problems = schemas.findings(data, schemas.CAM_PERSONALITY, where=name)
        if problems:
            raise ContractError("; ".join(problems))
        self = cls.__new__(cls)
        self._root = None
        self._plain = None
        self._name = str(name)
        self._data = dict(data)
        self._blob_cache = {}
        return self

    def _check_provenance(self, path: Path) -> None:
        """Every limit names its source; a limit without one, or a source without
        a limit, is refused."""
        limits = self._data.get("limits") or {}
        sources = self._data.get("limits_source") or {}
        if not limits and not sources:
            return
        missing = sorted(set(limits) - set(sources))
        if missing:
            raise ContractError(
                f"{path}: no limits_source for {missing}")
        extra = sorted(set(sources) - set(limits))
        if extra:
            raise ContractError(
                f"{path}: limits_source names absent limits {extra}")

    @property
    def limits_source(self) -> Dict[str, str]:
        """Where each limit came from: datasheet or driver."""
        return {k: str(v)
                for k, v in (self._data.get("limits_source") or {}).items()}

    def at_lines(self, lines: Optional[Dict[str, int]]) -> "Facts":
        """The view of a port that runs `lines` (mode -> HMAX): each named
        mode's line laid over its timing, never shorter than the mode's
        own; self when no line is longer than its mode's. A view carries
        nothing else of the port, and a personality never compiles from
        one (`product`)."""
        over: Dict[str, Any] = {}
        for name, line in (lines or {}).items():
            timing = (self.modes.get(name) or {}).get("timing") or {}
            if timing.get("hmax") is not None and int(line) > to_int(timing["hmax"]):
                over[name] = {"timing": {"hmax": int(line)}}
        if not over:
            return self
        view = copy.copy(self)
        view._plain = self._plain if self._plain is not None else self
        view._data = _deep_merge(self._data, {"modes": over})
        return view

    @property
    def name(self) -> str:
        return self._root.name if self._root is not None else self._name

    @property
    def source(self) -> Optional[Path]:
        """The yaml the base facts came from; None for a pod-served
        facts file."""
        return self._root / f"{self._root.name}.yaml" if self._root is not None else None

    @property
    def from_pod(self) -> bool:
        """True for a facts file a pod served (no directory, no blobs)."""
        return self._root is None

    @property
    def compatible(self) -> str:
        return str(self._data["meta"]["compatible"])

    @property
    def role(self) -> str:
        return str(self._data["meta"]["role"])

    @property
    def register_widths(self) -> Tuple[int, int]:
        """`(reg_bits, val_bits)`: the widths of a register address and
        value on the chip's bus (`register_widths`)."""
        return register_widths(self._data.get("meta") or {})

    def answers(self) -> Tuple[Dict[str, Any], ...]:
        """Where the chip answers on a bus no declaration states, from its `meta`: its `i2c_addr`, with
        its `device_id_reg` as its register width encodes it and the `device_id` read there, each
        where the facts name it. None where they name no address. ValueError for a value that
        spells no integer or overflows its width."""
        meta = self._data.get("meta") or {}
        if meta.get("i2c_addr") is None:
            return ()
        answer: Dict[str, Any] = {"address": to_int(meta["i2c_addr"])}
        if meta.get("device_id_reg") is not None:
            answer["register"] = to_int(meta["device_id_reg"]).to_bytes(self.register_widths[0] // 8, "big")
        if meta.get("device_id") is not None:
            answer["id"] = to_int(meta["device_id"])
        return (answer,)

    @property
    def registers(self) -> Dict[str, Any]:
        return dict(self._data.get("registers") or {})

    @property
    def limits(self) -> Dict[str, Any]:
        return dict(self._data.get("limits") or {})

    @property
    def modes(self) -> Dict[str, Any]:
        return dict(self._data.get("modes") or {})

    def program_modes(self) -> List[str]:
        """The modes the pod program offers, in declaration order; a mode
        flagged `host_only` is judged by the laws only. The `mode` parameter's
        value of each is its index here."""
        return [name for name, mode in self.modes.items()
                if not mode.get("host_only")]

    def mode_value(self, name: str) -> int:
        """The `mode` parameter value that selects `name`; InfeasibleConfig for a
        mode the pod program does not offer."""
        from nxs.finding import InfeasibleConfig

        offered = self.program_modes()
        if name not in offered:
            raise InfeasibleConfig(
                f"mode {name!r}: {self.unoffered_reason(name)}",
                alternatives=list(offered))
        return offered.index(name)

    def unoffered_reason(self, name: str) -> str:
        """Why the pod program does not offer `name` (a declared mode)."""
        mode = self.modes.get(name) or {}
        if mode.get("host_only"):
            return "the NXS Pod program does not offer it; the laws still judge it"
        return "not a declared mode"

    def program_triggers(self) -> List[str]:
        """The trigger presets in `trigger` value order: `freerun` first
        (every head has it), then the other `trigger:` presets carrying a
        `trigmode` in declaration order. A behaviour class implements a
        prefix of them (its `trigger` parameter values); a head without a
        `trigger:` block declares no `trigger` param."""
        presets = self.raw("trigger") or {}
        declared = [str(k) for k, v in presets.items()
                    if isinstance(v, dict) and "trigmode" in v]
        return [FREERUN] + [t for t in declared if t != FREERUN]

    def trigger_value(self, name: str) -> int:
        """The `trigger` parameter value that selects `name`; InfeasibleConfig
        for a preset the facts file does not declare."""
        from nxs.finding import InfeasibleConfig

        offered = self.program_triggers()
        if name not in offered:
            raise InfeasibleConfig(
                f"{self.compatible} has no {name!r} trigger program",
                alternatives=[f"trigger {t}" for t in offered])
        return offered.index(name)

    def mipi_contract(self, mode: str, fps: float) -> MipiContract:
        """The MIPI contract `mode`'s geometry and `mipi` facts state, at
        the rate `fps`."""
        m = self.modes[mode]
        geo = m["geometry"]
        return MipiContract(
            lanes=int(geo["lanes"]),
            rate_mbps=int(geo["rate_mbps"]),
            data_type=str(m["mipi"]["data_type"]),
            bit_depth=int(geo["bit_depth"]),
            width=int(geo["width"]),
            height=int(geo["height"]),
            fps=float(fps),
            trigger_input=m["mipi"].get("trigger_input"),
            embedded_lines=int(m["mipi"].get("embedded_lines", 0)),
        )

    def declared_sync(self, text: str) -> Tuple[bool, str]:
        """Whether the `sync` facts take the port's frame-sync pulse, and
        how they say it, `text` where they say nothing."""
        sync = self.raw("sync") or {}
        return bool(sync.get("takes_trigger")), str(sync.get("text", text))

    @property
    def runtime_forbidden(self) -> List[int]:
        """16-bit register addresses that must never be written at runtime."""
        return [to_int(x) for x in self._data.get("runtime_forbidden") or []]

    def raw(self, key: str) -> Any:
        """Return an arbitrary top-level section of the facts file YAML."""
        return self._data.get(key)

    def facts(self) -> Dict[str, Any]:
        """Every fact the facts file holds (the merged data), the mapping
        `cam-personality.schema.json` pins."""
        return dict(self._data)

    def product(self) -> "Facts":
        """The facts file as the product ships it: this one without a
        port's view (itself when none is laid over it): what a personality
        compiles from."""
        return self._plain if self._plain is not None else self

    def digest(self) -> str:
        """A digest of every fact the facts file holds: two facts files of
        one part differ when a port's view does."""
        import hashlib
        import json

        canonical = json.dumps(self._data, sort_keys=True, default=str)
        return hashlib.sha1(canonical.encode()).hexdigest()

    def reg(self, name: str) -> int:
        """The 16-bit address of a named register; KeyError when it is not declared."""
        return to_int(self._data["registers"][name]["addr"])

    def blob(self, name: str) -> Dict[str, Any]:
        """Load ``blobs/<name>.blob.yaml`` as its raw
        config dict: meta / aliases / event_list / sequences."""
        if self._root is None:
            raise ContractError(
                f"{self.name}: a facts file an NXS Pod served carries no blobs "
                f"({name!r}); its programs run on the NXS Pod")
        if name not in self._blob_cache:
            path = self._root / "blobs" / f"{name}.blob.yaml"
            raw = load_yaml(path.read_text())
            # The blob schema is the loader's contract too: an unknown step key
            # (a misspelt sleep_ms) would otherwise silently change a sequence.
            from nxs import schemas
            problems = schemas.findings(raw, schemas.BLOB, where=str(path))
            if problems:
                raise ContractError("; ".join(problems))
            self._blob_cache[name] = raw
        return self._blob_cache[name]

    def blob_sequences(self, name: str) -> List[tuple[str, List[Dict[str, Any]]]]:
        """Return a blob's sequences as (name, raw steps) in event order."""
        blob = self.blob(name)
        return [
            (seq_name, blob["sequences"][seq_name])
            for seq_name in blob["event_list"]
        ]
