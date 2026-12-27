# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera's personality as this host holds it, found in the resolution
order of `nxs.discovery.source`: an explicit file, the store's sealed image,
the operator's own, a node package's image, the class compiled. A camera
node's type is its sensor's compatible or its personality's name."""

from __future__ import annotations

import dataclasses
import hashlib
import math
import zlib
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from nxs.camera.laws import SYNC_PACED, SYNC_ROW, CameraLaws
from nxs.description import (Description, DescriptionError, ExecutionModel, PortDirection, PortType, TrailerRecord,
                             from_compiled)


@dataclasses.dataclass(frozen=True)
class Unread:
    """The store's image of a personality that does not read as its camera's: the fact, as the
    line after its link states it, and whether the personality's install follows it."""

    fact: str
    install: bool


@dataclasses.dataclass(frozen=True)
class Personality:
    """A held personality: its name, its image and the image's CRC-32, its
    description, its laws and its parameters (each run parameter's index
    in the image, by name)."""

    name: str
    image: bytes
    crc: int
    description: Description
    laws: Optional[CameraLaws]
    parameters: Mapping[str, Any]


#: Each personality's current build, by its directory: the digest of the files its rank reads (`_key`) and
#: the build. A new digest replaces the entry, so a long-lived nxsd holds one value a personality.
_HELD: Dict[Path, Tuple[str, Optional[Personality]]] = {}


def held(node_type: str) -> Optional[Personality]:
    """The personality of the camera node type `node_type`, None where this host holds none.

    @details A stored image or a compiled class of another sensor is passed
             over for the class beside the type's own facts; a stored image
             that does not read as the camera's keeps its fact (`unread`).
             Facts that ship no program are held by none. DescriptionError
             names a type whose facts do not read, or whose personality does
             not build.
    """
    facts = facts_of(node_type)
    if facts is None:
        return None
    key = _key(facts)
    if key is None:
        return _build(node_type, facts)
    directory, digest = key
    entry = _HELD.get(directory)
    if entry is None or entry[0] != digest:
        entry = (digest, _build(node_type, facts))
        _HELD[directory] = entry

    return entry[1]


def _key(facts) -> Optional[Tuple[Path, str]]:
    """The key a personality is held under: its directory and the SHA-256 of every file the rank reads for its
    type (`source.rank`).

    @details Those are each file in its directory, the store's sealed image of
             its name, and each entry the store an install writes holds for
             its name or its sensor (`discovery.forms`): a source's directory,
             a flat source pair, or the image `<type>/<type>.nxs`. An edit, or
             an install of either form, therefore builds it again. None for
             facts no directory holds.
    """
    from nxs import discovery

    if facts.source is None:
        return None
    directory = Path(facts.source).parent
    entries = [directory, Path(discovery.store_dir()) / f"{facts.name.lower()}{discovery.IMAGE_SUFFIX}",
               *(Path(entry) for key in (facts.name, facts.compatible)
                 for entry in discovery.forms(discovery.PERSONALITY_DIR, key))]
    digest = hashlib.sha256()
    for path in (path for entry in entries for path in _files(entry)):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())

    return directory, digest.hexdigest()


def _files(entry: Path) -> List[Path]:
    """`entry` where it is a file, each file under it in name order where it is a directory; none where
    nothing stands there."""
    if entry.is_dir():
        return sorted(path for path in entry.rglob("*") if path.is_file())

    return [entry] if entry.is_file() else []


def _build(node_type: str, facts) -> Optional[Personality]:
    """The personality the facts of `node_type` build (`held`), None where they ship no program."""
    from nxs.personality.description_pod import pinned

    try:
        laws = CameraLaws.of(facts)
        built = _built(facts)
    except Exception as exc:        # noqa: BLE001 (a personality this host cannot build)
        raise DescriptionError(f"{node_type}: its personality does not build: {exc}") from exc
    if built is None:
        return None
    compiled, image = built
    described = dataclasses.replace(with_facts_rows(pinned(from_compiled(compiled)), facts), laws=laws)
    return Personality(name=facts.name, image=bytes(image), crc=zlib.crc32(image) & 0xFFFFFFFF,
                       description=described, laws=laws,
                       parameters={param.name: index for index, param in enumerate(compiled.params)})


