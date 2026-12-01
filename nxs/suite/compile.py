# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The compile loop of `nxs compose`: every root of a loaded declaration composed, each variant
its settle laws name composed at its values where the root's owner loads images from the
generation (`Compiled.loads_generation`), and the graph image export of `nxs compose --dry-run
--out DIR`. The files laws are the generation's, asked once with every root's Composed
(`laws.files_of`), never a root's."""

from __future__ import annotations

import dataclasses
import zlib
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import yaml

from nxs import blocks, roots
from nxs.image_program import load
from nxs.records.graph import read_records
from nxs.roots import Composed

#: The index's file name in an export's directory.
INDEX = "index.yaml"


@dataclasses.dataclass(frozen=True)
class Compiled:
    """One root as the compile loop composed it: the composed root, its image at each variant by
    the variant's key, whether this machine is the root's owner, whether the owner loads images from
    the generation, whether it masters the root's resources and whether the activation reads the
    root as the declaration's port of its name, each as its block states it (`loads_generation`,
    `masters_resources`, `reads_port`). An owner that loads none runs its root images alone
    and changes what it runs by a new root and `ACTIVATE`, so no variant is composed for it (S71.1).
    An owner can own its root while another node masters the root's resources. A block that states
    no `reads_port` has no notion of such a port, so the activation reads none for its root: no
    port record, no consumer that holds it and no loop."""

    composed: Composed
    variants: Mapping[str, bytes] = dataclasses.field(default_factory=dict)
    here: bool = True
    loads_generation: bool = True
    masters_resources: bool = True
    reads_port: bool = True


def compile_roots(rig, compositions=None, *, variants: bool = True) -> Dict[str, Compiled]:
    """Every root of `rig` composed, by its name, at its composition in `compositions` where it
    states one, keyed there by the root's owner node and name (S42.4: two owners may each own a
    root of one name). A variant the laws refuse is left out, as is one the owner's block keeps no
    image of (`_variants`) and a port whose owner names no root there. With `variants` False no
    variant is composed: a caller that reads no variant's image reads the roots alone."""
    stated = compositions if compositions is not None else {}
    compiled: Dict[str, Compiled] = {}
    for root in rig.roots:
        composition = stated.get((root.owner, root.name), roots.Composition())
        view, here = _owned(rig, root, composition)
        if view is None:
            continue
        composed = roots.compose(rig.graph, root, composition)
        loads = _loads(view)
        images = _variants(view, composed) if loads and variants else {}
        compiled[composed.name] = Compiled(composed, images, here, loads, _masters(view, composed), _reads_port(view))
    return compiled


def held(generation, rig) -> Dict[str, Compiled]:
    """The roots `generation` holds as an activation takes them again, by name: each root read back
    (`Generation.root`) with its image at each variant the generation keeps, and whether this
    machine owns it, whether its owner loads images from the generation and whether it masters
    the root's resources, as the owner's block in `rig`, the declaration the generation was
    composed from, states it, each by the name its owner's block gives the root's image. A root
    whose owner loads none holds its root image alone."""
    owned: Dict[str, Tuple[Any, bool]] = {}
    for root in rig.roots:
        view, here = _owned(rig, root, roots.Composition())
        if view is not None:
            owned[roots.image_name(view)] = (view, here)
    out: Dict[str, Compiled] = {}
    for name in generation.roots():
        composed = generation.root(name)
        view, here = owned.get(name, (None, True))
        if view is None:
            out[name] = Compiled(composed, {}, here)
            continue
        loads = _loads(view)
        images = {key: generation.image_at(name, values) for key, values in composed.variants.items()} if loads else {}
        out[name] = Compiled(composed, {key: image for key, image in images.items() if image is not None},
                             here, loads, _masters(view, composed), _reads_port(view))

    return out


def _owned(rig, root, composition) -> Tuple[Any, bool]:
    """The view of `root` at `composition` and whether this machine is its owner; (None, False)
    where the owner names no root at the root's port."""
    view = roots.RootView(rig.graph, root, roots.tree(rig.graph, root, composition), composition)
    if roots.image_name(view) is None:
        return None, False
    owner = view.node(root.owner)
    return view, bool(blocks.find(owner.type).here(owner))


