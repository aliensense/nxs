# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The timing laws a declared fps is judged by, shared by `up`, `check`
and `set`: the free-run range, the rates frame sync takes, and the frame
gap the host's connector takes whole, read on a root's views. The lanes a connector runs
one head on (`port_lanes`) and the refusal of a mode that drives another
count (`lane_refusal`) are `up`'s and the dry compose's alike."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap
from nxs.blocks import Refused
from nxs.roots import RootView

PortType = NxsMap.PortType

#: The rate a port runs at when its declaration names none: a frame sync's
#: generator, a free-running link (inside its lawful range), and the
#: default of the port's capture table rows.
FPS_DEFAULT = 30.0


@dataclass(frozen=True)
class RateRange:
    """The free-run rates a mode may run at in a port: the laws' floor and
    ceiling; ``binds`` names the law that sets the ceiling, ``floor_row``
    the host's row that raises the floor where one does
    (`floor_from_gap`)."""

    floor: float
    ceiling: float
    binds: str
    floor_row: Optional[str] = None

    #: Rates this close to an end (relative) are inside: a declared rate is
    #: a decimal, the ends are the law's floats.
    TOLERANCE = 1e-6

    def contains(self, fps: float) -> bool:
        slack = self.TOLERANCE * max(self.ceiling, 1.0)
        return self.floor - slack <= float(fps) <= self.ceiling + slack

    def shown(self) -> Tuple[float, float]:
        """The ends to the hundredth and inside the range, the floor rounded
        up and the ceiling down, so a rate copied from them is one the range
        takes."""
        return shown_rate(self.floor, up=True), shown_rate(self.ceiling)

    def text(self) -> str:
        """`20–60 fps` (whole rates without decimals), the ends as `shown`."""
        return "–".join(_rate_text(end) for end in self.shown()) + " fps"

    def whole(self) -> Tuple[int, int]:
        """The lowest and the highest whole rate inside the range, the
        rates a refusal names."""
        slack = self.TOLERANCE * max(self.ceiling, 1.0)
        return math.ceil(self.floor - slack), math.floor(self.ceiling + slack)

    def ends(self) -> Tuple[float, int]:
        """The lowest and the highest rate a refusal names: the whole rates
        inside the range (`whole`), the floor a host's row sets as `shown`."""
        low, high = self.whole()
        return (self.shown()[0] if self.floor_row else low), high

    def basis(self, where: str = "") -> str:
        """What sets the range, as a refusal names it: the law that binds its
        ceiling, `where` it binds, and the host's row that sets its floor."""
        floor = f", its floor set by {self.floor_row}" if self.floor_row else ""
        return f"the {self.binds} law's range{where}{floor}"


#: The decimals a rate in hundredths is rounded to before `shown_rate`
#: rounds it to a whole hundredth: a rate that lands on one stays on it.
SHOWN_DIGITS = 6


def shown_rate(fps: float, up: bool = False) -> float:
    """A rate to the hundredth as a person reads it, rounded down (up with
    `up`)."""
    scaled = round(float(fps) * 100, SHOWN_DIGITS)
    return (math.ceil(scaled) if up else math.floor(scaled)) / 100


def _rate_text(fps: float) -> str:
    return f"{fps:.10g}" if float(fps).is_integer() else f"{fps:.2f}"


def _floored(rates: RateRange, lowest: float, row: str) -> RateRange:
    """`rates` from `lowest` where that lies above their floor, the row `row` then named as `floor_row`."""
    if lowest <= rates.floor:
        return rates
    return replace(rates, floor=lowest, floor_row=row)


def _lowest_rate(window_ns: float, limit_ns: int) -> float:
    """The rate whose frame is `window_ns` of readout and `limit_ns` of gap,
    to the hundredth and rounded up, so the rate copied from a line is one the row takes."""
    return math.ceil(round(1e11 / (window_ns + limit_ns), 6)) / 100


