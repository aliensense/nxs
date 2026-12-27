# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera connector as the description's ports and rows. A package states its connectors in
`host.yaml`'s `connectors`, or names in `discover` the pattern whose matches on the machine are its
connectors, each `cam<n>` by its alias, with one set of rows.

A row's value in `host.yaml` gives its form: one value is a row of that value alone, a list of words an
enum of the words' codes labelled by the words, a list of sizes `[width, height]` an enum of the sizes'
values labelled `<width>x<height>`, and a list of numbers an enum of the numbers, or a span from its first
to its last for a suffix of `SPANS`."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Mapping, Sequence

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import PIXEL_PHASES
from nxs.records.parameters import Parameter
from nxs.records.ports import CLOCK_MODE_LABELS
from nxs.records.present import RowPresentation

#: Who drives the NXS Hub behind a connector, by the `<connector>_driver` row's value: nxs, or a kernel
#: driver that owns the SerDes while nxs writes nothing.
DRIVERS = ("nxs", "kernel")
#: The words a labelled row takes, by the row's suffix, each word's code its place in the tuple, or the
#: code the mapping gives it.
WORDS: Mapping[str, Any] = {
    "driver": DRIVERS,
    "clock": CLOCK_MODE_LABELS,
    "phases": PIXEL_PHASES,
    "data_type": {name: code for name, code in vars(NxsMap.Csi2DataType).items() if name.isupper()},
}
#: The suffixes whose list of two numbers is a span, each with its unit and whether its default is the
#: span's ceiling (else its floor): the lane rate runs at its ceiling unless a declaration pins it, and no
#: embedded channel and no stated pixel clock is the floor.
SPANS: Mapping[str, tuple[str, bool]] = {"rate": ("Mbps", True), "embedded": ("", False), "pclk": ("kHz", False)}
#: The suffixes whose list is of sizes, `[width, height]` each, which the tables read by `size_of`.
SIZED = ("isp_sizes",)
#: The unit of a row that is no span, by its suffix.
UNITS: Mapping[str, str] = {"frame_gap": "us"}
#: The bits a size's height takes in its value, the width above them.
SIZE_SHIFT = 16


@dataclasses.dataclass(frozen=True)
class Connector:
    """One connector: its name, its bus by alias, its rows by the row's suffix, the facts its boot templates
    take, and its stream places."""

    name: Any
    bus: Any
    rows: Mapping[str, Any]
    boot: Mapping[str, Any]
    streams_max: Any


def rows_of(connector) -> tuple[Parameter, ...]:
    """The description's rows of `connector`, each `<connector>_<suffix>`."""
    return tuple(_row(f"{connector.name}_{suffix}", suffix, value) for suffix, value in connector.rows.items())


def discovered(pattern: str, machine: Path) -> tuple[str, ...]:
    """The connectors `pattern` finds on the machine rooted at `machine`, by name."""
    found = Path(machine).joinpath(pattern.lstrip("/"))
    if not found.parent.is_dir():
        return ()
    return tuple(sorted(path.name.rsplit("-", 1)[-1] for path in found.parent.glob(found.name)))


def _row(name: str, suffix: str, value: Any) -> Parameter:
    if suffix in SPANS and isinstance(value, list):
        return _span(name, suffix, value)
    values = value if isinstance(value, list) else [value]
    codes = tuple(_code(suffix, v) for v in values)
    labelled = isinstance(value, list) and not isinstance(values[0], int)
    unit = UNITS.get(suffix, "")
    return Parameter(name=name, unit=unit, id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.RUN,
                     values=codes, default=codes[0] if labelled else max(codes), is_range=False,
                     present=RowPresentation(unit=unit, exponent=0,
                                             labels=tuple(_label(v) for v in values) if labelled else None))


def _code(suffix: str, value: Any) -> int:
    """A row value's code: a word's by the suffix's words, a size's `<width>` above `<height>`."""
    if isinstance(value, str):
        words = WORDS[suffix]
        return int(words[value]) if isinstance(words, Mapping) else words.index(value)
    if isinstance(value, list):
        return (int(value[0]) << SIZE_SHIFT) | int(value[1])
    return int(value)


def _label(value: Any) -> str:
    return value if isinstance(value, str) else f"{value[0]}x{value[1]}"


def _span(name: str, suffix: str, value: Sequence[int]) -> Parameter:
    unit, ceiling = SPANS[suffix]
    floor, top = int(value[0]), int(value[-1])
    return Parameter(name=name, unit=unit, id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.APPLY,
                     values=(floor, top, 1), default=top if ceiling else floor, is_range=True,
                     present=RowPresentation(unit=unit, exponent=0))
