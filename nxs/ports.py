# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The port types a connection is judged by: one registry, which the
families fill when the kernel imports them (ADR 0047). A type is one row:
its id, the type byte of a PORTS row; its name; the attributes a connection
of it settles; the types an output of it feeds beside its own; whether an
output of it feeds several ports; how a tree of blocks is reached through
it; whether a port of it roots at the node offering it; and the laws a
joint into it holds. A family also names the members of a connector whose
values the solver settles (`solver_settles`), which no declaration connects.
The kernel registers its own two,
the value port and the connector. A shipped family keeps the id the
generated contract gives its type (`NxsMap.PortType`), so no byte of a PORTS
record moves. A type is the contract's, its id and its name both the
contract's, or a family's own, its id in `FREE` and its name none of the
contract's. The contract states the ids free for a family of any vendor,
`PORT_TYPE_FREE_FIRST` to `PORT_TYPE_FREE_LAST`, and a clash is refused
naming both families. The shipped families load before a vendor's module
runs (`packages.load_families`), so they are never the side refused."""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Dict, Mapping, Optional, Tuple, Union

from nxs import packages
from nxs._generated_constants import NxsMap


@dataclasses.dataclass(frozen=True)
class Attribute:
    """One attribute a connection of a type settles: its name and its width in bits."""

    name: str
    bits: int


@dataclasses.dataclass(frozen=True)
class PortType:
    """A port type as a family registers it. `feeds` are the types an output
    of it feeds beside its own. `reach` is the way a tree of blocks is
    reached through a connection of it: `DOWN` where its source is the block
    above, `UP` where its target is, None for a type that puts no block in
    any tree. `roots` states that a connected port of it is a root of the
    owner offering it, the end above, whatever other owner the declaration
    holds (`nxs.roots`). `limits` are the attributes a port that receives must bound,
    so a value a source states for one passes into no input whose block
    states no row for it. Two laws judge a
    connection into a port of it, each returning None where the joint
    holds, else the refusal, its text or its text and the lines that would
    make it lawful. `join` is asked once of each connection whose types meet
    and whose `Joint.solved` holds every attribute of this type, never of one
    where an end states no row for an attribute, nor of one the solver
    refused, a limit the target states no row for among it. `misjoin`
    is asked of a source of a type this one does not take, a direct
    connection or each such member of a connector joined straight to the
    port, with nothing settled, and returns None for a source it has no
    word for."""

    id: int
    name: str
    attributes: Tuple[Attribute, ...] = ()
    feeds: Tuple[int, ...] = ()
    fans_out: bool = False
    reach: Optional[str] = None
    roots: bool = False
    limits: Tuple[str, ...] = ()
    join: Optional[Callable[[Any], Any]] = dataclasses.field(default=None, compare=False)
    misjoin: Optional[Callable[[Any], Any]] = dataclasses.field(default=None, compare=False)


@dataclasses.dataclass(frozen=True)
class JointEnd:
    """One end of a joint as a type's law reads it: the node's name, the
    port's name, type and direction, and the values the node declares by row."""

    node: str
    port: str
    type: int
    direction: int
    declared: Mapping[str, int]


@dataclasses.dataclass(frozen=True)
class Joint:
    """A connection as a law of its target's type reads it (`PortType.join`, `misjoin`):
    its two ends, the attributes the solver settled, the declaration's line
    that writes it, each end a node's and a port's name, and the graph it
    joins."""

    source: JointEnd
    target: JointEnd
    solved: Mapping[str, int]
    line: Tuple[Tuple[str, str], Tuple[str, str]]
    graph: Any


class UnknownPortType(LookupError):
    """No family registers a type of that id or name."""


#: The two ways a tree of blocks is reached through a connection (`PortType.reach`): from its
#: source down to the port it feeds, or from the port it feeds up to its source.
DOWN, UP = "down", "up"
#: The ids a family's own types take, whatever its vendor, as the contract states them.
FREE = range(NxsMap.PORT_TYPE_FREE_FIRST, NxsMap.PORT_TYPE_FREE_LAST + 1)
#: The contract's types by name, each the declaration's word for its id.
_CONTRACT = {name.lower().replace("_", "-"): i for i, name in NxsMap.PortType._NAMES.items()}
#: The registered types by id, each with the family that registered it (`packages.registrant`).
_REGISTRY: Dict[int, Tuple[str, PortType]] = {}
#: The registered types' ids by name, each with the family that registered it.
_NAMES: Dict[str, Tuple[str, int]] = {}
#: The member words whose values the solver settles on a connector, each with the family that named it.
_SETTLED: Dict[str, Tuple[str, str]] = {}


def register(port_type: PortType) -> None:
    """Register `port_type` as the type of its id and its name, for the
    family that registers (`packages.registrant`). ValueError naming both
    families where another family holds the id or the name, and where the
    same family holds the name at another id; the same family registering
    a type again at its id replaces it."""
    family = packages.registrant()
    _enter(port_type, family)


