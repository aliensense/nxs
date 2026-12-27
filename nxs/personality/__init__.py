# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The personality family's public module (ADR 0047): the names a
personality of any family reads. The compiled image and the refusal a
compile raises, the bus profiles, the model and port rows, and the record
primitives a law family writes its records with. `nxs.camera` and
`nxs.sensor` carry these names for their personalities. A node reaches a
device that serves the NXS Device Interface, one no root reaches, through
the programs this module offers (`PROGRAMS`): its convergence to a
generation (`converge_device`), its status and drift read now
(`status_device`), and its live tuning frozen into the declaration
(`freeze_device`). A node opens the device at the far end of a route the
command line names (`open_device`) and puts an image in that device's
store (`store_image`) through it too. The NXS Pod's and the NXS Module's
nodes read an NXS Pod's description, a firmware step's refusals and the
firmware store here too (`NODE_NAMES`). It imports nothing of the camera
family, which builds on it. The `nxs personality` command is
`nxs.personality.cli`."""

import importlib
from typing import Any

from nxs._generated_constants import NxsMap
from nxs.personality.profiles import I2cProfile, SpiProfile
from nxs.records.fields import RecordError, encode_presence
from nxs.records.fields import _fixed as record_fixed
from nxs.records.fields import _number as record_number
from nxs.records.fields import _read_table as record_read_table
from nxs.records.fields import _register as record_register
from nxs.records.fields import _table as record_table
from nxs.records.fields import _u as record_uint
from nxs.records.fields import _unpack as record_unpack
from nxs.image_model import CompiledDriver, CompileError, Show
from nxs.personality.records_model import Model
from nxs.records.ports import Port

PortDirection = NxsMap.PortDirection
PortType = NxsMap.PortType

#: A device's programs.
PROGRAMS = ("converge_device", "freeze_device", "open_device", "status_device", "store_image", "time_push")
#: The names a node reads that this module alone offers, each by the module of the family that holds it. A
#: name is imported where it is first asked, so a personality that imports this module opens no device
#: client, and each ask reads the module, so a name replaced there answers as replaced.
NODE_NAMES = {
    **dict.fromkeys(PROGRAMS, "device"),
    **dict.fromkeys(("ADDRESS", "FIRMWARE", "MODULE_PINS", "NODE_ID", "POD_COMPATIBLE", "pod_from_records",
                     "pod_product", "port_rows"), "description_pod"),
    **dict.fromkeys(("FIRMWARE_REFUSALS", "OLD_BUILD", "WRONG_DOOR", "FirmwareRefusal", "errno_name",
                     "exc_detail", "firmware_refusal", "key_refusal"), "device_errors"),
    "firmware_store": "firmware_store",
    "would_erase": "losses",
}


def __getattr__(name: str) -> Any:
    """The name `name` of `NODE_NAMES`, read from its module, or the module itself where the name is its
    own. AttributeError for any other name."""
    held = NODE_NAMES.get(name)
    if held is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(f"{__name__}.{held}")

    return module if held == name else getattr(module, name)


__all__ = [
    "ADDRESS",
    "CompileError",
    "CompiledDriver",
    "FIRMWARE",
    "FIRMWARE_REFUSALS",
    "FirmwareRefusal",
    "I2cProfile",
    "MODULE_PINS",
    "Model",
    "NODE_ID",
    "OLD_BUILD",
    "POD_COMPATIBLE",
    "Port",
    "PortDirection",
    "PortType",
    "RecordError",
    "Show",
    "SpiProfile",
    "WRONG_DOOR",
    "converge_device",
    "encode_presence",
    "errno_name",
    "exc_detail",
    "firmware_refusal",
    "firmware_store",
    "freeze_device",
    "key_refusal",
    "open_device",
    "pod_from_records",
    "pod_product",
    "port_rows",
    "record_fixed",
    "record_number",
    "record_read_table",
    "record_register",
    "record_table",
    "record_uint",
    "record_unpack",
    "status_device",
    "store_image",
    "time_push",
    "would_erase",
]
