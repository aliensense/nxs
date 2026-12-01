# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The personality family's files law: what a generation keeps of the
assets its graph's personalities and pods run, every node read, in a root or
not. Each model a node's personality names (`MODEL`) is kept as
`models/<name>-<sha256>` with the bytes the installed assets carry, and the
assets' `manifest.yaml` beside them. The pods step pushes a model from those
bytes to the partition of the device that runs it: the NXS Pod whose socket
a click joins, or the NXS Module a module personality types. An NXS Pod on
its own bus keeps the image it converges to as `firmware/<build>.bin`,
which the pods step flashes. A pod inside a root keeps it there too: its
root's flash step names its build, and the owner flashes it from that file."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

from nxs import discovery, version
from nxs.personality import firmware_store
from nxs.personality.description_pod import FIRMWARE as PIN
from nxs.finding import InfeasibleConfig
from nxs.laws import Laid
from nxs.personality.records_model import Model

#: The folder a root keeps its models in, and the assets' manifest it keeps beside them.
MODELS, MANIFEST = "models", "manifest.yaml"
#: What a refusal names when the installed assets do not carry a model's bytes.
INSTALL = "nxs install"
#: The folder a generation keeps the firmware of each NXS Pod in.
FIRMWARE = "firmware"


def files(graph: Any, composed: Any) -> Laid:
    """Each model a node of `graph` runs, in a root or not, by `models/<name>-<sha256>`, with the
    assets' manifest beside them, and the firmware of each NXS Pod by its build, by
    `firmware/<build>.bin` (`_firmware`). A node's personality is read by its type. InfeasibleConfig
    names a model the installed assets do not carry, or carry with other bytes (SW-34)."""
    del composed  # A pod keeps its firmware alike in a root or not, and a model is the graph's.
    out: Dict[str, bytes] = {f"{MODELS}/{name}-{digest}": Path(path).read_bytes()
                             for name, digest, path in _models(graph)}
    manifest = Path(discovery.PERSONALITY_DIR) / MANIFEST
    if out and manifest.is_file():
        out[MANIFEST] = manifest.read_bytes()
    out.update(_firmware(graph))
    return Laid(files=out)


def _firmware(graph: Any) -> Dict[str, bytes]:
    """The image each NXS Pod this host converges to, by `firmware/<build>.bin`, one file a build:
    the build its banner names, else the image's own file name. A pod on its own bus and a pod
    inside a root keep it alike, and a root's flash step names the build. An NXS Module, which has
    no click socket, keeps none: this nxs leaves its firmware as it runs. A rig with no host keeps
    none, since its pods are a module's to reach, and a pod nothing pins to an image the store
    holds keeps none either."""
    out: Dict[str, bytes] = {}
    if graph.host() is None:
        return out
    for node in graph.nodes.values():
        kept = _kept(node) if node.is_pod() and node.socket() is not None else None
        if kept is not None:
            out[f"{FIRMWARE}/{kept[0]}.bin"] = kept[1]
    return out


def _kept(node: Any) -> Optional[Tuple[str, bytes]]:
    """The name and the bytes of the image the NXS Pod `node` converges to, None where the store
    holds none. Refused where the store holds the tool's release under another build alone, which
    `nxs install` lays."""
    try:
        image = _converged_image(node.pins.get(PIN))
    except firmware_store.OtherBuild as other:
        raise InfeasibleConfig(f"nodes.{node.name}: {other}", alternatives=[INSTALL]) from None
    if image is None:
        return None
    build = firmware_store.image_identity(image)
    return build or Path(image).stem, Path(image).read_bytes()


def _converged_image(pin: Optional[str]) -> Optional[str]:
    """The store's image of the version `pin` names, else the tool's release that carries the tool's
    build; None in a source checkout with no pin, and where the store holds no such image.
    `firmware_store.OtherBuild` where it holds the release under another build alone."""
    wanted, build = (pin, None) if pin else (version.tool_base_version(), version.tool_build_identity())
    try:
        return firmware_store.find_image(firmware_store.FIRMWARE_DIR, wanted, build) if wanted else None
    except firmware_store.OtherBuild:
        raise
    except (OSError, ValueError):
        return None


def _models(graph: Any) -> Iterator[Tuple[str, str, str]]:
    """Each model the graph's personalities name, in the declaration's order of its nodes: its
    name, its SHA-256 and its file in the installed assets. The device that runs it is the NXS Pod
    whose socket the node feeds, else the node itself, a module its personality types."""
    for name, node in graph.nodes.items():
        personality = node.type.replace("-", "_")
        model = _named(personality)
        if model is not None:
            yield _carried(model, graph.pod_fed_by(name) or name, personality)


def _named(personality: str) -> Optional[Model]:
    """The model the personality `personality` names, None for a type that is no click or module
    personality, one that does not load, or one that names no model."""
    if not discovery.is_click_personality(personality):
        return None
    try:
        model = getattr(discovery.load_click_personality(personality), "MODEL", None)
    except Exception:       # noqa: BLE001 (its node's description refuses a personality that does not load)
        return None
    return model if isinstance(model, Model) else None


def _carried(model: Model, runner: str, personality: str) -> Tuple[str, str, str]:
    """`model`'s name, SHA-256 and file as the installed assets carry it. Refused where they carry
    none of its name, or carry it with other bytes."""
    name = str(model.name)
    entry = discovery.installed_model(name)
    said = f"nodes.{runner}: {personality} runs the model {name}"
    if entry is None:
        raise InfeasibleConfig(f"{said}, which the installed assets do not carry", alternatives=[INSTALL])
    if entry["sha256"] != model.sha256:
        raise InfeasibleConfig(f"{said} {model.sha256[:12]}, and the installed assets carry {name} "
                               f"{entry['sha256'][:12]}, another model", alternatives=[INSTALL])
    return name, model.sha256, str(Path(discovery.store_dir()) / entry["file"])
