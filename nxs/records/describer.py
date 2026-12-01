# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device that describes its outputs, as its Cyphal registers serve them: the output rows
(`nxs.records.outputs`) in `aliensense.nxs.outputs.<k>`, register k rows 8k to 8k + 7
(`OUTPUTS_REGISTER_ROWS`), and its generation hash in `aliensense.nxs.generation`. A compose
hands its read to the settle as root facts by the names `DEVICE` and `GENERATION`, and a holder
reads the hash again to hold a root to the one it was composed at. No family's word enters here,
so the core and every family read the same names."""

from __future__ import annotations

from typing import Any, Callable, Optional, Tuple

from nxs._generated_constants import CyphalDefaults, NxsMap

#: The registers the device serves its output rows and its generation hash in.
OUTPUTS_REGISTER, GENERATION_REGISTER = "aliensense.nxs.outputs.{k}", "aliensense.nxs.generation"
#: The output registers a device serves at most.
OUTPUTS_REGISTERS = NxsMap.DEVICE_OUTPUTS_MAX // CyphalDefaults.OUTPUTS_REGISTER_ROWS
#: The root facts a read hands the describing device's name and its generation hash in.
DEVICE, GENERATION = "described_by", "described_generation"
#: The transports a describing device is read over.
CYPHAL = ("cyphal-serial", "cyphal-can")


def answered(route: Any, opener: Callable[..., Any]) -> Optional[Tuple[bytes, bytes]]:
    """`(rows, hash)` the node on `route` (`schema.LinkSpec`) serves at the node-ID the route pins, else
    the factory default, over the link `opener` (`nxs.personality.transports.open_cyphal`'s shape) opens: its output
    registers read up to the first it serves none of. None where the route does not open or the node does
    not answer."""
    node_id = route.node_id if route.node_id is not None else CyphalDefaults.DEFAULT_NODE_ID
    try:
        link = opener(route.transport, **route.client_kwargs())
    except OSError:
        return None
    try:
        outputs = b""
        for k in range(OUTPUTS_REGISTERS):
            value = link.access(node_id, OUTPUTS_REGISTER.format(k=k)).value
            if value.empty:
                break
            outputs += bytes(value.elements)
        generation = link.access(node_id, GENERATION_REGISTER).value
        return outputs, b"" if generation.empty else bytes(generation.elements)
    except (TimeoutError, OSError):
        return None
    finally:
        link.close()


__all__ = ["CYPHAL", "DEVICE", "GENERATION", "GENERATION_REGISTER", "OUTPUTS_REGISTER", "OUTPUTS_REGISTERS",
           "answered"]
