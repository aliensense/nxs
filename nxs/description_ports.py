# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Why two ports cannot be joined whatever their attributes, the first
judgement of a connection (`description.solve`): a port either block
lacks, a source that is an input or a target that is an output, a target
type that takes no source of this type, and two value ports' units."""

from __future__ import annotations

from typing import List, Optional

from nxs.description import Description, PortDirection, PortType, feeds, port_type_word, value_unit
from nxs.records.ports import Port


def port_findings(a: Description, a_port: str, b: Description, b_port: str) -> List[str]:
    """Why two ports cannot be joined whatever their attributes: a port
    either block lacks, a source that is an input or a target that is an
    output, two kinds, or a target type that takes no source of this type."""
    source, target = a.port(a_port), b.port(b_port)
    if source is None or target is None:
        return [*_lacks(a, a_port, source), *_lacks(b, b_port, target)]
    return [*_direction_findings(a_port, source, b_port, target), *_type_findings(a, a_port, source, b, b_port, target)]


def _lacks(described: Description, name: str, port: Optional[Port]) -> List[str]:
    """That `described` has no port `name`, naming the ports it has; [] where `port` stands."""
    if port is not None:
        return []
    return [f"{described.type} has no port {name}: its ports are "
            f"{', '.join(p.name for p in described.ports) or 'none'}"]


def _direction_findings(a_port: str, source: Port, b_port: str, target: Port) -> List[str]:
    """A source that is an input, and a target that is an output."""
    findings = []
    if source.direction == PortDirection.INPUT:
        findings.append(f"{a_port} is an input: it takes a source and feeds nothing")
    if target.direction == PortDirection.OUTPUT:
        findings.append(f"{b_port} is an output: it feeds and takes no source")
    return findings


def _type_findings(a: Description, a_port: str, source: Port, b: Description, b_port: str,
                   target: Port) -> List[str]:
    """A target type that takes no source of this type, and two value ports' units."""
    if not feeds(source.type, target.type):
        return [f"{a_port} is {port_type_word(source.type, target.type)} and {b_port} takes "
                f"{port_type_word(target.type, source.type)}"]
    if source.type == PortType.VALUE:
        return _unit_findings(a, a_port, b, b_port)
    return []


def _unit_findings(a: Description, a_port: str, b: Description, b_port: str) -> List[str]:
    """Two value ports' units where their texts differ: an unstated unit
    matches an unstated one alone."""
    unit_a, unit_b = value_unit(a, a_port), value_unit(b, b_port)
    if unit_a != unit_b:
        return [f"{a_port} is a value {_in_unit(unit_a)} and {b_port} takes one {_in_unit(unit_b)}"]
    return []


def _in_unit(unit: str) -> str:
    """A value's unit as a finding words it: `in <unit>`, `with no unit` for one unstated."""
    return f"in {unit}" if unit else "with no unit"
