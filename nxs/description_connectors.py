# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A block's connectors: its ports of type `CONNECTOR`, each one cable or
board connector, and each connector's members, the lines it carries. A
member is an ordinary typed port named `<connector>.<member>`. A connection
of two connectors stands for the connections of their members, which
`pair` finds by type and direction; the solver then judges each member
connection as any other (`description.solve`)."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from nxs.description import (Description, PortDirection, PortType, direction_word, feeds, is_physical,
                             port_type_word, takes)
from nxs.records.ports import Port


def connectors(described: Description) -> Tuple[Port, ...]:
    """The block's connectors, its ports of type `CONNECTOR`, in port order."""
    return tuple(port for port in described.ports if port.type == PortType.CONNECTOR)


def members(described: Description, connector: str) -> Tuple[Port, ...]:
    """The lines a connector carries, in the block's port order: its
    physical ports named `<connector>.<member>`. A value port named for the
    connector (`cam0.vc0`) is a value the solver stages, no line of the
    cable. () for a port that is no connector."""
    found = described.port(connector)
    if found is None or found.type != PortType.CONNECTOR:
        return ()
    return tuple(port for port in described.ports
                 if port.name.rpartition(".")[0] == connector and is_physical(port)
                 and port.type != PortType.CONNECTOR)


def member(described: Description, connector: str, port_type: int, direction: int) -> Optional[str]:
    """The member of a connector of one type and one direction, the first
    in port order; None for a connector that carries none."""
    return next((m.name for m in members(described, connector)
                 if m.type == port_type and m.direction == direction), None)


def csi_input(described: Description, connector: str) -> Optional[str]:
    """The CSI input a host's camera connector takes a stream on: its CSI
    input member, or the connector itself where the host states it as a bare
    CSI input. None for a name that carries none."""
    found = described.port(connector)
    if found is not None and found.type == PortType.CSI and found.direction == PortDirection.INPUT:
        return connector
    return member(described, connector, PortType.CSI, PortDirection.INPUT)


def connector_of(described: Description, port: str) -> Optional[str]:
    """The connector `port` is a member of, None for a port of no connector."""
    return next((connector.name for connector in connectors(described)
                 if any(member.name == port for member in members(described, connector.name))), None)


def pair(a: Description, a_connector: str, b: Description, b_connector: str,
         a_name: str = "", b_name: str = "") -> Tuple[List[Tuple[str, str]], List[str]]:
    """The member connections a connection of two connectors stands for,
    `a_connector` of `a` and `b_connector` of `b`, and why it cannot be
    made. Each pair is (member of a, member of b) in a's member order, and
    the one of the two that is no input is its source. Two members meet
    when one is an output or a bus port and the other an input whose type
    the first one's feeds (`description.feeds`, a type pairs with itself), so
    a module's I²C bus on the cable to an NXS Hub feeds the NXS Hub's bus
    input and masters it. A member pairs first
    with the member of its own name it meets, so two GPIO outputs, a reset
    and a trigger, pair with a reset and a trigger by name. Each member left
    pairs with the one member left that it meets. A member with no
    counterpart stays unconnected. Two members of one side that both meet
    one member of the other are refused by name, and so is a connection on
    which no member pairs. `a_name` and `b_name` are the nodes' names, which
    a refused member carries."""
    findings = [finding for finding in (_connector_finding(a, a_connector),
                                        _connector_finding(b, b_connector)) if finding]
    if findings:
        return [], findings
    a_members, b_members = members(a, a_connector), members(b, b_connector)
    paired = _paired_by_name(a_members, a_connector, b, b_connector, b_members)
    a_meets, b_meets = _left_meets(a_members, b_members, paired)
    findings = _contested(a_meets, b_meets, a_name, b_name)
    if findings:
        return [], findings
    paired.update((m, found[0]) for m, found in a_meets.items() if found)
    if not paired:
        return [], [f"no member of {_at(a_name, a_connector)} pairs with a member of "
                    f"{_at(b_name, b_connector)}: {_carried(a, a_connector, a_name)}, and "
                    f"{_carried(b, b_connector, b_name)}"]
    return [(m.name, paired[m.name]) for m in a_members if m.name in paired], []


def _paired_by_name(a_members: Sequence[Port], a_connector: str, b: Description, b_connector: str,
                    b_members: Sequence[Port]) -> Dict[str, str]:
    """Each member of a that meets the member of b of its own name, by name."""
    paired: Dict[str, str] = {}
    for member in a_members:
        twin = b.port(f"{b_connector}.{member.name[len(a_connector) + 1:]}")
        if twin is not None and twin in b_members and _meets(member, twin):
            paired[member.name] = twin.name
    return paired


def _left_meets(a_members: Sequence[Port], b_members: Sequence[Port],
                paired: Dict[str, str]) -> Tuple[Dict[str, List[str]], Dict[str, List[str]]]:
    """The members no name paired, each with the names of the members left
    on the other side that it meets: a's, then b's."""
    a_left = [m for m in a_members if m.name not in paired]
    b_left = [m for m in b_members if m.name not in paired.values()]
    return _meeting(a_left, b_left), _meeting(b_left, a_left)


def _meeting(left: Sequence[Port], others: Sequence[Port]) -> Dict[str, List[str]]:
    """Each of `left` by name, with the names of `others` it meets."""
    return {m.name: [n.name for n in others if _meets(m, n)] for m in left}


def _contested(a_meets: Dict[str, List[str]], b_meets: Dict[str, List[str]], a_name: str,
               b_name: str) -> List[str]:
    """Why the members left do not pair: two or more of one side meet one
    member of the other, b's members first."""
    claims = [(_at(b_name, n), [_at(a_name, m) for m in found]) for n, found in b_meets.items()]
    claims += [(_at(a_name, m), [_at(b_name, n) for n in found]) for m, found in a_meets.items()]
    return [_claimed(one, named) for one, named in claims if len(named) > 1]


def _claimed(one: str, named: Sequence[str]) -> str:
    """Why members of one side do not pair: each of `named` meets `one` of the other side."""
    return (f"{', '.join(named[:-1])} and {named[-1]} {'both' if len(named) == 2 else 'all'} "
            f"pair with {one}, which pairs with one member")


def _connector_finding(described: Description, connector: str) -> Optional[str]:
    """Why a port is no connector to pair: the block lacks it, or it is of another type."""
    found = described.port(connector)
    if found is None:
        return (f"{described.type} has no port {connector}: its ports are "
                f"{', '.join(p.name for p in described.ports) or 'none'}")
    if found.type != PortType.CONNECTOR:
        return f"{connector} is {port_type_word(found.type)}, no connector"
    return None


def _meets(a: Port, b: Port) -> bool:
    """Whether two members pair: one an output or a bus port, the other an
    input whose type the first one's feeds."""
    if a.direction != PortDirection.INPUT and b.direction == PortDirection.INPUT:
        return feeds(a.type, b.type)
    if a.direction == PortDirection.INPUT and b.direction != PortDirection.INPUT:
        return feeds(b.type, a.type)
    return False


def _at(node: str, port: str) -> str:
    """A port as a finding names it: `<node>.<port>` where the node is named."""
    return f"{node}.{port}" if node else port


def _carried(described: Description, connector: str, node: str) -> str:
    """The lines a connector carries as a finding lists them, each with
    its type and its direction."""
    lines = ", ".join(f"{_at(node, m.name)} {port_type_word(m.type)} {direction_word(m.direction)}"
                      for m in members(described, connector))
    return f"{_at(node, connector)} carries {lines or 'no line'}"


__all__ = ["connector_of", "connectors", "csi_input", "member", "members", "pair"]

