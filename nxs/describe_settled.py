# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What `describe` shows of what a root's compose settled at each member's
own ports (`roots.Composed.attributes`): one text line with the count and
the generation, counted over the entries, one per value. A value comes
from the composed root alone, never from the declaration, and under the
name the family that settled it states; the printer knows no family."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from nxs import generations, roots


def settled_entries(composed: roots.Composed) -> List[Dict[str, Any]]:
    """One entry per settled value, `node`, `port`, `name` and `value`, the
    members in the root's order and each port's values in the order its
    family settled them. A member or a port with nothing settled has none."""
    return [{"node": node, "port": port, "name": name, "value": value}
            for node, by_port in composed.attributes.items()
            for port, values in by_port.items()
            for name, value in values.items()]


def settled_line(port: str, entries: List[Dict[str, Any]], generation: int) -> str:
    """The text's one line for `entries`: how many values `generation`
    settled for `port`'s root, and that `--json` lists them."""
    count = len(entries)
    return f"{port} settled: {count} value{'' if count == 1 else 's'} of generation {generation} (--json lists them)"


def lines(generation: Optional[generations.Generation]) -> Dict[str, str]:
    """The settled line of each root of `generation` that settled a value, by the root's name; {} for no
    generation."""
    if generation is None:
        return {}
    said = {name: settled_entries(generation.root(name)) for name in generation.roots()}

    return {name: settled_line(name, entries, generation.id) for name, entries in said.items() if entries}


__all__ = ["lines", "settled_entries", "settled_line"]
