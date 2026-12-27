# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A link's capture file, as the camera family's files law: the
`key=value` lines a consumer opens the link's frames by, at
`capture/<root>-<link>` under the generation `current` names. A key of
none is left out, and a reader ignores a key it does not know. The kernel
asks the law once per generation, and it reads each root of the generation
in turn, through the view the root was composed from. Beside the capture
files it lays the files each root's owner writes itself, the optional
member `files(view, composed)` of the owner's block, found by the owner
node's type, and hands back the line of each file an owner lays none of: a
file is declared by the block that writes it.

The file names the link, its camera, the format the owner hands its part
out in, the owner's frame library as the owner names it and the resource the link holds in the
root's image. Where the owner names a first frame's wait, the output
restart follows: the gate a consumer runs with no owner, then the wait.
Where the owner starts a port's links behind one closing of the gate, the
link's lone start follows: its camera's stream and each other camera to
park, then the lanes' settle."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks, consumers, generations, runners
from nxs._generated_constants import NxsMap
from nxs.camera import describing
from nxs.camera.frames_offer import cameras, held, part_format
from nxs.camera.port_laws import OwnerFacts
from nxs.camera.port import Link, PortView
from nxs.laws import Laid
from nxs.records import graph as rg
from nxs.records.blocks import OWNER
from nxs.records.fields import ACTIONS
from nxs.roots import Composed, RootView

#: The keys in their order: the link and its frames, the output restart's gate and its wait, then the
#: lone start's stream and parks and the lanes' settle. `<n>` counts the runner libraries in their
#: registration order, and the parks.
KEYS = ("port", "link", "camera", "format", "frames", "frames_data", "resource", "bus", "graph", "images",
        "runner<n>", "output_off", "output_on", "restart_ms", "stream_block", "stream_entry", "stream_row",
        "park<n>_link", "park<n>_block", "park<n>_row", "settle_ms")
#: The directory of the generation the capture files lie in.
CAPTURE = "capture"
#: The schedules of the root's image that close and open the output.
GATE_OFF, GATE_ON = "gate-off", "gate-on"
#: The camera's entry its set reports under.
APPLY = "apply"
#: Lines of a capture file before their values are left out or named once.
_Keys = List[Tuple[str, object]]


def text(view: RootView, composed: Composed, link: str, owner: OwnerFacts) -> str:
    """The capture file of link `link` of the root `view` reads and `composed` holds, on the owner
    `owner`. KeyError for a link that carries no camera the composition keeps."""
    port = PortView.of(view)
    links = cameras(port)
    found = {each.name: each for each in links}[link]
    library, data = owner.frames() or (None, None)
    keys: _Keys = [("port", view.root.port), ("link", link), ("camera", found.camera.description.identity.compatible),
                   ("format", part_format(composed.tree, composed.attributes.get(port.owner, {}), port.owner,
                                          links.index(found), owner)),
                   ("frames", library), ("frames_data", data),
                   ("resource", composed.resources.get(held(view, port, found)))]
    gate = _gate(view, composed, owner)
    if (wait_ms := owner.restart_ms()) is not None:
        # Without a gate the receiver still takes no running output: a consumer says it restarts nothing.
        keys += [*gate, ("restart_ms", int(wait_ms))]
    keys += _lone_start(composed, links, found, gate, owner)
    named: Dict[str, object] = {}
    for key, value in keys:
        if value is not None:
            named.setdefault(key, value)
    return "".join(f"{key}={value}\n" for key, value in named.items())


def files(graph: Any, composed: Mapping[str, Composed]) -> Laid:
    """Every camera link's capture file of each root `composed` holds by name, read through the view
    the root was composed from, by its name under the generation, what a root's owner lays
    itself (its optional member `files`), the lines of what it lays none of among it, and the read
    of the device that describes a root's streams (`describing.laid`). ValueError naming both roots
    for a file two lay otherwise."""
    del graph  # Each root is read through its own view: the generation's graph adds nothing here.
    out: Dict[str, bytes] = {}
    laid: Dict[str, str] = {}
    refused: List[str] = []
    for one in composed.values():
        root = _root_files(one.view, one)
        for name, data in {**root.files, **describing.laid(one)}.items():
            if name in out and out[name] != data:
                raise ValueError(f"the file {name} is laid by the roots {laid[name]} and {one.name} otherwise")
            out[name] = data
            laid.setdefault(name, one.name)
        refused += root.refused
    return Laid(files=out, refused=tuple(refused))


def claim(root: str, row: int) -> Optional[str]:
    """The claim of the link of the root `root` that holds the resource row `row`, by the `port` and `link` its
    capture file in the current generation states (`consumers.link_claim`), the name `nxssrc` takes from the same
    file; None where no capture file holds that row."""
    now = generations.current()
    for path in sorted((now.path / CAPTURE).glob(f"{root}-*")) if now is not None else ():
        keys = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
        if keys.get("resource") == str(row) and "port" in keys and "link" in keys:
            return consumers.link_claim(keys["port"], keys["link"])

    return None


