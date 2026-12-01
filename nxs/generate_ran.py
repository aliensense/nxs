# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0
"""What the roots of the current generation run, laid over the seed `nxs generate` writes.

The roots that run and what they serve are the command line's read beside the run
(`generate_resident.Beside.running`). A seed and a declaration `nxs generate` wrote name each node for
its place, so a node of the running declaration is the seed's node of the same name. A camera the
seed found on an NXS Pod's head takes the head its running link runs, with a line under the link
(`headed`). Then each seeded node takes the rows its running node of the same type serves
(`generate_passes.served`): a port's mode, rate and sync, a link's mode and rate only from a run of
the seeded camera."""
from __future__ import annotations

from typing import Any, Callable, Collection, List, Mapping, Optional, Tuple

from nxs import generations
from nxs.suite import generate_passes, schema, write


def ran(doc, running: Callable[[], Mapping[str, Mapping[str, Mapping[str, int]]]]) -> Tuple[str, ...]:
    """Lay what each running root of the current generation runs over the seed `doc`: the head each
    link runs (`headed`), then the rows each node serves, each root's values by node as `running` reads
    them. Answers the lines of the heads it took; () where no generation is current."""
    generation = generations.current()
    if generation is None:
        return ()
    path = str(generation.declaration_file())
    reads = running()
    lines = headed(doc, schema.read_declaration(path), set(reads))
    if not reads:
        return lines
    rig = schema.load(path)
    for root in rig.roots:
        if root.name in reads:
            _served(doc, rig, generate_passes.served(rig, root, reads[root.name]))

    return lines


def _served(doc, rig, served: Mapping[str, Mapping[str, int]]) -> None:
    """Each node of `doc` that `rig` states with the same type set to the rows it serves, `served` by
    node, under the parameters the seed states."""
    nodes = doc.get("nodes") or {}
    for name, rows in served.items():
        seeded = nodes.get(name)
        if seeded is not None and seeded.get("type") == rig.graph.nodes[name].type:
            write.set_rows(doc, name, {**generate_passes.tokens(rig, name, rows), **(seeded.get("parameters") or {})})


def headed(doc, running, roots: Collection[str]) -> Tuple[str, ...]:
    """Each camera of the seed `doc` on an NXS Pod's head where the running declaration `running` runs
    another head at the same link of a root of `roots`, retyped to the head it runs: the line of each."""
    lines: List[str] = []
    for name, node in (running.get("nodes") or {}).items():
        seeded = (doc.get("nodes") or {}).get(name)
        place = _link(running, name)
        if seeded is None or place is None or place[0] not in roots or _link(doc, name) != place:
            continue
        if seeded.get("type") != node.get("type"):
            lines.append(f"link {place[1]}: the NXS Pod runs {seeded.get('type')}, the port runs the head as "
                         f"{node.get('type')}; seeding {node.get('type')}")
            write.add_node(doc, name, node.get("type"), {})

    return tuple(lines)


def _link(doc, camera: str) -> Optional[Tuple[str, str]]:
    """The root and the link letter of the camera `camera` on an NXS Pod's head in `doc`, by its
    connections: the head, the NXS Pod's serializer, the NXS Hub's link and the connector the NXS Hub
    takes. None for a camera on no NXS Pod's head behind a link."""
    head = _end(doc, camera, "csi")
    if not head.endswith(".head"):
        return None
    serializer = _end(doc, head.split(".")[0], "ser").split(".")[0]
    nxs_hub, _, letter = _end(doc, serializer, "gmsl").partition(".gmsl.")
    root = _end(doc, nxs_hub, "csi").partition(".")[2]

    return (root, letter) if root and letter else None


def _end(doc, node: str, port: str) -> str:
    """The first end the port `port` of `node` connects to in `doc`, "" for none."""
    targets: Any = (doc.get("connections") or {}).get(f"{node}.{port}") or ()

    return str(targets[0]) if targets else ""


__all__ = ["headed", "ran"]
