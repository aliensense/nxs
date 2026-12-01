# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera connector's lane rate row, stated for a connector whose receiver is not known, so
it states the widest rate a CSI connection takes."""

from __future__ import annotations

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.parameters import Parameter
from nxs.records.present import RowPresentation

#: The lane rate a CSI lane carries in Mbps, floor and ceiling: the span a
#: connector states whose receiver the host does not know.
CSI_LANE_MBPS = (80, 2500)


def rate_row(connector: str) -> Parameter:
    """A camera connector's lane rate row, `<connector>_rate`: any rate a CSI
    lane carries (`CSI_LANE_MBPS`), so an NXS Hub's rate runs unless the
    declaration pins the connector's. It stands beside the HOST image, as a
    serial port's rate row does (`nxs.personality.buses.baud_row`): an image declares
    `MAX_PARAMS` rows at most, which a third row a connector would fill at
    six connectors."""
    floor, ceiling = CSI_LANE_MBPS
    return Parameter(name=f"{connector}_rate", unit="Mbps", id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.RUN,
                     values=(floor, ceiling, 1), default=ceiling, is_range=True,
                     present=RowPresentation(unit="Mbps", exponent=0))


__all__ = ["CSI_LANE_MBPS", "rate_row"]