def frame_cut(gap: Tuple[str, Optional[int]], window_ns: Optional[float], rate: float,
              where: str) -> Optional[Tuple[str, str]]:
    """The refusal's line of a frame at `rate` whose gap after its readout window of `window_ns` is
    past the host's frame gap row `gap` (row, microseconds), headed by `where`, and the lowest rate
    the row takes whole. The test is exact, never the rounded rate a line prints. None where the
    row takes the frame whole, the host states no such row, or the camera's laws state no V_TR."""
    row, gap_us = gap
    if gap_us is None or window_ns is None or not rate or 1e9 / rate - window_ns <= gap_us * 1000:
        return None
    return _gap_line(where, rate, window_ns, row, gap_us)


def floor_from_gap(gap: Tuple[str, Optional[int]], window_ns: Optional[float],
                   rates: Optional[RateRange]) -> Optional[RateRange]:
    """`rates`, a link's laws' range, from the lowest rate the host's frame gap row `gap` (row,
    microseconds) takes whole after a readout window of `window_ns` where that lies above their
    floor, the row then named as `floor_row`; `rates` itself where the host states no such row or
    the camera's laws state no V_TR."""
    row, gap_us = gap
    if rates is None or gap_us is None or window_ns is None:
        return rates
    return _floored(rates, _lowest_rate(window_ns, gap_us * 1000), row)


def _gap_line(where: str, rate: float, window_ns: float, row: str, gap_us: int) -> Tuple[str, str]:
    """The refusal's line of a frame at `rate` whose gap after its readout window of `window_ns` is past
    the host's row `row` of `gap_us`, headed by `where`, and the lowest rate the row takes whole."""
    gap_ns = 1e9 / rate - window_ns
    lowest = f"{_lowest_rate(window_ns, gap_us * 1000):g}"
    return (f"{where}: {rate:g} fps leaves {gap_ns / 1e6:.2f} ms between frames after a "
            f"{window_ns / 1e6:.2f} ms readout, past {row}'s {gap_us / 1000:g} ms, and the capture stack cuts "
            f"the start of every frame; {lowest} fps is the lowest rate it takes whole"), lowest


class SyncRates(NamedTuple):
    """The whole rates frame sync runs a port's cameras at, in fps, from the lowest rate its host's
    frame gap row takes whole, and the laws' refusal where they run the cameras' modes at no rate."""

    rates: Tuple[float, ...] = ()
    refusal: Optional[str] = None


def rates_from_gap(windows: Mapping[str, Optional[float]], gap_us: Optional[int],
                   rates: Sequence[int]) -> List[float]:
    """`rates` from the lowest rate every link of `windows` runs whole at, that rate first: the frame
    whose gap after its readout window (link -> ns, None for a camera whose laws state no V_TR) is
    `gap_us`, the host's frame gap row; `rates` themselves where the host states no such row."""
    return _from_floor([None if gap_us is None or window is None else _lowest_rate(window, int(gap_us) * 1000)
                        for window in windows.values()], list(rates))


def _from_floor(floors: List[Optional[float]], rates: List[int]) -> List[float]:
    """`rates` from the highest of `floors`, that rate first where it falls between two."""
    floor = max((rate for rate in floors if rate is not None), default=None)
    if floor is None or not rates or rates[0] >= floor:
        return list(rates)
    return [floor, *(rate for rate in rates if rate > floor)] if floor <= rates[-1] else []


# ── the frame gap on a root's views ──────────────────────────────────────
#
# The frame gap read through the root (`RootView`) and the camera family's
# view of it (`port`, a `nxs.camera.port.PortView`, which the DSL's layer
# reads and does not import): the owner's `<connector>_frame_gap` row of the
# connector the root takes, and each link's readout window, which the laws
# of the block the connector takes state (`windows`, link -> ns, None for a
# camera whose laws state no V_TR).