def unread(name: str) -> Optional[Unread]:
    """The fact of the store's image of the personality `name` where it does not read as its camera's.

    @details The store serves an image by its name alone, and `held` passes
             one over for the class beside the facts: the camera block refuses
             it where it states its image. None where the store holds no image
             of the name, or one that reads, and for a name no facts are of.
    """
    facts = facts_of(name)

    return _unread(facts) if facts is not None else None


def install_hint(node_type: str) -> str:
    """The one command that installs the personality of `node_type`.

    @details The product's own installs as its node package, one in the store
             from the operator's directory, a type nothing describes by its slug.
    """
    from nxs import packages
    from nxs.discovery import source

    directory = source.cam_directory(node_type)
    if directory is not None:
        return f"nxs install ./{directory.name}" if source.in_store(directory) else \
            packages.install_alternative(directory.name)
    sealed = _sealed(node_type)
    return packages.install_alternative(sealed.name if sealed is not None else node_type)


def names() -> List[str]:
    """Every cam personality this host holds, each once by the key that reaches it.

    @details The directories of the search path by name in root order, then
             by its compatible each directory an earlier root hides by name,
             then each sealed image by its name, or by its compatible where a
             directory holds the name and none the compatible.
    """
    from nxs.discovery import source

    found = source.cam_directories()
    first: Dict[str, Path] = {}
    for directory in found:
        first.setdefault(directory.name, directory)
    compatibles = _by_compatible(found)
    out = [*first, *(c for c, directory in compatibles.items() if first[directory.name] != directory)]
    for facts in source.sealed_facts():
        key = _sealed_key(facts, first, compatibles)
        if key is not None and key not in out:
            out.append(key)
    return out


def _by_compatible(found: List[Path]) -> Dict[str, Path]:
    """Each compatible the facts of `found` name, by the first directory of `found` that names it,
    in the order of those first directories; facts that do not read name none."""
    from nxs.discovery import source

    named = [(compatible, directory) for directory in found
             if (compatible := source._sensor(directory)) is not None]
    return {compatible: next(d for c, d in named if c == compatible) for compatible, _ in named}


def _sealed_key(facts, first: Mapping[str, Path], compatibles: Mapping[str, Path]) -> Optional[str]:
    """The key that reaches a sealed image: its name where no directory takes it, else its
    compatible where no directory names or describes that; None where a directory reaches both."""
    if facts.name not in first:
        return facts.name
    if facts.compatible not in first and facts.compatible not in compatibles:
        return facts.compatible
    return None


def facts_of(node_type: str):
    """The facts of the cam personality `node_type` names, by its name or its sensor's compatible: its
    directory's, else a sealed image's; None for a type no cam personality is. A camera head's image the
    store holds alone (`_alone`) comes before a directory of the store's earlier location, an installed node
    package or the tree, as a directory installed into the store does, and after a directory of a root
    `$NXS_CAM_PERSONALITIES` names: the rank the program is resolved by (`source.rank`). DescriptionError
    names a directory whose facts do not read."""
    from nxs.discovery import source

    directory = source.cam_directory(node_type)
    alone = _alone(node_type) if directory is None or source.rank(directory) == source.LATER else None
    if alone is not None or directory is None:
        return alone or _sealed(node_type)
    try:
        return source.cam_facts(directory)
    except Exception as exc:        # noqa: BLE001 (facts that do not read: the claim of the type's directory)
        raise DescriptionError(f"{node_type}: {exc}") from exc


def shipped(facts) -> bool:
    """Whether the product ships `facts`: read from a sealed image, or from a directory outside the
    store. A store directory extends the product's set (`nxs install <directory>`)."""
    from nxs.discovery import source

    return facts.source is None or not source.in_store(facts.source.parent)

