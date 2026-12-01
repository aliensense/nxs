# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What a block's parameters offer a declaration at this point of the graph: the
values each row takes from its description, narrowed by the block's own
`options(view)` and by the provider registered for its compatible, and the
refusal for a value outside them. `check`, `describe` and the seed writer
ask the same function."""

from __future__ import annotations

import dataclasses
import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks
from nxs._generated_constants import NxsDriverImage
from nxs.blocks import Peer
from nxs.description import Description, display, named_values, offered, present, unit_of

ParamKind = NxsDriverImage.ParamKind


@dataclasses.dataclass(frozen=True)
class Option:
    """What one row offers: the served values it admits here, or a span
    `(lo, hi, step)`, whether a declaration may set it at all, and the
    finding that says why not or why the values narrowed."""

    values: Optional[Tuple[int, ...]] = None
    span: Optional[Tuple[int, int, int]] = None
    applicable: bool = True
    finding: Optional[str] = None

    def admits(self, raw: int) -> bool:
        if self.values is not None:
            return int(raw) in self.values
        if self.span is not None:
            lo, hi, step = self.span
            return lo <= int(raw) <= hi and (int(raw) - lo) % max(1, step) == 0
        return True


def common_span(spans: Sequence[Tuple[int, int, int]]) -> Optional[Tuple[int, int, int]]:
    """The values every span `(lo, hi, step)` admits, as one span. Each
    span's grid runs from its own low end, so the common grid steps by the
    steps' least common multiple, from its first value inside the
    narrowest ends. None for no span, and where no value lies on every
    grid between those ends."""
    spans = [(int(lo), int(hi), max(1, int(step))) for lo, hi, step in spans]
    if not spans:
        return None
    base, modulus = spans[0][0], spans[0][2]
    for first, _hi, step in spans[1:]:
        shared = math.gcd(modulus, step)
        if (first - base) % shared:
            return None
        # The multiple of the grid so far that lands on this span's grid too.
        reduced = step // shared
        turns = ((first - base) // shared * pow(modulus // shared, -1, reduced) % reduced
                 if reduced > 1 else 0)
        base, modulus = base + modulus * turns, modulus * reduced
    lo, hi = max(span[0] for span in spans), min(span[1] for span in spans)
    start = lo + (base - lo) % modulus
    if start > hi:
        return None
    return start, start + (hi - start) // modulus * modulus, modulus


@dataclasses.dataclass(frozen=True)
class BlockView:
    """One block as the hook sees it: its description, the served values its
    declaration states by parameter name, its peers by its own port, and
    `declaration`, the camera port the block's chain shapes as the camera laws
    take it (None off a camera chain, and where the host cannot shape the
    port). A hook reads another block as a `Peer` through a connection
    (`peer_view`, `along`). `rig`, the view of any other node by name, is
    the loader's (None for a block seen alone)."""

    description: Description
    declared: Mapping[str, int] = dataclasses.field(default_factory=dict)
    peers: Mapping[str, Tuple[Peer, ...]] = dataclasses.field(default_factory=dict)
    node: str = ""
    rig: Optional[Callable[[str], "BlockView"]] = None
    declaration: Optional[Callable[[], Any]] = None

    def port(self):
        """The camera port the block's chain shapes, None without one."""
        return self.declaration() if self.declaration is not None else None

    def peer_view(self, port: str) -> Optional[Peer]:
        """The block connected to `port`, the first where several are, None
        without one."""
        peers = self.peers.get(port) or ()
        return peers[0] if peers else None

    def along(self, port: str, next_port: Callable[[Description], str], hops: int) -> Tuple[Peer, ...]:
        """The blocks a chain of connections reaches from `port`, `hops` at
        most: the block connected to `port`, then at each block the one connected to
        the port `next_port` names on its description, no block twice. The
        loader schedules the connections; the hook takes each block as a `Peer`."""
        out: List[Peer] = []
        seen = {self.node}
        view: Optional[BlockView] = self
        name = port
        for _hop in range(hops):
            peer = next((p for p in view.peers.get(name, ()) if p.node not in seen), None)
            if peer is None:
                break
            out.append(peer)
            seen.add(peer.node)
            view = self.rig(peer.node) if self.rig is not None else None
            if view is None:
                break
            name = next_port(view.description)
        return tuple(out)

    def value(self, row: str) -> int:
        """The served value declared for a row, else the row's default."""
        return int(self.declared.get(row, self.description.row(row).default))


