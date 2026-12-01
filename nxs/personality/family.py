# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The personality family's public module, the entry point `personality` of
the group `nxs.families` (ADR 0047). Its import registers the family's port
types first, the buses and the lines a personality's device answers on
(`nxs.personality.port_types`). It registers the family's resolvers: an NXS
Pod or NXS Module by its class, a click personality by name, and a Cyphal
device by the name it serves. It registers how a device's identity pins
read: its address, its serial, its firmware and its Cyphal node-ID. Its
declaration law is the NXS Pods' and the Cyphal devices'
(`personality.pods.law`): each reached by the host, one board on each route, one
NXS Pod on each board. Its files law keeps the models the graph's
personalities run and the firmware of each NXS Pod, every node read, in a
root or not (`model_files`). It registers the installer of a personality's
directory (`store.install`), and the alternative a refusal of a type
nothing installed describes names: `nxs install <directory>`."""

import dataclasses
from typing import Any, Mapping

from nxs import blocks, directories, laws, packages
from nxs._generated_constants import NxsMap
from nxs.personality.description_pod import (ADDRESS, FIRMWARE, MODULE_PINS, MODULE_TYPE, NODE_ID, POD_TYPES, SERIAL,
                                 pinned, pod_from_records, port_rows)
import nxs.personality.port_types  # noqa: F401 (its import registers the family's port types)
from nxs.personality import model_files, store
from nxs.personality import pods

PortType = NxsMap.PortType
#: Bytes of a serial whose description's identity carries none yet, the UID96 an NXS Pod's chip carries.
SERIAL_WIDTH = 12


def device_class(node_type: str, declared: Mapping[str, Any]):
    """An NXS Pod or an NXS Module by its class (`description_pod.POD_TYPES`), as
    its own trailer's records describe it."""
    return pod_from_records(node_type) if node_type in POD_TYPES else None


def personality(node_type: str, declared: Mapping[str, Any]):
    """A click or a module personality by name: its compiled image. A
    personality whose ports offer no click output plugs into no socket: it
    is a module personality, which runs on the module its node declares
    (`_on_the_module`). A name whose file is no click personality's
    (`discovery.is_click_personality`) is not this family's; a click
    personality that does not load is a DescriptionError naming why."""
    from nxs import description as desc
    from nxs.discovery import is_click_personality, load_click_personality

    name = node_type.replace("-", "_")
    if not is_click_personality(name):
        return None
    try:
        cls = load_click_personality(name)
    except Exception as exc:        # noqa: BLE001 (a file that does not import or defines two)
        raise desc.DescriptionError(f"{node_type}: {exc}") from exc
    try:
        found = pinned(desc.from_compiled(cls().compile({})))
    except Exception as exc:        # noqa: BLE001 (a personality that does not compile)
        raise desc.DescriptionError(f"{node_type}: its personality does not compile: {exc}") from exc
    if any(port.type == PortType.CLICK for port in found.ports):
        return found
    return _on_the_module(node_type, found)


def _on_the_module(node_type: str, found):
    """A module personality's description `found` as the module it runs on
    states it: the module's pins and its port rows (`description_pod.port_rows`),
    which are the module's whoever describes its model. Where the NXS Module's
    block is installed, the module's block as it runs that description
    (`running`), so a module typed by its personality owns its roots as the
    bare module does; else the description. A row of its own named as a port
    row is refused."""
    from nxs import description as desc

    stated = port_rows()
    names = {row.name for row in stated}
    claimed = next((row.name for row in found.rows if row.name in names), None)
    if claimed is not None:
        raise desc.DescriptionError(f"{node_type}: its row {claimed} is a port row of {MODULE_TYPE}")
    described = dataclasses.replace(found, pins=MODULE_PINS, rows=found.rows + stated)
    module = blocks.find(MODULE_TYPE)
    running = getattr(module.describe().laws, "running", None) if module is not None else None
    return running(described) if running is not None else described


def cyphal_device(node_type: str, declared: Mapping[str, Any]):
    """A Cyphal device by the name its `GetInfo` serves: the reading the
    state store keeps of it, the device of the serial the node declares
    where it is one of them, read afresh each time, since a discovery or a
    switch rewrites it."""
    from nxs.personality import description_cyphal
    from nxs.personality import cyphal_node

    serial = declared.get(SERIAL)
    found = cyphal_node.cached_of_type(node_type, str(serial) if serial is not None else None)
    return description_cyphal.describe(found) if found is not None else None


def address(value, where: str, block) -> int:
    """An address pin: a usable 7-bit I²C address, 0x08 to 0x77."""
    from nxs.suite.schema_base import DeclarationError, _parse_int

    found = _parse_int(value, where)
    if not 0x08 <= found <= 0x77:
        raise DeclarationError(f"{where}: {found:#04x} is not a usable 7-bit I²C address (0x08-0x77)")
    return found


def serial(value, where: str, block) -> str:
    """A serial pin: a host's, which offers its buses by name, is its
    board's serial as written; any other device's is the hex digits of a
    serial as long as its identity's, the UID96's 12 bytes while unread."""
    from nxs.suite.schema import normalize_serial
    from nxs.suite.schema_base import DeclarationError

    if block.buses is None:
        return normalize_serial(value, where, len(block.identity.serial) or SERIAL_WIDTH)
    text = str(value).strip()
    if not text:
        raise DeclarationError(f"{where}: a host's serial is its board's serial number")
    return text


def firmware(value, where: str, block) -> str:
    """A firmware pin: a release version, as written."""
    from nxs.suite.schema_base import DeclarationError
    from nxs.version import parse_version

    text = str(value)
    try:
        parse_version(text)
    except ValueError as e:
        raise DeclarationError(f"{where}: {e}") from None
    return text


def node_id(value, where: str, block) -> int:
    """A node-ID pin: where a Cyphal device answers, 0 to 125."""
    from nxs.suite.schema import parse_node_id

    return parse_node_id(value, where)


laws.declaration(pods.law)
laws.files(model_files.files)
blocks.resolver(device_class)
blocks.resolver(personality)
blocks.resolver(cyphal_device, kept=False)
blocks.pin(ADDRESS, address)
blocks.pin(SERIAL, serial)
blocks.pin(FIRMWARE, firmware)
blocks.pin(NODE_ID, node_id)
directories.register(lambda path: True, lambda path, say: store.install(str(path)))
packages.alternative(f"nxs install <directory> (a personality of your own, which the "
                     f"{packages.GENERATION_SKILL} skill writes from the sensor's datasheet)")