def _alone(node_type: str):
    """The facts of the camera head's image `nxs install <file>.nxs` landed in the store whose name or sensor
    `node_type` is, by its sensor's compatible (`discovery.installed_image`), else by its personality's name
    (`discovery.installed_head`). None for none."""
    from nxs import discovery
    from nxs.discovery import source

    path = discovery.installed_image(node_type) or discovery.installed_head(node_type)

    return source.image_facts(path) if path is not None else None


def _sealed(node_type: str):
    """The facts of the sealed image whose name or sensor `node_type` is, None for none."""
    from nxs.discovery import source

    return next((f for f in source.sealed_facts() if node_type in (f.name, f.compatible)), None)


def _built(facts) -> Optional[Tuple[Any, bytes]]:
    """`(compiled, image)` of the first source of the facts' personality
    that is a camera's of their sensor (`_sources`); None for none."""
    return next((built for built in map(lambda found: _program(found, facts.compatible), _sources(facts))
                 if built is not None), None)


def _sources(facts) -> Iterator[Any]:
    """What the facts' name resolves to in the order of `source.resolve`,
    then the camera class beside the facts where one stands there."""
    from nxs.discovery import source

    try:
        yield source.resolve(facts.name, compatible=facts.compatible)
    except source.ResolveError:
        pass
    if _camera_class(facts) is not None:
        yield source.directory_source(facts, facts.name)


def _unread(facts) -> Optional[Unread]:
    """The fact of the store's image of the facts' name where it does not read as a camera's of
    their sensor: one the store refuses to serve, one cut short, another kind's, one whose records
    do not read, or another sensor's. None where the store holds no image of the name, or one that
    reads."""
    import os

    from nxs import discovery
    from nxs.discovery import source

    name = facts.name
    if not os.path.isfile(os.path.join(discovery.store_dir(), f"{name.lower()}{discovery.IMAGE_SUFFIX}")):
        return None
    try:
        found = source.resolve(name, compatible=facts.compatible)
    except source.ResolveError as exc:
        return Unread(f"no personality {name} on this host ({exc})", install=True)
    if found.form != source.FORM_IMAGE or found.origin != "store":
        return None
    return _unread_image(found.image, facts)


def _unread_image(image: bytes, facts) -> Optional[Unread]:
    """The fact of the store's image `image` of the facts' name, which loads, where it does not read as a
    camera's of their sensor: another kind's, one whose records do not read, or another sensor's. None for
    one that reads."""
    from nxs.camera import trailer as cam_trailer
    from nxs.image import MODEL_NAMES
    from nxs.personality import records
    from nxs.image_program import load

    name = facts.name
    compiled = load(bytes(image))
    if int(compiled.model) != ExecutionModel.ENTRIES:
        return Unread(f"{name} is a {MODEL_NAMES[compiled.model]} image, not a cam personality", install=True)
    try:
        described = str(cam_trailer.decode_trailer(compiled.trailer)["meta"]["compatible"])
        records.param_map(compiled.trailer)
    except records.RecordError as exc:
        return Unread(f"{name}: {exc}", install=False)
    if described != facts.compatible:
        return Unread(f"{name} describes {described}, not {facts.compatible}", install=True)
    return None


def _camera_class(facts) -> Optional[type]:
    """The camera class of the facts' name in the `.py` beside them, None where the file holds
    none, or no file stands there: facts that ship laws alone."""
    from nxs.camera.dsl import CamPersonality
    from nxs.discovery import source

    path = source.behaviour(facts)
    found = source.class_in(str(path), facts.name) if path is not None else None
    return found if isinstance(found, type) and issubclass(found, CamPersonality) else None


def _program(found, compatible: str) -> Optional[Tuple[Any, bytes]]:
    """`(compiled, image)` of a resolved source where it is a camera's of
    `compatible`: run in entries, its trailer carrying its sensor's mode
    table, its identity naming the compatible."""
    built = _compiled(found, compatible)
    if built is None:
        return None
    compiled, image = built
    records = {int(kind) for kind, _ in compiled.trailer}
    if int(compiled.model) != ExecutionModel.ENTRIES or TrailerRecord.MODES not in records:
        return None
    return (compiled, image) if from_compiled(compiled).type == compatible else None


