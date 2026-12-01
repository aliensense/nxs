# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `encoder` block's row, its plan as a consumer of the root its frames come from: the encoder program
started on what compose settled, so the program reads no declaration. The link, the session's size and rate,
the camera's order and the host's rows come from the offer of the host's output the frames come from
(`nxs.camera.frames_offer`), the codec, the rate and the quality from the node's rows, and the streams the
inputs drawn on its output take from what the camera family settles there (`nxs.camera.family.ENCODING`).
The row is settled by the start's own function (`program.settled`), on the elements the composition states
the machine's GStreamer holds (`nxs.camera.encodings.ELEMENTS`), so compose starts no process. Where it
states none, as for a root another machine owns, the host's rows are taken as stated and the plan says so.
The plan's lines are the start's, which compose says, and its resource is the link it reads."""

from __future__ import annotations

import sys
from typing import Optional

from nxs.blocks import Refused
from nxs.camera.encodings import ELEMENTS, elements, offered_rows
from nxs.camera.family import ENCODING
from nxs.compose import Plan
from nxs.consumers import Consumer
from nxs.root_consumers import RESOURCE

from . import program
from .encoder import ENCODED_OUTPUT, FRAMES

#: The module a row starts.
MODULE = "aliensense_nxs_gstreamer.program"


def plan(solved) -> Optional[Plan]:
    """The node's row in the root `solved` is planned in: None where its frames come from no link the root
    offers. Refused where the offer states no session size or rate, and where the start's settle refuses."""
    source = next(iter(solved.sources.get(FRAMES, ())), None)
    if source is None or "link" not in source.offer:
        return None
    offer = source.offer
    rows = offered_rows(offer["encoders"])
    stated = solved.facts.get(ELEMENTS)
    held = frozenset(stated if stated is not None else (element for row in rows for element in elements(row.chain)))
    found = program.settled(solved.node, offer["host"], rows, held, _session(solved.node, offer), solved.declared,
                            solved.attributes.get(ENCODED_OUTPUT, {}).get(ENCODING))
    argv = (sys.executable, "-m", MODULE, program.ROW, solved.node, found.stream, found.pipeline, *found.lines)
    named = offer.get(RESOURCE)
    unread = () if stated is not None else (f"{solved.node}: this machine's GStreamer was not read here, so the "
                                            f"{offer['host']} host's encoder rows are taken as stated",)

    return Plan(runner="", consumers=(Consumer(solved.node, argv, resource=named[1] if named else None),),
                lines=(*found.lines, *unread))


def _session(node: str, offer) -> program.Session:
    """The session the offer states. Refused where it states no width, height or rate."""
    link = f"{offer['port']}/{offer['link']}"
    if None in (offer["width"], offer["height"], offer["fps"]):
        raise Refused(f"{node}: {link} states no session size and rate an encoder reads")

    return program.Session(port=offer["port"], link=offer["link"], width=offer["width"], height=offer["height"],
                           fps=offer["fps"], order=tuple(offer["order"]))


__all__ = ["MODULE", "plan"]
