# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The ways on from a node type nothing installed here describes, which the
loader's refusal (`nodes.describe_type`) and `nxs compose`'s install offer
(`nxs.install.offer`) both print, and the host test of a node of such a type
by its connected ports."""

from __future__ import annotations

from typing import Any, List, Mapping, Optional, Sequence

from nxs import description as desc


def type_alternatives(node_type: str, nodes: Optional[Mapping[str, Any]], host: bool) -> List[str]:
    """The ways on from a node type nothing installed here describes, for the
    loader's refusal and `nxs compose`'s offer alike. `nodes` are the nodes
    of the release at hand by slug, None where none is kept here to ask.
    Where it carries a node of the type, or none is at hand, the install of
    it comes first, then the type's description and the other kinds a type
    names. Else, for a host node, `nxs describe` of each host package
    installed here, and `nxs install` where the release carries a host
    package this host has not installed; for any other, a personality of the
    operator's own, written by hand or through an agent."""
    from nxs import packages
    from nxs.discovery import hosts

    if nodes is None or any(node_type in node.types for node in nodes.values()):
        return [packages.install_alternative(node_type), f"nxs describe {node_type}",
                "nxs describe nxs-pod (an NXS Pod)", *packages.alternatives(node_type),
                "nxs generate (reads the description of a Cyphal device that answers)"]
    if not host:
        return [*packages.alternatives(node_type), packages.AGENT_ALTERNATIVE]
    installed = sorted(hosts.installed())
    more = any(node.host and not set(node.types) <= set(installed) for node in nodes.values())
    return [*(f"nxs describe {name}" for name in installed), *(["nxs install"] if more else [])]


def host_ports(connected: Sequence[str]) -> bool:
    """Whether a host package installed here offers one of the ports
    `connected`, its own or a bus by its device's name: a node carries no
    kind, so a node of an unknown type is a host node by its ports alone."""
    from nxs.discovery import hosts

    if not connected:
        return False
    described = []
    for name in hosts.installed():
        try:
            described.append(desc.of_type(name, {}))
        except Exception:      # noqa: BLE001 (a host package that does not describe itself offers no port here)
            continue
    return any(host.port(port) is not None or (host.buses is not None and host.buses(port) is not None)
               for host in described for port in connected)


__all__ = ["host_ports", "type_alternatives"]