Provider = Callable[[BlockView], Mapping[str, Option]]
#: The hook: a block's own options by its compatible.
_PROVIDERS: Dict[str, Provider] = {}


def register(compatible: str, provider: Provider) -> None:
    """Register the options a block's code narrows, by the block's
    compatible: an NXS Hub's deserializer (`acme,des1`), a sensor's, or a host
    package's name."""
    _PROVIDERS[compatible] = provider


def provider_for(description: Description) -> Optional[Provider]:
    """The provider the block's code registered by its compatible, None
    for a block whose description alone states its options."""
    return _PROVIDERS.get(description.type)


def static_options(view: BlockView) -> Dict[str, Option]:
    """Every row's option from the description alone: an enum's values or a
    range's span, with a read-only row and the stream row inapplicable."""
    out: Dict[str, Option] = {}
    for row in view.description.rows:
        if row.kind == ParamKind.GATE:
            out[row.name] = Option(applicable=False, finding="the run state, which no declaration sets")
        elif row.is_read_only:
            out[row.name] = Option(applicable=False, finding="read-only, the device serves it")
        elif row.is_range:
            out[row.name] = Option(span=(row.values[0], row.values[1], row.values[2]))
        else:
            out[row.name] = Option(values=tuple(row.values))
    return out


class BlockUnfound(LookupError):
    """The block of a view's type cannot be found: the claim of its type
    raised (`blocks.find`), as a pack whose hooks do not load makes it. Its
    text is the raised text, and `problem` what was raised."""

    def __init__(self, problem: Exception):
        super().__init__(str(problem))
        self.problem = problem


def options_for(view: BlockView) -> Dict[str, Option]:
    """Every row's option here: the static ones, each overridden by the
    options of the block an installed package offers for the type
    (`blocks.find`), then by the provider registered for it. BlockUnfound
    where the claim of the type raised."""
    out = static_options(view)
    try:
        block = blocks.find(view.description.type)
    except Exception as exc:        # noqa: BLE001 (a claimed refusal is whatever its resolver raised)
        raise BlockUnfound(exc) from exc
    if block is not None:
        out.update(block.options(view))
    provider = provider_for(view.description)
    if provider is not None:
        out.update(provider(view))
    return out


def judge(view: BlockView, options: Mapping[str, Option], name: str, raw: int) -> Optional[str]:
    """The refusal for `raw` declared on row `name`, None when the options
    admit it: a fact, then the values offered."""
    try:
        row = view.description.row(name)
    except KeyError:
        names = ", ".join(r.name for r in view.description.rows) or "none"
        return f"{name} is no row of {view.description.type}: its rows are {names}"
    option = options.get(name) or Option()
    if not option.applicable:
        return f"{name} is not declared: {option.finding}"
    if option.admits(raw):
        return None
    unit = unit_of(row)
    # A row named by its unit (a camera's `fps`) states the unit once, after the values offered.
    stated = unit and unit != name and not present(row).labels
    shown = f"{display(row, raw)}{' ' + unit if stated else ''}"
    why = f"; {option.finding}" if option.finding else ""
    return f"{name} {shown} is not offered: {offered(row, option.values, option.span)}{why}"


def nearest(row, option: Optional[Option], raw: int, count: int = 2) -> List[str]:
    """What to declare in place of `raw` on `row`, `<row>: <value>` each:
    `drop the key` where the row is not declared here, a named row's names,
    else the `count` admitted values nearest `raw`."""
    if option is not None and not option.applicable:
        return ["drop the key"]
    values = option.values if option is not None else None
    span = option.span if option is not None else None
    if values is None:
        values = named_values(row, span)
    if values is None and span is None:
        if row.is_range:
            span = (row.values[0], row.values[1], row.values[2])
        else:
            values = tuple(row.values)
    if values is not None:
        picks = (list(values)[:8] if present(row).labels
                 else sorted(sorted(values, key=lambda v: (abs(v - raw), v))[:count]))
    else:
        lo, hi, step = span
        picks = [lo + (min(max(int(raw), lo), hi) - lo) // max(1, step) * max(1, step)]
    return [f"{row.name}: {display(row, v)}" for v in picks]


__all__ = ["BlockUnfound", "BlockView", "Option", "Peer", "Provider", "common_span", "judge", "nearest",
           "options_for", "provider_for", "register", "static_options"]