def libraries(directory: Path, root: str) -> Tuple[str, ...]:
    """The frame library each capture file of the root `root` names under the generation directory
    `directory`, in the links' name order; none for a root that keeps no capture file."""
    named = []
    for path in sorted((directory / CAPTURE).glob(f"{root}-*")):
        lines = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
        if "frames" in lines:
            named.append(lines["frames"])

    return tuple(named)


def _root_files(view: RootView, composed: Composed) -> Laid:
    """Every camera link's capture file of the root `composed`, by its name under the generation, and
    what the root's owner's block lays itself."""
    node = view.node(view.root.owner)
    described = getattr(node, "description", None)
    owner = described.laws if described is not None else None
    found = blocks.find(node.type, getattr(node, "parameters", None)) if hasattr(node, "type") else None
    own = getattr(found, "files", None)
    written = own(view, composed) if callable(own) else Laid()
    frames = getattr(owner, "frames", None)
    # A root whose owner has no description, hands out no frames, or owns no camera connector, keeps no
    # capture file.
    if not callable(frames) or frames() is None:
        return written
    captured = {f"{CAPTURE}/{composed.name}-{link.name}": text(view, composed, link.name, owner).encode()
                for link in cameras(PortView.of(view))}
    return Laid(files={**captured, **written.files}, refused=written.refused)


def _gate(view: RootView, composed: Composed, owner: OwnerFacts) -> _Keys:
    """The output gate as a consumer runs it with no owner: the connector's bus, the root's image and
    the plan files by their places beside the capture file, the runner libraries the families
    registered (`nxs.runners.libraries`), in their order, by whole paths, and the image's
    two gate schedules. No keys for an image without them, or whose gate runs a step of the owner's
    block."""
    records = rg.read_image(composed.image, composed.name)
    off, on = records.schedule(GATE_OFF), records.schedule(GATE_ON)
    if off is None or on is None or not _ownerless(records, (off, on)):
        return []
    return [("bus", owner.bus(view.root.port)), ("graph", f"../roots/{composed.name}.nxs"), ("images", "../files"),
            *((f"runner{n}", str(Path(path).absolute())) for n, path in enumerate(runners.libraries())),
            ("output_off", off), ("output_on", on)]


def _ownerless(records: rg.GraphRecords, schedules: Sequence[int]) -> bool:
    """Whether no step of `schedules` reaches a block the owner runs: a consumer runs them with no
    owner (`nxs_graph_env.owner` NULL)."""
    owned = {block.block for block in records.blocks if block.runner == OWNER}
    return not any(step.block in owned for at in schedules for step in records.schedules[at].steps)


def _lone_start(composed: Composed, cameras: Sequence[Link], link: Link, gate: _Keys, owner: OwnerFacts) -> _Keys:
    """Link `link`'s lone start where the owner starts a port's links behind one closing of a gate a
    consumer runs: the gate, its camera's block, the entry its set reports under and its stream
    row, each other camera link with a stream row to park, and the lanes' settle. No keys for a
    link whose camera has no stream row."""
    settle_ms = owner.gate_settle_ms() if owner.starts_port_together() else None
    own = _stream(composed, link)
    entry = _entry(composed, link)
    if not gate or None in (settle_ms, own, entry):
        return []
    return [*gate, ("stream_block", own[0]), ("stream_entry", entry), ("stream_row", own[1]),
            *_parks(composed, cameras, link), ("settle_ms", int(settle_ms))]


def _entry(composed: Composed, link: Link) -> int:
    """The entry link `link`'s camera's set reports under: the one its block names, else the
    camera's apply action, the entry a set runs on every camera image (`nxs.camera.graph`)."""
    named = next((at for at, name in composed.entries.get(link.camera.node, {}).items() if name == APPLY), None)
    # A camera block plans no entries of its own: its image's actions are the camera actions.
    return named if named is not None else ACTIONS[APPLY]


def _parks(composed: Composed, cameras: Sequence[Link], link: Link) -> _Keys:
    """Each camera link of `cameras` but `link` whose camera has a stream row, by its name, its
    camera's block and the row, numbered in the port's link order."""
    # A camera that streams into a channel nobody captures overflows the receiver: the start parks each.
    parks = [(other.name, *stream) for other in cameras if other is not link
             if (stream := _stream(composed, other)) is not None]
    return [(f"park{n}_{key}", value) for n, park in enumerate(parks)
            for key, value in zip(("link", "block", "row"), park)]


def _stream(composed: Composed, link: Link) -> Optional[Tuple[int, int]]:
    """Link `link`'s camera block and the place of its stream row among its rows, None where the
    image holds no block of the camera or the camera has no stream row."""
    camera = link.camera
    name = next((row.name for row in camera.description.rows if row.id == NxsMap.ParamId.STREAM), None)
    rows = composed.rows.get(camera.node, ())
    block = composed.slices.get(camera.node)
    if block is None or name not in rows:
        return None
    return block.index, rows.index(name)