def _enter(port_type: PortType, family: str) -> None:
    """Hold `port_type` as the type of its id and its name, for `family`."""
    refusal = _refusal(port_type)
    if refusal is not None:
        raise ValueError(f"port type {port_type.id:#04x} {port_type.name}: {family} registers it, and {refusal}")
    for key, held_id in (("id", port_type.id), ("name", _NAMES.get(port_type.name, (None, None))[1])):
        held = _REGISTRY.get(held_id) if held_id is not None else None
        if held is not None and (packages.held_elsewhere(_REGISTRY, held_id, family) or held_id != port_type.id):
            raise ValueError(f"port type {port_type.id:#04x} {port_type.name}: {family} registers it, and "
                             f"{held[0]} holds its {key} as {held[1].id:#04x} {held[1].name}")
    replaced = _REGISTRY.get(port_type.id)
    if replaced is not None:
        _NAMES.pop(replaced[1].name, None)
    _REGISTRY[port_type.id] = (family, port_type)
    _NAMES[port_type.name] = (family, port_type.id)


def forget(family: str) -> None:
    """Drop every type `family` registered, its id and its name free again, and the members it named
    (`packages.drop`)."""
    packages.drop(family, _REGISTRY, _NAMES, _SETTLED)


def solver_settles(*words: str) -> None:
    """Name `words` as members of a connector whose values the solver settles, for the family that
    registers (`packages.registrant`): `<connector>.<word><k>` is a value of the stream at place `k`,
    never a port a connection takes."""
    family = packages.registrant()
    _SETTLED.update({word: (family, word) for word in words})


def settled_by_solver(name: str) -> bool:
    """Whether the port name `name` is a connector's member the solver settles: `<connector>.<word><k>`
    for a word a family names (`solver_settles`) and a place `k`, the families imported first."""
    connector, _, member = name.rpartition(".")
    word = member.rstrip("0123456789")
    if not connector or word == member:
        return False
    packages.load_families()

    return word in _SETTLED


def _off_reach(port_type: PortType) -> Optional[str]:
    """Why `port_type`'s reach is neither of the two ways a tree is reached,
    None for `DOWN`, `UP` or no reach."""
    if port_type.reach in (None, DOWN, UP):
        return None
    return f"a tree is reached {DOWN} or {UP}, not {port_type.reach!r}"


def _refusal(port_type: PortType) -> Optional[str]:
    """Why `port_type` is refused whoever registers it: off the contract, off the two reaches, or a limit
    that is none of its attributes; None for a type that is none of these."""
    return _off_contract(port_type) or _off_reach(port_type) or _off_limits(port_type)


def _off_limits(port_type: PortType) -> Optional[str]:
    """Why a limit of `port_type` is none of its attributes, None where each is one."""
    carried = {attribute.name for attribute in port_type.attributes}
    stray = next((name for name in port_type.limits if name not in carried), None)
    return None if stray is None else f"its limit {stray} is none of its attributes"


def _off_contract(port_type: PortType) -> Optional[str]:
    """Why `port_type` is neither the contract's nor a family's own, None
    for a type that is one of them."""
    word = NxsMap.PortType._NAMES.get(port_type.id, "").lower().replace("_", "-")
    if word:
        return None if port_type.name == word else f"{port_type.id:#04x} is the contract's {word}"
    if port_type.name in _CONTRACT:
        return f"{port_type.name} is the contract's name for {_CONTRACT[port_type.name]:#04x}"
    if port_type.id not in FREE:
        return f"a family's own types take the ids {FREE.start:#04x} to {FREE.stop - 1:#04x}"
    return None


def find(key: Union[int, str]) -> Optional[PortType]:
    """The type of an id or a name, the families imported on the first one
    nobody registered; None for one no family registers."""
    found = _held(key)
    if found is None:
        packages.load_families()
        found = _held(key)
    return found


def of(key: Union[int, str]) -> PortType:
    """The type of an id or a name (`find`); UnknownPortType for one no family registers."""
    found = find(key)
    if found is None:
        raise UnknownPortType(f"{key:#04x}" if isinstance(key, int) else key)
    return found


def family(key: Union[int, str]) -> Optional[str]:
    """The family that registered the type of an id or a name (`packages.registrant`), the kernel's own
    two by this module's name (`find`); None for one no family registers."""
    found = find(key)
    return _REGISTRY[found.id][0] if found is not None else None


def fed(type_id: int) -> Tuple[int, ...]:
    """The types an output of `type_id` feeds: its own, then those its
    registered type names; its own alone for a type no family registers."""
    found = find(int(type_id))
    return (int(type_id), *(found.feeds if found is not None else ()))


def contract_type(type_id: int, name: str, **facts: Any) -> PortType:
    """A type of the generated contract under `name`: its attributes
    (`PortType.ATTRIBUTES`) and the types it feeds beside its own
    (`PortType.FEEDS`) as the contract states them, and `facts`, the fields
    the contract does not carry."""
    stated = NxsMap.PortType
    return PortType(type_id, name,
                    attributes=tuple(Attribute(n, bits) for n, bits in stated.ATTRIBUTES.get(type_id, ())),
                    feeds=tuple(t for t in stated.FEEDS.get(type_id, ()) if t != type_id), **facts)


def _held(key: Union[int, str]) -> Optional[PortType]:
    held = _REGISTRY.get(_NAMES.get(key, (None, None))[1] if isinstance(key, str) else int(key))
    return held[1] if held is not None else None


# The kernel's own two, held as it imports, before any family can load.
_enter(contract_type(NxsMap.PortType.VALUE, "value"), __name__)
_enter(contract_type(NxsMap.PortType.CONNECTOR, "connector"), __name__)

__all__ = ["Attribute", "DOWN", "FREE", "Joint", "JointEnd", "PortType", "UP", "UnknownPortType", "contract_type",
           "family", "fed", "find", "forget", "of", "register", "settled_by_solver", "solver_settles"]
