# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs generate --draw`: a declaration drawn to its topics. A file of the present form gains the release key
where it states none or an earlier one, the `ros2` node, a connection from each camera link's frames output into
`ros2.frames` beside a JPEG encoder whose output joins it, and each Click's samples into `ros2.records`. Only
what has nothing drawn from it is drawn, so a second run changes nothing. A file of the form before the graph,
which states `api` (release 1.2.0 wrote `api: 3`) or no nodes, is written again from the rig as `nxs generate`
writes a new one, whose seed is drawn (`seeded`). The file as it was stays beside it under `.before-draw`, its
comments and its order of keys kept in the drawn one."""

from __future__ import annotations

import copy
import errno
import filecmp
import itertools
import os
import stat
from typing import Any, List, Optional, Tuple

from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from nxs import roots, suite
from nxs._generated_constants import NxsMap
from nxs.generate_resident import Beside
from nxs.suite import release_key, schema, write
from nxs.suite.nodes import Graph

#: What the file as it was is kept under, beside it.
BEFORE = ".before-draw"
#: The key only a file of the form before the graph states.
EARLIER = "api"
#: The ROS 2 node a drawing adds, and its inputs of frames and of records.
ROS2, ROS2_FRAMES, ROS2_RECORDS = "ros2", "frames", "records"
#: The encoder each camera link takes, its input, its output and the codec it is drawn with.
ENCODER, ENCODER_INPUT, ENCODER_OUTPUT, JPEG = "encoder", "frames", "encoded", "jpeg"
#: A host's frames output under its connector: `<connector>.frames`, `<connector>.frames.<link>`.
FRAMES = "frames"
#: The connections a camera link's drawing adds: its frames into `ros2` and the encoder, the encoder's into `ros2`.
CAMERA_CONNECTIONS = 3


def draw(path: str, beside: Optional[Beside] = None) -> int:
    """Draw the declaration at `path` and say what was done in one line, an earlier file written again by a
    run that reads what runs `beside` it (`generate.again`). DeclarationError where no file stands or one
    of the present form does not read, SystemExit where the rig gives nothing to write an earlier file again
    from."""
    from nxs import generate

    if not os.path.exists(path):
        raise schema.DeclarationError(f"no declaration at {path}", ["nxs generate"])
    doc = schema.read_declaration(path)
    if _earlier(doc):
        _written_again(path, beside)
        return 0
    drawn, count = _drawn(doc, path)
    if drawn is None:
        print(f"{path}: nothing to draw")
        return 0
    kept = _kept(path)
    generate.save(drawn, path)
    print(f"{path}: drawn to its topics, {count} connections; {kept} keeps the file as it was")

    return 0


def seeded(path: str) -> None:
    """Draw in place the seed `nxs generate` has just written at `path`: no file as it was is kept."""
    from nxs import generate

    drawn, _count = _drawn(schema.read_declaration(path), path)
    if drawn is not None:
        generate.save(drawn, path)


def _kept(path: str) -> str:
    """Where the file at `path` stands as it was once a drawing lands. A plain file is copied beside itself
    under `.before-draw` or the next free name (`_free`): its text, landed whole with its mode, its owner and
    its group (`suite.land`), so the copy is read by whom the file was. A link is not copied. The drawing
    takes the link's place, the file the link names stays as it was, and that file is the answer: no text of
    it is laid where others read."""
    try:
        held = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as link:
        if link.errno != errno.ELOOP:
            raise
        return os.path.realpath(path)
    with os.fdopen(held, encoding="utf-8", newline="") as file:
        seen, text = os.fstat(held), file.read()
    kept = _free(f"{path}{BEFORE}", text)
    suite.land(kept, text, (stat.S_IMODE(seen.st_mode), seen.st_uid, seen.st_gid))

    return kept


def _free(name: str, text: str) -> str:
    """The name a copy of `text` takes: `name`, else the first of `<name>.2`, `<name>.3` and on that holds nothing
    else. An earlier copy may be the only one of a file a person wrote, so no drawing writes over it."""
    return next(one for one in itertools.chain([name], (f"{name}.{n}" for n in itertools.count(2)))
                if not _held_by_another(one, text))


def _held_by_another(name: str, text: str) -> bool:
    """Whether anything but a copy of `text` stands at `name`. A link does not count: the copy takes its place, and
    the file it names stays."""
    if os.path.islink(name) or not os.path.lexists(name):
        return False
    if not os.path.isfile(name):
        # A pipe is never opened: its read waits for a writer without end.
        return True
    try:
        with open(name, encoding="utf-8", newline="") as file:
            return file.read() != text
    except (OSError, UnicodeDecodeError):
        return True


def _earlier(doc: Any) -> bool:
    """Whether `doc` is of the form before the graph: it states `api`, or no nodes."""
    return not isinstance(doc, dict) or EARLIER in doc or not isinstance(doc.get("nodes"), dict)


def _written_again(path: str, beside: Optional[Beside]) -> None:
    """The file at `path` kept under `.before-draw` and written again from the rig (`generate.again`). It
    stands in its place until the new one lands, and stays as it was where the probe fails or answers
    nothing beyond the host."""
    from nxs import generate

    earlier = _kept(path)
    generate.again(path, beside)
    if filecmp.cmp(path, earlier, shallow=False):
        raise SystemExit(f"nxs generate: {path}: the rig answers nothing beyond the host to write the file again "
                         f"from, so it stays as it was")
    print(f"{path}: written again from the rig, as nxs generate writes a new one: {earlier} keeps the parameters "
          f"the earlier file pinned")


def _drawn(doc: dict, path: str) -> Tuple[Optional[dict], int]:
    """`doc` with the key and every topic drawn that has nothing drawn from it, and the count of connections
    drawn: (None, 0) where it states the key and draws everything already."""
    out = copy.deepcopy(doc)
    if release_key.earlier(out):
        out = {release_key.KEY: DoubleQuotedScalarString(release_key.stated()),
               **{key: value for key, value in out.items() if key != release_key.KEY}}
    graph = schema.parse(copy.deepcopy(out), path).graph
    cameras, samples = _cameras(graph), _samples(graph)
    if not cameras and not samples:
        return (out, 0) if out != doc else (None, 0)
    ros2 = next((node.name for node in graph.nodes.values() if node.type == ROS2), ROS2)
    if ros2 not in graph.nodes:
        write.add_node(out, ros2, ROS2, {})
    for output, encoder in cameras:
        write.add_node(out, encoder, ENCODER, {"codec": JPEG})
        write.connect(out, output, [f"{ros2}.{ROS2_FRAMES}", f"{encoder}.{ENCODER_INPUT}"])
        write.connect(out, f"{encoder}.{ENCODER_OUTPUT}", [f"{ros2}.{ROS2_FRAMES}"])
    for output in samples:
        write.connect(out, output, [f"{ros2}.{ROS2_RECORDS}"])

    return out, CAMERA_CONNECTIONS * len(cameras) + len(samples)


def _cameras(graph: Graph) -> List[Tuple[str, str]]:
    """Each camera's frames output with nothing drawn from it, as an end's text, and the name of the encoder
    drawn on it: `<connector>.frames` for a camera on the connector, `<connector>.frames.<link>` for one on a
    link of an NXS Hub, read from each root's tree."""
    out = []
    for root in roots.roots(graph):
        tree = roots.tree(graph, root, roots.Composition())
        for name in [name for name in tree if _camera(graph, name)]:
            top, below = name, None
            while tree[top][0] != root.owner:
                top, below = tree[top][0], top
            link = None if below is None else tree[below][1].rsplit(".", 1)[-1]
            port = f"{root.port}.{FRAMES}" + (f".{link}" if link else "")
            if graph.port_of((root.owner, port)) is not None and not graph.targets(root.owner, port):
                out.append((f"{root.owner}.{port}", f"enc-{root.port}" + (f"-{link.lower()}" if link else "")))

    return out


def _camera(graph: Graph, name: str) -> bool:
    """Whether node `name` is a camera: it feeds a head output and carries no head."""
    node = graph.nodes[name]

    return node.head_output() is not None and node.head_input() is None


def _samples(graph: Graph) -> List[str]:
    """Each output of records with nothing drawn from it, of a node whose Click socket holds a Click."""
    out = []
    for node in graph.nodes.values():
        socket = node.socket()
        if socket is None or not any((node.name, socket) in (e.source, e.target) for e in graph.edges):
            continue
        out += [f"{node.name}.{port.name}" for port in node.description.ports
                if port.type == NxsMap.PortType.RECORDS and port.direction == NxsMap.PortDirection.OUTPUT
                and not graph.targets(node.name, port.name)]

    return out


__all__ = ["BEFORE", "draw", "seeded"]
