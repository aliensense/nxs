# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The join laws of the camera family's port types (`nxs.camera.port_types`): the GMSL link's, which
refuses a head joined straight to a link (`head_into_link`), and the frames', which holds a source's
encoding to the ones the inputs it feeds take together (`encoding_into`, `unshared`). It imports the
kernel alone, so the port types register with no import of the family's other laws."""

from typing import Any, Optional, Tuple

from nxs import ports
from nxs._generated_constants import NxsMap
from nxs.description import display, present

PortType = NxsMap.PortType


def head_into_link(joint: ports.Joint):
    """The GMSL link's law: a head reaches a link through the block that
    feeds it, a serializer or a GMSL camera with a gmsl output (ADR 0038).
    A head output joined straight to a link input is refused, naming the
    serializer node and the lines that carry the head there; the line's
    connector where it carries the head, else the head output itself."""
    from nxs.camera.declared import head_alternatives
    from nxs.suite.nodes import end_text

    source, link = joint.source, (joint.target.node, joint.target.port)
    if (source.type, source.direction, joint.target.direction) != (
            PortType.CSI_SENSOR, NxsMap.PortDirection.OUTPUT, NxsMap.PortDirection.INPUT):
        return None
    head = next(end for end in joint.line if end[0] == source.node)
    shown = "is a head output" if head == (source.node, source.port) else "carries a head output"
    return (f"{end_text(head)} {shown}, and {end_text(link)} is a link, which takes a gmsl source: a head "
            f"reaches a link through the block that feeds it, a serializer node",
            head_alternatives(joint.graph, head, link))


def encoding_into(joint: ports.Joint):
    """The frames law: an input that states the encodings it takes in its row `<input>_encoding`, a
    host's frames input the ones its frame formats have an id for, refuses a source that makes none of
    them, naming what the source makes and what the input takes. A source makes the encoding its row
    is declared at, else any of its row's values, which the settle picks from. The inputs one output
    feeds share an encoding the source makes: an input that leaves an input before it none is refused,
    naming both inputs and each one's encodings, and an input that leaves the inputs before it none
    together is refused naming the source, what it makes and each input's encodings (`unshared`). None
    where either end states no such row."""
    from nxs.suite.nodes import drop_line, end_text

    source, target = (joint.source.node, joint.source.port), (joint.target.node, joint.target.port)
    made, taken = (encodings_of(joint.graph, end) for end in (source, target))
    if made is None or taken is None:
        return None
    shared = set(made[1]) & set(taken[1])
    if not shared:
        return (f"{end_text(source)} makes encoding {', '.join(made[1])}, and {target[0]}.{taken[0]} takes "
                f"{', '.join(taken[1])}", [drop_line(joint.line)])
    apart = _apart(joint.graph, source, target, shared)
    if apart is not None:
        other, held = apart
        return (f"{end_text(source)} feeds {end_text(other)} and {end_text(target)}, which share no encoding: "
                f"{other[0]}.{held[0]} takes {', '.join(held[1])}, and {target[0]}.{taken[0]} takes "
                f"{', '.join(taken[1])}", [drop_line(joint.line)])
    fed = (*(end for end in joint.graph.targets(*source) if end != target), target)
    line = unshared(joint.graph, source, fed, made[1])

    return None if line is None else (line, [drop_line(joint.line)])


def _apart(graph, source, target, shared) -> Optional[Tuple[Any, Tuple[str, Tuple[str, ...]]]]:
    """The first other input `source` feeds that takes none of `shared`, with its row and its encodings
    (`encodings_of`); None where every one takes one."""
    for other in (edge.target for edge in graph.edges if edge.source == source and edge.target != target):
        held = encodings_of(graph, other)
        if held is not None and not shared & set(held[1]):
            return other, held
    return None


def unshared(graph, source, fed, made: Optional[Tuple[str, ...]]) -> Optional[str]:
    """The line that refuses the frames output `source` where the inputs `fed` it feeds share no encoding
    with each other and with what it makes (`made`, None where it states none): the output, what it makes,
    the inputs and each one's row and encodings (`encodings_of`). None where they share one, or where no
    input states its encodings."""
    from nxs.suite.nodes import end_text

    stated = [(end, found) for end in fed if (found := encodings_of(graph, end)) is not None]
    sets = [set(found[1]) for _end, found in stated] + ([set(made)] if made is not None else [])
    if not stated or set.intersection(*sets):
        return None
    names = [end_text(end) for end, _found in stated]
    inputs = " and ".join(part for part in (", ".join(names[:-1]), names[-1]) if part)
    makes = f" makes encoding {', '.join(made)} and" if made is not None else ""
    each = "; ".join(f"{end[0]}.{found[0]} takes {', '.join(found[1])}" for end, found in stated)

    return f"{end_text(source)}{makes} feeds {inputs}, which share no encoding: {each}"


def encodings_of(graph, end) -> Optional[Tuple[str, Tuple[str, ...]]]:
    """The row a frames end states its encoding in, `<port>_encoding`, and the encodings it states
    there: the one it is declared at, else each value's in the row's order. None where the end states no
    such row that names its values."""
    node = graph.nodes[end[0]]
    described = node.description
    name = f"{described.attribute_prefix(end[1])}encoding"
    row = next((row for row in described.rows if row.name == name and present(row).labels), None)
    if row is None:
        return None
    values = (node.values[name],) if name in node.values else row.values
    return name, tuple(display(row, value) for value in values)
