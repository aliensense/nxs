# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The capture-side facts of a sensor for the host's capture table. A
table row that states no line length or top rate takes them from the
pod-program mode of its geometry and depth, by the laws the caller hands
over: the line length from the mode's line in the family's clock
(`line_length`, `line_clock_hz`) counted in the table's pixel clock, the
top rate from the mode's own ceiling or one camera's lane law on the
port's lanes, whichever is lower, and the default rate FPS_DEFAULT, never
past the mode's own ceiling. No declared rate enters a row: the rate a
port runs is a run-time row, so a booted table holds across every rate. A
stated value stands: a part whose laws state no line, or a mode without a
program, says its own."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from nxs.finding import InfeasibleConfig
from nxs.records.fields import ContractError

from .timing import FPS_DEFAULT


def _program_mode_for(facts, entry: Dict[str, Any]) -> Optional[str]:
    """The pod-program mode a table row describes, by geometry and depth."""
    key = (int(entry["width"]), int(entry["height"]), int(entry["bit_depth"]))
    for name in facts.program_modes():
        geo = facts.modes[name].get("geometry") or {}
        if (int(geo.get("width", 0)), int(geo.get("height", 0)),
                int(geo.get("bit_depth", 0))) == key:
            return name
    return None


def _call(fn, *args, **kwargs):
    """Call a family law with the keyword arguments it takes."""
    import inspect
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, **kwargs)
    return fn(*args, **{k: v for k, v in kwargs.items() if k in params})


def _line(laws, mode: str) -> Optional[Tuple[int, int]]:
    """`(length, clock_hz)`: the line `mode` runs as the laws state it, in
    cycles of the clock that counts it; None for laws that state no line
    for the mode."""
    line = getattr(laws, "line_length", None)
    length = line(mode) if line is not None else None
    if length is None:
        return None
    return int(length), int(laws.line_clock_hz())


def derived_rows(lane_law: Optional[Callable[[int, Any], float]], facts, laws,
                 lanes: Optional[int] = None) -> List[Dict[str, Any]]:
    """The facts file's `capture.table` with every row's `line_length`,
    `max_fps` and `default_fps` in place, for a port of `lanes` CSI lanes
    under `lane_law`, the lane law of the block on the port for one camera
    (`lane_ceiling(lanes, contract)`, None for none),
    by `laws`, the laws of the facts file's sensor as the caller binds them:
    what a row states stands, the rest is derived from the pod-program mode
    of its geometry (a row with neither and no such mode is refused by
    name). The line length is the mode's line in the laws' clock counted at
    the table's pixel clock. The top rate is the mode's own ceiling (the
    family's datasheet frame at the mode's line) or one camera's lane law
    on the lanes, whichever is lower, and the ceiling alone without lanes
    or without the NXS Hub's lane law (a port without an NXS Hub); the
    default is FPS_DEFAULT, never above the top nor, on a frame law, the
    mode's own ceiling, and a table-only part's stated rate is its only
    rate. A pod's trailer carries the family's ceiling where the yaml
    states no top rate: a host derives that row as the tree's is derived,
    so every host books the same frame."""
    cap = facts.raw("capture") or {}
    lanes_law = _LaneLaw(lane_law if lanes is not None else None, lanes)
    rows: List[Dict[str, Any]] = []
    for entry in cap.get("table") or []:
        mode = _program_mode_for(facts, entry)
        # A row no pod program runs never streams, so the table books none
        # for it.
        if mode is not None:
            rows.append(_derived_row(entry, mode, facts, laws, lanes_law, cap))

    return rows


class _LaneLaw(NamedTuple):
    """One camera's lane law of the block on the port and the port's lanes;
    no law for a port without lanes or without an NXS Hub."""

    law: Optional[Callable[[int, Any], float]]
    lanes: Optional[int]


def _ceiling(facts, laws, mode: str) -> float:
    """The mode's free-run ceiling: the law's datasheet frame at the mode's
    line, at the resolution the trailer carries a rate."""
    try:
        return round(float(_call(laws.fps_ceiling, mode)), 3)
    except InfeasibleConfig as exc:
        raise ContractError(f"{facts.name}: no top rate for {mode}: {exc}") from exc


def _derived_row(entry: Dict[str, Any], mode: str, facts, laws, lane_law: _LaneLaw,
                 cap: Dict[str, Any]) -> Dict[str, Any]:
    """One table row of pod-program mode `mode` with what it does not state
    derived (`derived_rows`)."""
    row = dict(entry)
    line = _line(laws, mode)
    derivable = line is not None
    if _trailer_rate(row, mode, facts, laws, derivable):
        # The trailer's rate for a row its yaml leaves to the laws.
        del row["max_fps"]
    _refuse_underived(row, entry, facts, derivable)
    if "line_length" not in row:
        length, clock_hz = line
        row["line_length"] = round(length * int(cap["pix_clk_hz"]) / clock_hz)
    if "max_fps" not in row:
        row["max_fps"] = _top_rate(mode, facts, laws, lane_law)
    if "default_fps" not in row:
        row["default_fps"] = _default_rate(row, mode, facts, laws, derivable)

    return row


def _trailer_rate(row: Dict[str, Any], mode: str, facts, laws, derivable: bool) -> bool:
    """Whether a pod trailer's row carries the family's ceiling as its top
    rate, where its yaml states none."""
    return (facts.from_pod and derivable and "max_fps" in row
            and float(row["max_fps"]) == _ceiling(facts, laws, mode))


def _refuse_underived(row: Dict[str, Any], entry: Dict[str, Any], facts, derivable: bool) -> None:
    """Refuse a row that leaves its line or top rate to laws that state no
    line for its mode."""
    missing = [k for k in ("line_length", "max_fps") if k not in row]
    if missing and not derivable:
        raise ContractError(
            f"{facts.name}: capture row {entry['width']}x{entry['height']} "
            f"RAW{entry['bit_depth']} states no {', '.join(missing)} and no "
            f"NXS Pod program mode derives them")


def _top_rate(mode: str, facts, laws, lane_law: _LaneLaw) -> float:
    """The mode's own ceiling, or one camera's lane law on the port's lanes
    where it is lower: the top rate never passes a rate the sensor never
    runs."""
    if lane_law.law is None:
        return _ceiling(facts, laws, mode)

    return round(min(float(lane_law.law(int(lane_law.lanes), laws.export_mipi_contract(mode))),
                     _ceiling(facts, laws, mode)), 3)


def _default_rate(row: Dict[str, Any], mode: str, facts, laws, derivable: bool) -> float:
    """FPS_DEFAULT, never past the row's top rate nor, on a frame law, the
    mode's own ceiling; a table-only part's top rate is its only rate."""
    if not derivable:
        return float(row["max_fps"])
    rate = float(FPS_DEFAULT)
    if hasattr(laws, "frame_length"):
        # A mode on a frame law never defaults past its own ceiling.
        rate = min(rate, _ceiling(facts, laws, mode))

    return min(float(row["max_fps"]), rate)