def gap_row(view: RootView) -> Tuple[str, Optional[int]]:
    """The owner's frame gap row of the root's connector, as a declaration names it, and its value in
    microseconds: the composed value, else the row's default; None where the owner states no such row."""
    owner = view.node(view.root.owner)
    name = f"{view.root.port}_frame_gap"
    stated = owner.values.get(name, next((row.default for row in owner.description.rows if row.name == name), None))
    return f"{view.root.owner}.{name}", None if stated is None else int(stated)


def port_lanes(drives: Optional[int], stated: Optional[int], offered: Sequence[int], default: int,
               booted: Optional[int] = None) -> int:
    """The lanes a connector runs its one head on: the count its owner's lanes row states, else the
    count the head's mode drives (`drives`) where the row offers it, else the booted tree's, else
    the row's default."""
    if stated is not None:
        return stated
    if drives is not None and drives in offered:
        return drives
    return booted or default


def lane_refusal(facts: Any, mode: str, lanes: int, row: str, offered: Sequence[int],
                 others: Mapping[str, Sequence[int]]) -> Optional[Tuple[str, List[str]]]:
    """The refusal of a head whose `mode` drives other lanes than the `lanes` its connector runs: the
    fact with both counts, then as alternatives each other count the connector's lanes row (`row`,
    offering `offered`) takes that a mode of the head drives, and each other connector of the host
    (`others`) whose row offers the count `mode` drives. None where the mode drives `lanes`."""
    drives = mode_lanes(facts, mode)
    if drives == lanes:
        return None
    driven = {mode_lanes(facts, other) for other in facts.modes}
    counts = [f"the host's {row}: {count}" for count in offered if count != lanes and count in driven]
    moves = [f"the host's {connector} receives {drives} lanes" for connector, taken in sorted(others.items())
             if drives in taken]
    return f"{facts.compatible} {mode} drives {drives} lanes and the port receives {lanes}", counts + moves


def connector_lanes(description: Any) -> Dict[str, Tuple[int, ...]]:
    """Each connector `description` states a lanes row for (`<connector>_lanes`), with the counts
    that row offers."""
    rows = {row.name: row for row in description.rows}
    return {port.name: tuple(int(v) for v in rows[f"{port.name}_lanes"].values) for port in description.ports
            if port.type == PortType.CONNECTOR and f"{port.name}_lanes" in rows}


def mode_lanes(facts: Any, mode: str) -> int:
    """The lanes the head drives in `mode`."""
    return int(facts.modes[mode]["geometry"]["lanes"])


def gap_refusals(view: RootView, port: Any, windows: Mapping[str, Optional[float]],
                 rates: Mapping[str, float], synced: bool = False, retry: Optional[str] = None) -> List[Refused]:
    """A refusal for each link of `rates` (link -> fps, the pulse's under frame sync, `synced`) whose
    frame leaves a longer gap after its readout window than the owner's frame gap row takes, each at
    the place that states its rate: the NXS Hub's `sync_fps` under frame sync, else the camera's
    `fps`. Its alternative is `retry` (a command, `{fps}` in it) at the lowest rate the link runs
    whole, else that rate at that place."""
    found = []
    for link in (link for link in port.links if link.name in rates):
        cut = frame_cut(gap_row(view), windows.get(link.name), float(rates[link.name]),
                        f"{view.root.port}/{link.name}")
        if cut is not None:
            holder = port.nxs_hub if synced else link.camera
            place = f"nodes.{holder.node}.parameters.{'sync_fps' if synced else 'fps'}"
            found.append(Refused(cut[0], [retry.format(fps=cut[1]) if retry else f"{place}: {cut[1]}"]))
    return found


def refuse_gap(view: RootView, port: Any, windows: Mapping[str, Optional[float]], rates: Mapping[str, float],
               synced: bool = False, retry: Optional[str] = None) -> None:
    """Refuse every link the owner's frame gap row refuses (`gap_refusals`) in one pass: the first, each
    further one in its `also`."""
    found = gap_refusals(view, port, windows, rates, synced, retry)
    if found:
        found[0].also = tuple(found[1:])
        raise found[0]
