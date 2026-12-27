# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Which sensor an NXS Pod runs, as the tag a calibration's bucket is solved against (nxs-host-interface.md §6.9)."""

from __future__ import annotations

from typing import List

from nxs.personality.capabilities import RUNNING_SOCKET, SupportsSocketPeek
from nxs.personality.served_name import TypeUnread, served


def active_driver_tag(transport, record=None) -> int:
    """The running sensor's identity tag: personality name, bus, latched address, 0 where no personality runs or
    `record` is bound to no sensor. The bus is read, never inferred. The name is the one of the names it may carry
    (`served_name.Served.spellings`) whose tag `record` carries, or the first. A read that fails raises, the one of
    the type that spells a cut name too. The letters served alone may be another Click's whole name, whose
    calibration would land on this one, and any other tag drops this one's own."""
    stamped = (*record.personality_tags, record.encoder_tag) if record is not None else ()
    if record is not None and not any(stamped):
        return 0
    runs = served(transport)
    if runs.unread:
        raise TypeUnread(runs)
    names = runs.spellings()
    if not names[0]:
        return 0
    tags = name_tags(transport, names)

    return next((tag for tag in tags if tag in stamped), tags[0])


def name_tags(transport, names: List[str]) -> List[int]:
    """The identity tag of the running sensor under each of the personality `names`."""
    from nxs.personality.click_facts import driver_tag

    bus, address = _bus_of(transport), _latched_i2c(transport)
    return [driver_tag(name, bus, address) for name in names]


def _latched_i2c(transport) -> int:
    """The address the running socket latched, 0 for a transport that peeks no socket."""
    if not isinstance(transport, SupportsSocketPeek):
        return 0
    return getattr(transport.read_socket(RUNNING_SOCKET), "i2c_addr", 0) or 0


def _bus_of(transport) -> int:
    """The `bus` capability's current value, 0 where the transport serves none."""
    for param in (transport.read_capabilities() or []):
        if param.get("name") == "bus":
            return int(param.get("current", 0) or 0)
    return 0
