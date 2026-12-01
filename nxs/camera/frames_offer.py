# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What an owner's frames output offers its consumers (`compose.Plan.offers`): the keys a link's capture
file names it by, then the link's session and what an encoder of it reads. The owner's block states one offer
for each camera link of its root's connector, at the output `<connector>.frames` on a lone head and at
`<connector>.frames.<link>` behind an NXS Hub. The offer names the root's port, the link, the format the owner
hands the link's part out in, the frame library and its data directory, and the link's resource, whose row the
kernel hands each consumer beside it. It then states the session's width, height and rate in whole fps as the
owner settled them, the part's formats in the camera's order, the host's encoder rows as plain mappings and
the owner's type, the host the encoder's lines name. A described port's owner offers one output for each
link its device's rows source, holding the owner's connector as a lone head's output does."""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, List, Mapping, Optional, Tuple

from nxs import blocks
from nxs.camera import described, settled
from nxs.camera.port_laws import OwnerFacts
from nxs.camera.port import Link, PortView
from nxs.camera.solve import described_rows, describer
from nxs.root_consumers import RESOURCE
from nxs.roots import RootView, Solved, planned_in

#: A frames output's name under its connector, and an offer's keys: a capture file's, then the session's.
FRAMES = "frames"
KEYS = ("port", "link", "format", "frames", "frames_data", RESOURCE, "width", "height", "fps", "order", "encoders",
        "host")
#: The mfps in one fps.
MFPS_PER_FPS = 1000


def offers(solved: Solved, owner: OwnerFacts) -> Dict[str, Dict[str, Any]]:
    """The offer of each frames output of the root `solved` is planned in, by the output's name, on the owner
    whose facts are `owner`: none for a root a test plans by hand and for an owner that hands out no frames."""
    view = planned_in(solved)
    found = owner.frames()
    if view is None or found is None:
        return {}
    port = PortView.of(view)
    library, data = found
    root = view.root.port
    stated = member_attributes(view.tree, solved.attributes, view.root.owner)
    rows = [dataclasses.asdict(row) for row in owner.encoders()]
    out = {}
    for place, (name, end) in enumerate(_sources(view, port)):
        output = f"{root}.{FRAMES}" if port.nxs_hub is None else f"{root}.{FRAMES}.{name}"
        part = stated.get(f"{settled.STREAM_PART}{place}")
        made, order = (owner.encoding(int(part)), list(owner.order(int(part)))) if part is not None else (None, [])
        out[output] = dict(zip(KEYS, (root, name, made, library, data, list(end), *session(stated, place), order,
                                      rows, view.node(view.root.owner).type)))

    return out


def _sources(view: RootView, port: PortView) -> List[Tuple[str, Tuple[str, str]]]:
    """Each link a frames output of the root offers, in its stream places' order, with the end whose resource
    row it holds (`held`): a described port's links its device's rows source, each holding the owner's
    connector, else the camera links. A described port's drawn frames output of a link no row sources is
    refused in one line (`blocks.Refused`)."""
    rows = described_rows(view, port)
    if rows is None:
        return [(link.name, held(view, port, link)) for link in cameras(port)]
    names = [name for name in (described.link(row) for row in rows) if name is not None]
    root, owner = view.root.port, view.root.owner
    drawn = {edge.source[1] for edge in view.graph.edges if edge.source[0] == owner}
    stray = next((name for name in sorted(drawn) if name.startswith(f"{root}.{FRAMES}.")
                  and name.rpartition(".")[2] not in names), None)
    if stray is not None:
        where = f"connections.{owner}.{stray}"
        said = f"link {names[0]}" if len(names) == 1 else f"links {', '.join(names[:-1])} and {names[-1]}"
        raise blocks.Refused(f"{where}: {describer(view, port)} describes {said} alone", [f"drop {where}"],
                             where=where)
    return [(name, (owner, root)) for name in names]


def cameras(port: PortView) -> Tuple[Link, ...]:
    """The port's links that carry a camera the composition keeps, in the port's link order: the order the
    settle law numbers the owner's stream places in."""
    return tuple(link for link in port.links if not link.left_out and link.camera is not None)


def held(view: RootView, port: PortView, link: Link) -> Tuple[str, str]:
    """The end whose resource row link `link` holds: the NXS Hub's link port, on a lone head the owner's
    connector."""
    if port.nxs_hub is not None:
        return port.nxs_hub.node, link.port

    return port.owner, view.root.port


def member_attributes(tree: Mapping[str, Tuple[Optional[str], Optional[str]]],
                      attributes: Mapping[str, Mapping[str, Any]], owner_node: str) -> Mapping[str, Any]:
    """The owner's `attributes` at its port toward the first block of `tree` below it, its connector member,
    where the settle law states each stream place."""
    member = next((through for _node, (above, through) in tree.items() if above == owner_node), None)

    return attributes.get(member, {})


def part_format(tree: Mapping[str, Tuple[Optional[str], Optional[str]]], attributes: Mapping[str, Mapping[str, Any]],
                owner_node: str, place: int, owner: OwnerFacts) -> Optional[str]:
    """The format the owner hands out the part its connector's stream place `place` states, read from the
    owner's `attributes` at its connector member (`member_attributes`). None for a place that states none."""
    part = member_attributes(tree, attributes, owner_node).get(f"{settled.STREAM_PART}{place}")

    return owner.encoding(int(part)) if part is not None else None


def session(stated: Mapping[str, Any], place: int) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """The width, the height and the rate in whole fps, rounded, of stream place `place`, read from the owner's
    attributes at its connector member `stated`: the format its mode names and its rate. None for each the
    place states none of."""
    mode = stated.get(f"{settled.STREAM_MODE}{place}")
    record = next((r for r in stated.get(f"{settled.STREAM_FORMATS}{place}", ()) if r.get("name") == mode), {})
    rate = stated.get(f"{settled.RATE_MFPS}{place}")

    return record.get("width"), record.get("height"), (rate + MFPS_PER_FPS // 2) // MFPS_PER_FPS if rate else None


__all__ = ["FRAMES", "KEYS", "MFPS_PER_FPS", "cameras", "held", "member_attributes", "offers", "part_format",
           "session"]
