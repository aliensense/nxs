# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What a command's first word addresses: a declared node by its name, a
root of the generation by its name, or one resource of a root as
`<root>/<resource>`. A resource is named as its root's image names it, or
by its member (`blocks.member`) where no other resource of its root has
that member, and it addresses the node farthest from the owner behind its
held port. The nodes are the declaration's and the roots and their
resources the generation's. No role and no kind is read. A subsystem line's
inner nodes are addressed by their expanded names, and its own name by no
action but `describe` (`boxed`)."""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Optional, Tuple

from nxs.blocks import member
from nxs.compose import End
from nxs.roots import Composed, resources

#: What stands between a root's name and the name of one of its resources in a token.
SEPARATOR = "/"
#: The fact of a token nothing answers to, and of a member two resources of a root share.
NOTHING, SHARED = "no node, root or resource answers to it", "more than one resource answers to it"


@dataclasses.dataclass(frozen=True)
class Address:
    """A resolved token: the token as given, the node it addresses, the root that reaches that node or that it
    names, and the root's resource it names."""

    token: str
    node: Optional[str]
    root: Optional[str]
    resource: Optional[str]


class NoAddress(LookupError):
    """A token that names no node, no root and no resource of a root, or a member two resources of a root
    share: the token and its fact, with the names that answer (`alternatives`): the declared nodes, the
    roots, then each root's resources; for a shared member, each resource that has it by its full name."""

    def __init__(self, token: str, alternatives: Tuple[str, ...], fact: str = NOTHING) -> None:
        super().__init__(f"{token}: {fact}")
        self._alternatives = alternatives

    @property
    def alternatives(self) -> Tuple[str, ...]:
        return self._alternatives


def resolve(token: str, generation: Any, graph: Any) -> Address:
    """`token` as the declared `graph` and the roots of `generation` read it, either of them None for none.
    NoAddress for a token nothing answers to."""
    held = {name: generation.root(name) for name in generation.roots()} if generation is not None else {}
    nodes = tuple(graph.nodes) if graph is not None else ()
    if token in nodes:
        return Address(token, token, next((name for name, root in held.items() if token in root.tree), None), None)
    if token in held:
        return Address(token, None, token, None)
    name, separator, resource = token.partition(SEPARATOR)
    if separator and name in held:
        ends = resources(held[name])
        if (full := _full(token, name, resource, ends)) is not None:
            return Address(token, _farthest(held[name], ends[full]), name, full)
    if (fact := boxed(token, graph)) is not None:
        raise NoAddress(token, (), fact)
    raise NoAddress(token, (*nodes, *_named(held)))


def boxed(token: Optional[str], graph: Any) -> Optional[str]:
    """Why an action refuses `token` where it names a subsystem line of the declared `graph` (`Graph.boxes`):
    the line's type and its inner nodes, which an action names. None for any other token."""
    box = next((box for box in getattr(graph, "boxes", ()) if box.name == token), None)
    if box is None:
        return None
    inner = list(box.nodes)
    listed = inner[0] if len(inner) == 1 else f"{', '.join(inner[:-1])} or {inner[-1]}"

    return f"a subsystem of the type {box.type}, and an action names one of its inner nodes, {listed}"


def spoken(root: Composed, resource: str) -> str:
    """`resource` of `root` as a line names it: its member where no other resource of the root has that
    member, else its full name."""
    mine = member(resource)

    return mine if sum(member(name) == mine for name in resources(root)) == 1 else resource


def _full(token: str, root: str, resource: str, ends: Dict[str, End]) -> Optional[str]:
    """The full name of the resource of `root` that `resource` names: itself, else the one resource whose
    member it is; None for none. NoAddress naming each by its full name for a member two share."""
    if resource in ends:
        return resource
    found = [full for full in ends if member(full) == resource]
    if len(found) > 1:
        raise NoAddress(token, tuple(f"{root}{SEPARATOR}{full}" for full in found), SHARED)
    return found[0] if found else None


def _named(held: Dict[str, Composed]) -> Tuple[str, ...]:
    """Each root by its name, followed by each of its resources as `<root>/<resource>`."""
    return tuple(token for name, root in held.items()
                 for token in (name, *(f"{name}{SEPARATOR}{resource}" for resource in resources(root))))


def _farthest(root: Composed, end: End) -> str:
    """The node behind the held port `end` that stands the most blocks below the owner, the first in tree order
    of those that tie; the holder itself where nothing stands behind the port."""
    behind = root.behind(*end)
    return max(behind, key=lambda node: (_depth(root, node), -behind.index(node))) if behind else end[0]


def _depth(root: Composed, node: str) -> int:
    """How many blocks stand above `node` in `root`'s tree."""
    depth, above = 0, root.tree[node][0]
    while above is not None:
        depth, above = depth + 1, root.tree[above][0]
    return depth