def _compiled(found, compatible: str) -> Optional[Tuple[Any, bytes]]:
    """`(compiled, image)` of a resolved source: an image loaded, a source of another sensor's facts
    than `compatible` passed over, any other source compiled; None for a click's, an image that does
    not load, or a source passed over."""
    from nxs.discovery import source
    from nxs.image_program import load

    if found.form == source.FORM_CLICK:
        return None
    if found.form == source.FORM_IMAGE:
        try:
            return load(bytes(found.image)), found.image
        except ValueError:
            return None
    if found.facts is not None and found.facts.compatible != compatible:
        return None
    return source.compile_source(found, {})


def with_facts_rows(described: Description, facts) -> Description:
    """The image's description with the rows the facts give that the image
    does not declare: the mode row of a head whose program takes its mode
    privately, first, and its output's clock lane (`csi_clock`), last."""
    from nxs.camera.dsl import HEAD_CONNECTOR

    clock_row = f"{HEAD_CONNECTOR}_clock"
    have = {row.name for row in described.rows}
    first = _mode_row(facts, have)
    last = _clock_row(facts, clock_row) if clock_row not in have else ()
    if not first and not last:
        return described
    return dataclasses.replace(described, rows=(*first, *described.rows, *last))


def _mode_row(facts, have) -> Tuple[Any, ...]:
    """The mode row of a head whose program takes its mode privately, at the facts' default mode,
    else its first; none where the facts run no program mode or the image declares the row."""
    from nxs._generated_constants import NxsDriverImage, NxsMap
    from nxs.records.present import RowPresentation
    from nxs.records.parameters import Parameter

    modes = tuple(facts.program_modes())
    if not modes or "mode" in have:
        return ()
    chosen = str(facts.raw("default_mode") or modes[0])
    return (Parameter(name="mode", unit="", id=NxsMap.ParamId.MODE, kind=NxsDriverImage.ParamKind.RUN,
                      values=tuple(range(len(modes))), default=modes.index(chosen) if chosen in modes else 0,
                      is_range=False, present=RowPresentation(unit="", exponent=0, labels=modes)),)


def _clock_row(facts, clock_row: str) -> Tuple[Any, ...]:
    """The fixed row `clock_row` of the output's clock lane, non-continuous where the facts' capture
    stops the clock between lines."""
    from nxs._generated_constants import NxsMap
    from nxs.records.parameters import fixed_row
    from nxs.records.ports import CLOCK_MODE_LABELS

    stops = bool((facts.raw("capture") or {}).get("clock_noncontinuous"))
    lane = NxsMap.ClockMode.NON_CONTINUOUS if stops else NxsMap.ClockMode.CONTINUOUS
    return (fixed_row(clock_row, lane, label=CLOCK_MODE_LABELS[lane]),)


#: A camera's rate row: its frame rate, in milli-frames per second.
RATE_ROW = "fps"
#: The rate row's milli-frames per second of 1 fps.
_MFPS_PER_FPS = 1000
#: A float rate this close to a whole milli-frame per second is that one.
_ROUNDING = 1e-6
#: The rows an NXS Hub sets for every camera behind it.
_NXS_HUB_ROWS = ("gain", "exposure")
#: The rows a camera serves that a declaration does not stage, with what sets each.
_SET_ELSEWHERE = {
    "trigger": "the NXS Hub's frame sync sets it",
    "line_time": "the graph sets it from the pair's line",
    "black_level": "nxs <port> set <link> black_level sets it on the running camera",
    "flips": "nxs <port> set <link> flips sets it on the running camera",
}


def nxs_hub_of(view):
    """The NXS Hub a camera rides, as a `Peer`: the block that offers the
    frame-sync row (`sync_source`) along the chain its head output feeds,
    past the serializer its `csi.csi` feeds or past the pod and the
    serializer; a GMSL camera's own link's NXS Hub. None on a connector."""
    for peer in view.along(_head_output(view.description), _head_output, 3):
        if any(row.name == SYNC_ROW for row in peer.description.rows):
            return peer
    return None


