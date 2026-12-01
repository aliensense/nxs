# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The records a device serves in its own trailer, the last of its
description: its ports (`PORTS`), the programs an owner runs on it
(`ENTRIES`) and the output values its door serves (`VALUES`). A live
device's description reads them from its door; the tool describes a pod or
an NXS Module from these when none answers. They mirror the records the
device's firmware serves, and a pod serves the same bytes. A module's port
rows are the tool's statement until its firmware serves them."""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.graph import ENTRIES, encode_entries
from nxs.records.fields import PIXEL_PHASES, PORTS, data_type_code
from nxs.records.parameters import Parameter, fixed_row, named_row
from nxs.records.present import RowPresentation
from nxs.records.ports import Port, encode_ports
from nxs.records.values import VALUES, Value, encode_values

PortType, PortDirection = NxsMap.PortType, NxsMap.PortDirection
TrailerRecord = NxsDriverImage.TrailerRecord


def _port(name: str, kind: str, direction: str) -> Port:
    return Port(name, getattr(PortType, kind), getattr(PortDirection, direction))


#: An NXS Pod's ports: the serializer's connector and the head's, each with its lines, the
#: mikroBUS socket, the CAN bus, the serial link, and the `alive` value its door serves.
POD_PORTS: Tuple[Port, ...] = tuple(_port(*p) for p in (
    ("ser", "CONNECTOR", "BUS"), ("ser.csi", "CSI_SENSOR", "OUTPUT"), ("ser.i2c", "I2C", "INPUT"),
    ("ser.trigger", "GPIO", "INPUT"),
    ("head", "CONNECTOR", "BUS"), ("head.csi", "CSI_SENSOR", "INPUT"), ("head.i2c", "I2C", "OUTPUT"),
    ("head.reset", "GPIO", "OUTPUT"), ("head.trigger", "GPIO", "OUTPUT"),
    ("mikrobus", "CLICK", "BUS"), ("can", "CYPHAL_CAN", "BUS"), ("serial", "CYPHAL_SERIAL", "INPUT"),
    ("alive", "VALUE", "OUTPUT")))
#: An NXS Pod's own programs by the value that selects each: storing the image the step names
#: and replacing its build. The camera personality's actions take the values below them.
POD_ENTRIES = {6: "upload", 7: "firmware"}
#: An NXS Pod's output values, header cells of its own door: `alive`, its door's `STATE`, and
#: `probe`, its door's `PROBE`, the verdict of the sampling personality's probe.
POD_VALUES: Tuple[Value, ...] = (Value("alive", int(NxsMap.MapReg.STATE), 0, 8),
                                 Value("probe", int(NxsMap.MapReg.PROBE), 0, 8))

#: An NXS Module's ports: the `mezz` connector the NXS Hub's joins, the `csi` connector a
#: head's adapter joins, so it runs a camera personality, its serial link, its CAN bus, its
#: USB port, and `i2c`, the bus of its own a host masters to reach its map as a device.
MODULE_PORTS: Tuple[Port, ...] = tuple(_port(*p) for p in (
    ("mezz", "CONNECTOR", "BUS"), ("mezz.csi", "CSI", "INPUT"), ("mezz.i2c", "I2C", "BUS"),
    ("mezz.reset", "GPIO", "OUTPUT"), ("mezz.trigger", "GPIO", "OUTPUT"),
    ("csi", "CONNECTOR", "BUS"), ("csi.csi", "CSI_SENSOR", "INPUT"), ("csi.i2c", "I2C", "OUTPUT"),
    ("csi.reset", "GPIO", "OUTPUT"), ("csi.trigger", "GPIO", "OUTPUT"),
    ("serial", "CYPHAL_SERIAL", "INPUT"), ("can", "CYPHAL_CAN", "BUS"), ("usb", "USB", "OUTPUT"),
    ("i2c", "I2C", "INPUT")))
#: The limits of an NXS Module's `mezz.csi` receiver, named as a host's connector names its own:
#: the lanes it runs, the lane rate its capture is proven at and the virtual channels it captures.
#: A connection into `mezz.csi` solves against them (`description.solve`).
MODULE_PORT_ROWS: Tuple[Parameter, ...] = (fixed_row("mezz_lanes", 2), fixed_row("mezz_rate", 2400, unit="Mbps"),
                                           fixed_row("mezz_vcs", 2))


def _span(name: str, floor: int, ceiling: int) -> Parameter:
    """A row that takes `floor` to `ceiling`, a limit its facts fix."""
    return Parameter(name=name, unit="", id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.RUN,
                     values=(floor, ceiling, 1), default=floor, is_range=True,
                     present=RowPresentation(unit="", exponent=0))


#: The suffixes of the rows an NXS Module's capture is judged by, each `mezz_<suffix>`.
MODULE_CAPTURE = ("data_type", "phases", "formats", "width", "height")
#: The frames an NXS Module's `mezz.csi` receiver captures, named as a host's connector names its capture
#: rows (`nxs.host.table.HostRows`): RAW10 alone, each of the four Bayer phases, one format for both
#: streams, and a frame from 96x32 up to 2688 wide and 4094 high.
MODULE_CAPTURE_ROWS: Tuple[Parameter, ...] = (
    fixed_row("mezz_data_type", data_type_code("RAW10"), label="RAW10"), named_row("mezz_phases", PIXEL_PHASES),
    fixed_row("mezz_formats", 1), _span("mezz_width", 96, 2688), _span("mezz_height", 32, 4094))
#: The rows a device's own records state of its ports, by the records' name in `description_pod.POD_TYPES`.
PORT_ROWS: Dict[str, Tuple[Parameter, ...]] = {"module_records": MODULE_PORT_ROWS + MODULE_CAPTURE_ROWS}


def pod_records() -> List[Tuple[int, bytes]]:
    """The `PORTS`, `ENTRIES` and `VALUES` records an NXS Pod's own trailer
    carries, in its order."""
    return [(PORTS, encode_ports(POD_PORTS, "NXS Pod ports")),
            (ENTRIES, encode_entries(POD_ENTRIES, "NXS Pod")),
            (VALUES, encode_values(POD_VALUES, "NXS Pod values", cells=True))]


def module_records() -> List[Tuple[int, bytes]]:
    """The `PORTS` record of an NXS Module's own trailer."""
    return [(PORTS, encode_ports(MODULE_PORTS, "module ports"))]


def programs(records: Sequence[Tuple[int, bytes]]) -> Tuple[str, ...]:
    """The programs a trailer's `ENTRIES` record names, in the order of their values."""
    from nxs.records.graph import decode_entries

    found = next((bytes(p) for t, p in records if int(t) == ENTRIES), None)
    return tuple(name for _entry, name in sorted(decode_entries(found).items())) if found else ()


__all__ = ["MODULE_CAPTURE", "MODULE_CAPTURE_ROWS", "MODULE_PORTS", "MODULE_PORT_ROWS", "PORT_ROWS", "POD_ENTRIES",
           "POD_PORTS", "POD_VALUES", "module_records", "pod_records", "programs"]