def export(compiled: Mapping[str, Compiled], directory: Path) -> List[Path]:
    """Write `<root>.nxs` for each root of `compiled`, each plan file as `<name>-<crc8>.nxs` and
    `index.yaml` into `directory`: the paths written."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    index: Dict[str, Any] = {}
    for name, one in sorted(compiled.items()):
        image = one.composed.image
        named = sorted(one.composed.files.items())
        written.append(_land(directory / f"{name}.nxs", image))
        written.extend(_land(directory / _file_name(*key), data) for key, data in named)
        index[name] = entry(name, image, [key for key, _data in named])
    written.append(_land(directory / INDEX, yaml.safe_dump({"roots": index}, sort_keys=False).encode()))

    return written


def entry(name: str, image: bytes, files: List[Tuple[str, int]]) -> Dict[str, Any]:
    """The index's entry of the root `name` whose graph image is `image` and whose plan files are
    `files` by name and CRC-32: its file, size and CRC-32, its files, and its schedules and blocks
    by name, each at the index `nxs_graph_run` and `nxs_graph_set` take."""
    records = read_records({int(t): bytes(p) for t, p in load(image).trailer})
    return {"file": f"{name}.nxs", "size": len(image), "crc32": zlib.crc32(image),
            "files": [{"name": file, "crc32": int(crc), "file": _file_name(file, crc)} for file, crc in files],
            "schedules": {s.name: i for i, s in enumerate(records.schedules)},
            "blocks": {b.name: b.block for b in records.blocks}}


def _loads(view: roots.RootView) -> bool:
    """Whether the owner of `view`'s root loads images from the generation, as the owner's block
    states it, else `Compiled`'s default."""
    return _stated(view, "loads_generation")


def _masters(view: roots.RootView, composed: Composed) -> bool:
    """Whether the owner of `view`'s root masters the resources of `composed`, as the owner's block
    states it, else `Compiled`'s default."""
    return _stated(view, "masters_resources", composed)


def _reads_port(view: roots.RootView) -> bool:
    """Whether the activation reads `view`'s root as the declaration's port of its name, as the
    owner's block states it, else False: a block with no such notion has no port to read."""
    return _stated(view, "reads_port", default=False)


def _stated(view: roots.RootView, hook: str, *args: Any, default: Optional[bool] = None) -> bool:
    """The answer of the owner's block of `view`'s root to `hook`, where the block states it, else
    `default` where given, else the default `Compiled` states for the field of that name."""
    answer = getattr(blocks.find(view.node(view.root.owner).type), hook, None)
    if callable(answer):
        return bool(answer(*args))

    return getattr(Compiled, hook) if default is None else default


def _variants(view: roots.RootView, composed: Composed) -> Dict[str, bytes]:
    """The root's image at each variant of `composed`, its values laid over the composition's, by
    the variant's key, where the owner's block keeps it (`keeps_variant`, asked with `composed` and
    the variant composed; every variant where the block states none); none of a variant the laws
    refuse."""
    images: Dict[str, bytes] = {}
    for key, moved in composed.variants.items():
        laid = {node: dict(rows) for node, rows in view.composition.values.items()}
        for node, rows in moved.items():
            laid.setdefault(node, {}).update(rows)
        try:
            variant = roots.compose(view.graph, view.root, dataclasses.replace(view.composition, values=laid))
        except blocks.Refused:
            # The laws refuse the variant's values: the root has no image there.
            continue
        if _stated(view, "keeps_variant", composed, variant, default=True):
            images[key] = variant.image
    return images


def _file_name(name: str, crc: int) -> str:
    """The export's name of the plan file `name` whose bytes' CRC-32 is `crc`: `<name>-<crc8>.nxs`."""
    return f"{name}-{int(crc) & 0xFFFFFFFF:08x}.nxs"


def _land(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


__all__ = ["Compiled", "compile_roots", "export", "held"]