def _head_output(description) -> str:
    """The port a block feeds the camera chain on: a camera's `csi.csi`, a
    pod's `ser.csi`, its head outputs, or a serializer's `gmsl`, the link it
    feeds; empty for a block that feeds none."""
    return next((p.name for p in description.ports
                 if p.type in (PortType.CSI_SENSOR, PortType.GMSL)
                 and p.direction == PortDirection.OUTPUT), "")


def frame_synced(view) -> bool:
    """Whether the NXS Hub a camera rides declares frame sync in its
    `sync_source` row; an NXS Hub without the row runs free."""
    nxs_hub = nxs_hub_of(view)
    if nxs_hub is None:
        return False
    try:
        return nxs_hub.value(SYNC_ROW) in SYNC_PACED
    except KeyError:
        return False


def declared_mode(view, facts) -> str:
    """The mode a camera's view declares by its mode table index (`mode`),
    the facts' default mode without one."""
    modes = facts.program_modes()
    try:
        index = view.value("mode")
    except KeyError:
        index = -1
    return modes[index] if 0 <= index < len(modes) else str(facts.raw("default_mode"))


def camera_options(view, facts, rates) -> Dict[str, Any]:
    """What a camera's laws narrow on its rows. The rate row spans the
    rates the declared mode runs free at, as whole milli-frames per second
    inside them, held to the row's own span: on a port, the range its port
    laws answer (`PortLaws.range`), else `rates(mode)`, `(floor, ceiling)`
    in fps; under
    the NXS Hub's frame sync it is not declared, the NXS Hub sets the rate. Behind
    an NXS Hub the gain and the exposure are the NXS Hub's. The rows a declaration
    does not stage are not declared."""
    from nxs.suite.options import Option

    rows = {row.name for row in view.description.rows}
    out: Dict[str, Any] = {name: Option(applicable=False, finding=why)
                           for name, why in _SET_ELSEWHERE.items() if name in rows}
    if nxs_hub_of(view) is not None:
        out.update({name: Option(applicable=False, finding=f"behind an NXS Hub the cameras run the "
                                                           f"NXS Hub's {name}")
                    for name in _NXS_HUB_ROWS if name in rows})
    if RATE_ROW not in rows:
        return out
    row = view.description.row(RATE_ROW)
    if frame_synced(view):
        out[RATE_ROW] = Option(applicable=False, finding="under frame sync the NXS Hub sets the rate")
        return out
    mode = declared_mode(view, facts)
    floor, ceiling = _port_rates(view, mode) or (float(fps) for fps in rates(mode))
    lo, hi, step = row.values
    fastest = min(max(lo, math.floor(ceiling * _MFPS_PER_FPS + _ROUNDING)), hi)
    slowest = min(max(lo, math.ceil(floor * _MFPS_PER_FPS - _ROUNDING)), fastest)
    runs = f"{floor:g} to {ceiling:g} fps" if floor < ceiling else f"{ceiling:g} fps only"
    out[RATE_ROW] = Option(span=(slowest, fastest, step), finding=f"{mode} runs free at {runs}")
    return out


def _port_rates(view, mode: str) -> Optional[Tuple[float, float]]:
    """`(floor, ceiling)` of the rates the port a camera's view rides runs `mode` at on the camera's
    link (`PortLaws.range`); None off a port, on a link the composition leaves out or whose camera
    publishes no laws, and where the port's laws run `mode` at no rate there, which their refusal names."""
    from nxs.blocks import Refused
    from nxs.camera.port import PortView
    from nxs.finding import InfeasibleConfig

    root = view.port()
    if root is None:
        return None
    port = PortView.of(root)
    link = next((link.name for link in port.links if link.camera is not None and link.camera.node == view.node
                 and not link.left_out), None)
    if link is None or port.camera_laws(link) is None:
        return None
    try:
        rates = port.laws().range(port, link, mode)
    except (Refused, InfeasibleConfig):
        return None
    return rates.floor, rates.ceiling
