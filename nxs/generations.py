# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The generation store: each compose a caller records, as a numbered directory of the store.

A generation holds `record.yaml` (its id, date, release, build, the sha256 of the declaration and
of its report, and per root and per file its CRC-32 and sha256), `declaration.yaml`, each root's
image `roots/<root>.nxs` with what its `Composed` holds beside it in `roots/<root>.yaml`, each
variant's image `roots/<root>/<key>.nxs`, each plan file `files/<name>-<crc8>.nxs` and each law
file at the relative name its law gives. `blobs/<sha256>` holds each file's bytes once, linked
into every generation that holds them, and `activations/<n>/<root>.yaml` each activation of a
root: the followed values a set chose, by node and row, until the next activation empties it, or the
settle of the boot the generation waited for (`nxs.holder_roots.chosen_moved`). `current` names the
generation that runs, and `waits` beside it the generation a compose that stopped for a reboot
recorded, with that boot's id, until a later boot moves `current` to it (`settle_boot`). The store names
no hardware and reads no state file: a caller hands `stage` what it compiled."""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import datetime
import fcntl
import hashlib
import os
import shutil
import stat
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Tuple

import yaml

from nxs._generated_constants import NxsDriverImage
from nxs.finding import Finding, LockRefused
from nxs.laws import LawFile
from nxs.records import context
from nxs.records.fields import RecordError
from nxs.records.graph import loads
from nxs.roots import Composed
from nxs import store as state_store
from nxs.store import as_yaml, file_bytes, from_yaml, load_yaml
from nxs.suite.write import TextDumper
from nxs.suite.compile import Compiled

#: A directory under the shared store's root: setgid, so nxsd and the operator both write it.
_GROUP_DIR = 0o2775
#: The release this tool records, MAJOR.MINOR.PATCH.
_RELEASE = f"{NxsDriverImage.NXS_MAJOR}.{NxsDriverImage.NXS_MINOR}.{NxsDriverImage.NXS_PATCH}"
#: The name that points at the generation that runs, and beside it the one that waits for the next boot
#: with the boot it was named in (`wait`).
_CURRENT, _WAITS = "current", "waits"
#: The lock file a commit and a settle hold, beside the generations (`_committing`).
_LOCK = "lock"
#: A generation's record, beside its files.
_RECORD = "record.yaml"
#: The generations' directory: beside the shared store's own folder, else in the operator's own store.
_GENERATIONS = "generations"
#: The declaration's bytes and the report's, as the compose read them.
_DECLARATION, _REPORT = "declaration.yaml", "hardware.yaml"
#: Where each root's image and its read-back live, and each plan file.
_ROOTS, _FILES = "roots", "files"
#: Beside the generations: each file's bytes once, and each activation of a root.
_BLOBS, _ACTIVATIONS = "blobs", "activations"
#: The keys of a record that name its generation, not what it holds.
_NAMING = ("id", "date")
#: The names a law file never takes: the generation's own.
_OWN = (_RECORD, _DECLARATION, _REPORT, _ROOTS, _FILES)

#: The last read back of each root in this process (`Generation.root`), by generation directory and root: its
#: file's bytes and the root. A generation nothing activated leaves its directory's name to the next one.
_READ: Dict[Tuple[str, str], Tuple[Optional[bytes], Composed]] = {}
#: The last record this process parsed of each generation, by its directory: the file's text and its document.
_RECORDS: Dict[str, Tuple[str, Dict[str, Any]]] = {}


def _crc(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _plan_file(name: str, crc: int) -> str:
    """Where the plan file `name` of CRC-32 `crc` lives in a generation, the form a run's store reads."""
    return f"{_FILES}/{name}-{int(crc) & 0xFFFFFFFF:08x}.nxs"


def _made(path: Path) -> Path:
    """`path` made with its parents, each under the shared store's root its group's to write."""
    path.mkdir(parents=True, exist_ok=True)
    system = Path(state_store.SYSTEM_STATE_DIR)
    for made in (p for p in (path, *path.parents) if system in p.parents):
        with contextlib.suppress(OSError):
            os.chmod(made, _GROUP_DIR)
    return path


def _land(path: Path, data: bytes) -> None:
    """`data` at `path` whole or not at all: written under a private name beside it, then renamed over it."""
    aside = _made(path.parent) / f".{path.name}.{os.getpid()}"
    aside.write_bytes(data)
    os.chmod(aside, 0o664)
    os.replace(aside, path)


def _load(path: Path) -> Dict[str, Any]:
    """The YAML document at `path`, {} where it does not read or holds no mapping."""
    try:
        doc = load_yaml(path.read_text())
    except (OSError, yaml.YAMLError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _composed_doc(composed: Composed) -> Dict[str, Any]:
    """What `roots/<root>.yaml` holds of `composed`: every field but its name and its bytes."""
    return {
        "slices": {node: {"port": b.port, "name": b.name, "index": b.index,
                          "values": [[v.name, v.width] for v in b.values]} for node, b in composed.slices.items()},
        "rows": as_yaml(composed.rows), "tree": as_yaml(composed.tree),
        "resources": [[node, port, value] for (node, port), value in composed.resources.items()],
        "entries": as_yaml(composed.entries), "consumers": as_yaml(composed.consumers),
        "needs": as_yaml(composed.needs), "variants": as_yaml(composed.variants),
        "own_values": as_yaml(composed.own_values),
        "attributes": as_yaml(composed.attributes), "files": [[name, crc] for name, crc in composed.files],
        "images": {node: [name, crc] for node, (name, crc) in composed.images.items()},
        "facts": as_yaml(composed.facts)}


def _composed(name: str, image: bytes, doc: Mapping[str, Any], files: Mapping[Tuple[str, int], bytes]) -> Composed:
    """A root's `Composed` from its image, its `roots/<root>.yaml` and the plan files it names."""
    slices = {node: context.Block(b["port"], b["name"], b["index"], tuple(context.Value(*v) for v in b["values"]))
              for node, b in _held(doc, "slices", {}).items()}
    return Composed(name=name, image=image, files=files, slices=slices, rows=from_yaml(_held(doc, "rows", {})),
                    tree=from_yaml(_held(doc, "tree", {})),
                    resources={(node, port): value for node, port, value in _held(doc, "resources", ())},
                    entries=_held(doc, "entries", {}), consumers=from_yaml(_held(doc, "consumers", [])),
                    needs=from_yaml(_held(doc, "needs", [])), variants=_held(doc, "variants", {}),
                    own_values=_held(doc, "own_values", {}),
                    attributes=_held(doc, "attributes", {}),
                    images={node: (name, crc) for node, (name, crc) in _held(doc, "images", {}).items()},
                    facts=_held(doc, "facts", {}))


def _held(doc: Mapping[str, Any], key: str, empty: Any) -> Any:
    """What a root's `roots/<root>.yaml` holds under `key`, `empty` where it holds nothing."""
    return doc.get(key) or empty


def _values_text(values: Mapping[str, Mapping[str, int]]) -> str:
    """`values` as one line: `cam0-A mode=7, cam0-B mode=7`."""
    return ", ".join(f"{node} " + " ".join(f"{row}={value}" for row, value in rows.items())
                     for node, rows in values.items())


def _inside(name: str) -> bool:
    """Whether the relative name `name` stays inside a generation."""
    parts = PurePosixPath(name).parts
    return bool(parts) and not PurePosixPath(name).is_absolute() and ".." not in parts


@dataclasses.dataclass(frozen=True)
class Generation:
    """One generation of the store: its number and its directory."""

    id: int
    path: Path

    def record(self) -> Mapping[str, Any]:
        """Its `record.yaml`."""
        try:
            text = (self.path / _RECORD).read_text()
        except OSError:
            return {}
        held = _RECORDS.get(str(self.path))
        if held is None or held[0] != text:
            held = _RECORDS[str(self.path)] = (text, _load(self.path / _RECORD))
        return copy.deepcopy(held[1])

    def declaration(self) -> bytes:
        """The declaration's bytes it was composed from."""
        return (self.path / _DECLARATION).read_bytes()

    def declaration_file(self) -> Path:
        """The recorded declaration's file, the one `declaration` reads. A reader takes the report
        beside it from `hardware_path(str(g.declaration_file()))`, or from `report`."""
        return self.path / _DECLARATION

    def report(self) -> Optional[bytes]:
        """The report's bytes beside the declaration, None where the compose had none."""
        return file_bytes(self.path / _REPORT)

    def roots(self) -> Tuple[str, ...]:
        """The names of its roots."""
        return tuple(self.record().get("roots") or {})

    def root(self, name: str) -> Composed:
        """The root `name`: its image (`_whole`) with `roots/<root>.yaml` read back. RecordError, with the compose
        that writes a whole generation, where that file does not read, since the image alone states no consumer and
        no fact."""
        image = self._whole(name)
        key, path = (str(self.path), name), self.path / _ROOTS / f"{name}.yaml"
        stands, held = file_bytes(path), _READ.get(key)
        if held is None or (held[0], held[1].image) != (stands, image):
            if not (doc := _load(path)):
                fact = f"{_ROOTS}/{name}.yaml of generation {self.id} does not read"
                raise RecordError(str(Finding(name, fact, ["nxs compose"])))
            files = {(n, c): self.find(n, c) for n, c in doc.get("files") or ()}
            held = _READ[key] = (stands, _composed(name, image, doc, files))
        return held[1]

    def _whole(self, name: str) -> bytes:
        """The image of the root `name`. KeyError for a root the generation lacks. RecordError, with the compose that
        writes a whole generation, for one whose image file is gone, or cut or empty as a power cut leaves it."""
        image = self.image(name)
        if image is None and name not in self.roots():
            raise KeyError(f"generation {self.id} holds no root {name}")
        if image is None or (_crc(image) not in self.crcs(name) and not loads(image)):
            held = f"generation {self.id} holds {'no' if image is None else 'a damaged'} image file of it"
            raise RecordError(str(Finding(name, held, ["nxs compose"])))
        return image

    def image(self, root: str) -> Optional[bytes]:
        """The image of `root`, None for a root it does not hold."""
        return file_bytes(self.path / _ROOTS / f"{root}.nxs")

    def image_at(self, root: str, values: Mapping[str, Mapping[str, int]]) -> Optional[bytes]:
        """The image of `root` at the variant whose values are `values`, None for none. LookupError,
        in one line, for a root whose owner loads no image from it (`Compiled.loads_generation`)."""
        entry = self._entry(root)
        if "variants" in entry and entry["variants"] is None:
            raise LookupError(f"generation {self.id} keeps {root} at its root image alone, since its owner "
                              f"loads no variant: {_values_text(values)} runs as a root of its own")
        variants = entry.get("variants") or {}
        key = next((key for key, variant in variants.items() if variant.get("values") == values), None)
        return None if key is None else file_bytes(self.path / _ROOTS / root / f"{key}.nxs")

    def crcs(self, root: str) -> FrozenSet[int]:
        """The CRC-32 of `root`'s image and of each of its variants."""
        entry = self._entry(root)
        images = [entry.get("image") or {}, *(entry.get("variants") or {}).values()]
        return frozenset(image["crc32"] for image in images if "crc32" in image)

    def find(self, name: str, crc: int) -> Optional[bytes]:
        """The plan file `name` of CRC-32 `crc`: what an owner asks its store."""
        return file_bytes(self.path / _plan_file(name, crc))

    def named(self, name: str) -> Optional[Path]:
        """The law file at the relative name `name`, None for none."""
        path = self.path / name
        return path if _inside(name) and path.is_file() else None

    def lacks(self, root: str, values=None) -> Optional[str]:
        """What it lacks to bring `root` up at `values`, None for nothing."""
        image = self.image(root) if values is None else self.image_at(root, values)
        if image is None:
            return f"holds no image of {root}" + ("" if values is None else f" at {_values_text(values)}")
        for name, crc in _load(self.path / _ROOTS / f"{root}.yaml").get("files") or ():
            data = self.find(name, crc)
            if data is None:
                return f"holds no {name} 0x{crc:08x}, a file the image of {root} names"
            if _crc(data) != crc:
                return f"holds {name} 0x{crc:08x} with bytes of another CRC-32, a file the image of {root} names"
        return None

    def _entry(self, root: str) -> Mapping[str, Any]:
        """What the record says of `root`."""
        return (self.record().get("roots") or {}).get(root) or {}


@dataclasses.dataclass(frozen=True)
class Staged:
    """A generation `stage` holds aside for its store until `commit` writes and numbers it: its record
    but for its id and date, and each file's bytes by its place, stored once under `blobs/` or as it is."""

    store: Path
    body: Mapping[str, Any]
    blobbed: Mapping[str, bytes]
    plain: Mapping[str, bytes]


@dataclasses.dataclass(frozen=True)
class View:
    """One generation as a block's program is handed it: every root by its name, each with what was
    settled at the block's own member there by its own port, {} where the root holds none of it,
    and each file its family's files law wrote, by its relative name. It holds nothing of another
    member, and the tool and nxsd read it from the same store."""

    member: str
    attributes: Mapping[str, Mapping[str, Mapping[str, Any]]]
    files: Mapping[str, Path]

    @classmethod
    def of(cls, generation: Generation, member: str, family: str) -> View:
        """The view of `generation` the member `member` of `family` is handed."""
        attributes = {name: copy.deepcopy(generation.root(name).attributes.get(member) or {})
                      for name in generation.roots()}
        written = [entry["name"] for entry in generation.record().get("files") or () if entry.get("by") == family]

        return cls(member, attributes, {name: generation.path / name for name in written})

    @property
    def roots(self) -> Tuple[str, ...]:
        """The names of the generation's roots."""
        return tuple(self.attributes)


def root() -> Path:
    """The store of this machine's generations: beside the shared store's own folder where the machine has one
    (`store.has_shared_store`), else in the operator's own."""
    # Named, never created: a dry run reads the generations and writes nothing.
    return _places()[0]


def _places() -> Tuple[Path, Path]:
    """The two places a machine's generations may lie in, the one the tool reads (`root`) first."""
    shared, home = Path(state_store.SYSTEM_STATE_DIR) / _GENERATIONS, state_store.home_dir() / _GENERATIONS

    return (shared, home) if state_store.has_shared_store() else (home, shared)


def left_behind(where: str = "") -> Optional[Finding]:
    """What a program that finds no generation says at `where` in place of its own line, where the store it reads
    keeps none and the other place does (`_places`): the generation `current` names there, else the newest. A shared
    store begins empty beside the generations at home, and the compose records one in it. One whose own folder is
    removed leaves its generations in the root, and the line names the ways out of that (`_no_folder`), since a
    compose would record a generation at home beside the one that ran. Nothing is moved or copied. None where the
    store that is read keeps a generation, and where neither place does."""
    read, other = _places()
    stands = None if every(read) else _standing(other)
    if stands is None:
        return None
    lacks, ways = ("", ["nxs compose"]) if state_store.has_shared_store() else _no_folder(other, only=True)

    return Finding(where, f"no generation in {read}: {_dated(stands)} stands in {other}{lacks}", ways)


def passed_over(where: str = "") -> Optional[Finding]:
    """What a program says once at its start where it reads a generation at home while the shared store's root
    keeps some: the store's own folder was removed, for its locks for example, and the generation the machine ran
    last lies in the root. That the home keeps a generation does not make it the right store. The line names both
    and the ways out (`_no_folder`). None where the shared store stands, and where either place keeps none
    (`left_behind`)."""
    read, other = _places()
    if state_store.has_shared_store() or (stands := _standing(other)) is None or (runs := _standing(read)) is None:
        return None
    lacks, ways = _no_folder(other, only=False)

    return Finding(where, f"{_dated(runs)} in {read} is read: {_dated(stands)} stands in {other}{lacks}", ways)


def _standing(store: Path) -> Optional[Generation]:
    """The generation `current` names in `store`, else the newest it keeps, None where it keeps none."""
    kept = every(store)

    return (current(store) or kept[-1]) if kept else None


def _dated(generation: Generation) -> str:
    """`generation` by its number and its record's date, which a person compares: each store counts its own numbers,
    so 1 in one may be newer than 7 in the other. The tool compares none, since a machine's clock may be wrong."""
    date = generation.record().get("date")

    return f"generation {generation.id}" + (f" of {date}" if date else "")


def _no_folder(kept: Path, only: bool) -> Tuple[str, List[str]]:
    """What a line says of the shared store's own folder where none stands beside the generations `kept` of its root,
    and the ways out: the folder made again (`store.shared_step`), or the generations moved aside by a person who
    means the store at home. That one is no way out where they are the `only` ones of the machine. Another thing of
    the folder's name, as a symlink to a disk that is not mounted, is shown in place of the first, since no folder
    is made over it."""
    folder = Path(state_store.SYSTEM_STATE_DIR) / state_store.SHARED_DIR
    lacks, step = (f"{folder} is no directory", f"ls -l {folder}") if os.path.lexists(folder) else \
        (f"there is no {folder}", state_store.shared_step())

    aside = f"sudo mv {kept} {kept}.old, where you mean the store in your home"

    return f", and {lacks}", [step] if only else [step, aside]


def at_start() -> Optional[Finding]:
    """What a command says once of the store it reads, before anything else: that the shared root does not open
    (`closed_root`), or that a generation there is passed over (`passed_over`). Both cannot hold, since a root
    that does not open shows no generation."""
    return closed_root() or passed_over()


def closed_root() -> Optional[Finding]:
    """What a command says once where the shared store's root, `/var/lib/aliensense`, stands and does not open for
    this user: whether a shared store stands in it does not read, so this user's programs read the one at home,
    while root's and the group's read a shared one that stands. It names the store that is read, and the step into
    the root's group where the group opens it (`store.group_step`). None where the root opens or none stands."""
    shared = state_store.SYSTEM_STATE_DIR
    if not os.path.isdir(shared) or os.access(shared, os.X_OK):
        return None
    step = state_store.group_step(shared, stat.S_IXGRP)

    return Finding("", f"{shared} does not open for this user, so the store read is {state_store.home_dir()}",
                   [step] if step is not None else [])


def pointer(store: Optional[Path] = None) -> Path:
    """The path that names the current generation."""
    return (root() if store is None else Path(store)) / _CURRENT


def _root_entry(name: str, compiled: Compiled, blobbed: Dict[str, bytes], plain: Dict[str, bytes]) -> Dict[str, Any]:
    """The record's entry of root `name`, its image, variants, plan files and read-back placed. A
    root whose owner loads no image from the generation records its variants as none at all (null)."""
    composed = compiled.composed
    blobbed[f"{_ROOTS}/{name}.nxs"] = composed.image
    plain[f"{_ROOTS}/{name}.yaml"] = yaml.dump(_composed_doc(composed), Dumper=TextDumper, sort_keys=False).encode()
    variants = {}
    for key, image in compiled.variants.items():
        blobbed[f"{_ROOTS}/{name}/{key}.nxs"] = image
        variants[key] = {"values": as_yaml(composed.variants.get(key) or {}), "crc32": _crc(image),
                         "sha256": _sha256(image)}
    for (file_name, crc), data in composed.files.items():
        blobbed[_plan_file(file_name, crc)] = data
    image = composed.image

    return {"image": {"crc32": _crc(image), "sha256": _sha256(image), "size": len(image)},
            "variants": variants if compiled.loads_generation else None}


def _law_files(files: Mapping[str, LawFile], blobbed: Dict[str, bytes]) -> Dict[str, str]:
    """Each law file of `files` placed at its relative name; ValueError for a name outside the
    generation or one of its own. Each name, sorted, with the family whose law laid it."""
    for name, laid in files.items():
        if not _inside(name) or PurePosixPath(name).parts[0] in _OWN:
            raise ValueError(f"the law file {name} of {laid.family} names no place of its own in a generation")
        blobbed[name] = laid.data

    return {name: files[name].family for name in sorted(files)}


def stage(declaration: bytes, report: Optional[bytes], compiled: Mapping[str, Compiled], build: str,
          store: Optional[Path] = None, files: Mapping[str, LawFile] = {}) -> Staged:
    """A generation of `declaration`, its `report`, every root `compiled` holds and the law `files`
    the recorder gathered (`laws.files_of`), for `build`, held aside for `store` until `commit` writes
    and numbers it."""
    blobbed: Dict[str, bytes] = {}
    plain = {_DECLARATION: bytes(declaration)}
    if report is not None:
        plain[_REPORT] = bytes(report)
    roots = {name: _root_entry(name, compiled[name], blobbed, plain) for name in sorted(compiled)}
    laid = _law_files(files, blobbed)
    plans = sorted({key for one in compiled.values() for key in one.composed.files})
    listed = [{"name": name, "crc32": crc, "sha256": _sha256(blobbed[_plan_file(name, crc)])} for name, crc in plans]
    listed += [{"name": name, "crc32": None, "sha256": _sha256(blobbed[name]), "by": by} for name, by in laid.items()]
    body = {"release": _RELEASE, "build": build,
            "declaration": {"sha256": _sha256(declaration)},
            "report": None if report is None else {"sha256": _sha256(report)}, "roots": roots, "files": listed}

    return Staged(store=root() if store is None else Path(store), body=body, blobbed=blobbed, plain=plain)


def same(staged, generation: Optional[Generation]) -> bool:
    """Whether `staged` holds what `generation` holds, so a commit would record nothing new."""
    if generation is None:
        return False
    if {key: value for key, value in generation.record().items() if key not in _NAMING} != dict(staged.body):
        return False
    top = generation.path
    held = {str(p.relative_to(top)): p for p in top.rglob("*") if p.is_file() and p != top / _RECORD}
    files = {**staged.blobbed, **staged.plain}

    return set(held) == set(files) and all(held[place].read_bytes() == data for place, data in files.items())


def _blob(base: Path, target: Path, data: bytes) -> None:
    """`target` as a second name of the blob of `data`, the blob written once."""
    blob = base / _BLOBS / _sha256(data)
    if not blob.is_file():
        _land(blob, data)
    _made(target.parent)
    try:
        target.hardlink_to(blob)
    except OSError:
        # A store on a file system with one name a file keeps a copy.
        target.write_bytes(data)


def _point(base: Path, number: int) -> None:
    """`current` names generation `number`, replaced by a rename of a symlink staged under this process's own
    name, so two processes that point at once each land whole; a `current` that names it
    already is left as it is, so a reader that holds it reads the same pointer."""
    if (base / _CURRENT).is_symlink() and os.readlink(base / _CURRENT) == str(number):
        return
    staged = base / f".{_CURRENT}.{os.getpid()}.tmp"
    staged.unlink(missing_ok=True)
    os.symlink(str(number), staged)
    os.replace(staged, base / _CURRENT)


def commit(staged, current: bool = True) -> Generation:
    """`staged` as the store's next generation, the one `current` names where `current` is true. A commit
    holds the store's lock from the number it reads to the generation it lands
    (`_committing`), so two commits at once, as a compose from two shells, land two generations, each
    whole."""
    base = staged.store
    _made(base)
    with _committing(base):
        return _landed(staged, base, current)


@contextlib.contextmanager
def _committing(base: Path):
    """The store `base` locked exclusive with `flock` for one commit or settle, the next waiting for it. The lock is
    a file's that the owner and the group alone open (`store.open_lock`): any user may open the directory, and hold
    a lock of it for ever."""
    fd = state_store.open_lock(base / _LOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _landed(staged, base: Path, current: bool) -> Generation:
    """`staged` written aside and renamed into `base` as its next generation, made current where `current`."""
    number = max([g.id for g in every(base)], default=0) + 1
    aside = base / f".{number}.tmp"
    shutil.rmtree(aside, ignore_errors=True)
    _made(aside)
    for place, data in staged.blobbed.items():
        _blob(base, aside / place, data)
    for place, data in staged.plain.items():
        _made((aside / place).parent)
        (aside / place).write_bytes(data)
    date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = {"id": number, "date": date, **staged.body}
    (aside / _RECORD).write_text(yaml.dump(doc, Dumper=TextDumper, sort_keys=False))
    os.replace(aside, base / str(number))
    if current:
        _point(base, number)

    return Generation(number, base / str(number))


def every(store: Optional[Path] = None) -> List[Generation]:
    """Every generation the store keeps."""
    base = root() if store is None else Path(store)
    try:
        names = os.listdir(base)
    except OSError:
        return []
    found = [Generation(int(n), base / n) for n in names if n.isdigit() and (base / n / _RECORD).is_file()]

    return sorted(found, key=lambda g: g.id)


def current(store: Optional[Path] = None) -> Optional[Generation]:
    """The generation `current` names, None for none."""
    base = root() if store is None else Path(store)
    try:
        number = int(os.readlink(base / _CURRENT))
    except (OSError, ValueError):
        return None
    path = base / str(number)

    return Generation(number, path) if (path / _RECORD).is_file() else None


def earlier(store: Optional[Path] = None, generation: Optional[Generation] = None) -> Optional[str]:
    """The fact and the next command where the current generation, or `generation` where given, was
    recorded by an earlier release, whose record names no `id`: this release reads no layout but its
    own, and a compose records the generation again. None where it is this release's, or where none is."""
    now = current(store) if generation is None else generation
    if now is None or "id" in now.record():
        return None

    return earlier_line(now)


def earlier_line(generation: Generation) -> str:
    """The line of `generation` where this release does not read it, with the compose that records it again."""
    return (f"generation {generation.id} was recorded by an earlier release, and this release does not read it\n"
            f"  - nxs compose")


def before(generation: Generation, store: Optional[Path] = None) -> Optional[Generation]:
    """The generation the store kept before `generation`, None for none."""
    earlier = [g for g in every(store) if g.id < generation.id]
    return earlier[-1] if earlier else None


def _kept(base: Path, id: int) -> Generation:
    """The generation `id` of the store `base`. LookupError for one it does not keep."""
    kept = every(base)
    found = next((g for g in kept if g.id == int(id)), None)
    if found is None:
        raise LookupError(f"no generation {id} (kept: {', '.join(str(g.id) for g in kept) or 'none'})")

    return found


def activate(id: int, store: Optional[Path] = None) -> Generation:
    """The generation `id`, which `current` then names, and `waits` gone. A compose and a rollback stop while a
    generation waits for the next boot (`waits_here`), so one that still waits here is of an earlier boot, whose
    settle the store refused: where `id` is another, it goes (`_replaced`). LookupError for one the store does not
    keep."""
    base = root() if store is None else Path(store)
    found = _kept(base, id)
    before, now = waiting(base), current(base)
    _point(base, found.id)
    (base / _WAITS).unlink(missing_ok=True)
    _replaced(before, found, now)

    return found


def wait(id: int, store: Optional[Path] = None) -> Generation:
    """The generation `id`, named in `waits` with the running boot's id, as a compose that stops for a reboot names it:
    `current` keeps naming the generation that runs until a later boot moves it (`settle_boot`). One generation waits
    at most: the one that waited before goes (`_replaced`). The wait and the generation are on the disk when it
    answers. LookupError for one the store does not keep."""
    base = root() if store is None else Path(store)
    found = _kept(base, id)
    before, now = waiting(base), current(base)
    state_store.write_store_file(base / _WAITS, f"{found.id} {state_store.boot_id() or ''}\n")
    # The person who reads the reboot line may cut the power: the generation is on the disk too, not its name alone.
    os.sync()
    _replaced(before, found, now)

    return found


def _replaced(before: Optional[Generation], found: Generation, now: Optional[Generation]) -> None:
    """Remove the generation `before` that waited, None for none, where `found` took its place and it is not `now`,
    the one `current` named: nothing ran it."""
    if before is not None and before not in (found, now):
        discard(before)


def waits_here(store: Optional[Path] = None) -> bool:
    """Whether a generation waits for the next boot (`wait`), so the running one asks the reboot. One named in an
    earlier boot does not: that reboot came, and the store refused its settle (`settle_at_start`)."""
    base = root() if store is None else Path(store)

    return waiting(base) is not None and not _waits_elsewhere(base)


def waiting(store: Optional[Path] = None) -> Optional[Generation]:
    """The generation that waits for the next boot (`wait`), None for none."""
    base = root() if store is None else Path(store)
    named = _waits(base)

    return next((g for g in every(base) if g.id == named[0]), None) if named is not None else None


def settle_boot(store: Optional[Path] = None) -> None:
    """End the wait in a boot other than the one `waits` names: the values a set chose emptied from the record of each
    activation of the roots of the generation that waits, as an activation ends every set, then `current` moved to it,
    then `waits` removed. A settle cut before any of the three leaves `waits`, and the next settle ends it. One refused
    before `current` moves leaves the generation that ran current. Nothing in the boot the wait was named in. Past that
    check a settle holds the store's commit lock (`_committing`) and reads the wait again under it, so of two settles
    at once the second finds none and empties no row a set recorded after the first."""
    base = root() if store is None else Path(store)
    if not _waits_elsewhere(base):
        return
    with _committing(base):
        if not _waits_elsewhere(base):
            return
        if (found := waiting(base)) is not None:
            for name in found.roots():
                if activation(found, name):
                    record_activation(found, name, {})
            _point(base, found.id)
        (base / _WAITS).unlink(missing_ok=True)


def settle_at_start(say: Callable[[str], None], holding: bool = False) -> None:
    """End the wait of this machine's store (`settle_boot`) as each program that reads `current` starts, before it
    does. A store that refuses it, as one of another user, on a full or a read-only file system or one whose lock file
    is refused, is said in one line, and the program goes on with the generation `current` names. So is a `waits` that
    names no generation the store keeps, as one a power cut left empty, with the compose that ends it. Where another
    process holds the roots, as nxsd does, the wait is its to end: it runs the generation `current` named at its start,
    and a move would name another beside it. `holding` where the caller holds them itself."""
    base = root()
    try:
        # Read before `waits` is looked for, since another start may settle it between the two.
        if waiting(base) is None and (base / _WAITS).exists():
            say(f"{base / _WAITS}: names no generation the store keeps\n  - nxs compose")
            return
        if _waits_elsewhere(base) and (holding or not _roots_held()):
            settle_boot(base)
    except (OSError, LockRefused) as refused:
        say(f"{base}: the generation that waits is not made current: {getattr(refused, 'strerror', None) or refused}")


def _roots_held() -> bool:
    """Whether a process holds the roots (`store.HOLDER_LOCK`)."""
    return state_store.holder_of(state_store.run_dir() / state_store.HOLDER_LOCK) is not None


def _waits_elsewhere(base: Path) -> bool:
    """Whether `waits` names a generation in a boot other than the running one, never where the kernel publishes
    no boot's id, since `waits` then names none."""
    named = _waits(base)

    return named is not None and named[1] != (state_store.boot_id() or "")


def _waits(base: Path) -> Optional[Tuple[int, str]]:
    """The number of the generation `waits` names and the boot's id beside it, None where it names none."""
    fields = (file_bytes(base / _WAITS) or b"").decode("ascii", "replace").split()
    if not fields or not fields[0].isdigit():
        return None

    return int(fields[0]), " ".join(fields[1:])


def collect(keep: int = 5, store: Optional[Path] = None) -> List[int]:
    """Remove every generation but the last `keep`, the current one and the one that waits for the next boot
    (`waiting`): the ids removed."""
    base = root() if store is None else Path(store)
    kept = every(base)
    held = {g.id for g in (current(base), waiting(base)) if g is not None}
    removed = []
    for generation in kept[:max(0, len(kept) - int(keep))]:
        if generation.id in held:
            continue
        _remove(base, generation)
        removed.append(generation.id)
    _sweep(base)

    return removed


def discard(generation: Generation) -> None:
    """Remove `generation`, one no activation named current, with the blobs no other generation holds."""
    base = generation.path.parent
    _remove(base, generation)
    _sweep(base)


def _remove(base: Path, generation: Generation) -> None:
    shutil.rmtree(generation.path, ignore_errors=True)
    shutil.rmtree(base / _ACTIVATIONS / str(generation.id), ignore_errors=True)


def _sweep(base: Path) -> None:
    """Remove each blob of `base` no generation names, one another process removed meanwhile passed over."""
    blobs = base / _BLOBS
    for blob in (blobs.iterdir() if blobs.is_dir() else ()):
        with contextlib.suppress(FileNotFoundError):
            if blob.stat().st_nlink <= 1:
                blob.unlink()


def differs(declaration: bytes, store: Optional[Path] = None) -> Optional[Generation]:
    """The current generation where its declaration differs from `declaration`, else None."""
    now = current(store)
    if now is None:
        return None
    recorded = (now.record().get("declaration") or {}).get("sha256")

    return now if recorded != _sha256(declaration) else None


def _activation_path(generation: Generation, root_name: str) -> Path:
    return generation.path.parent / _ACTIVATIONS / str(generation.id) / f"{root_name}.yaml"


def activation(generation: Generation, root: str) -> Mapping[str, Any]:
    """The activation of `root` in `generation`, in the caller's words."""
    return _load(_activation_path(generation, root))


def record_activation(generation: Generation, root: str, entry: Mapping[str, Any]) -> None:
    """Record `entry` as an activation of `root` in `generation`."""
    _land(_activation_path(generation, root), yaml.dump(as_yaml(entry), Dumper=TextDumper, sort_keys=False).encode())


def forget() -> None:
    """Drop every root this process read back."""
    _READ.clear()


__all__ = ["Generation", "View", "activate", "activation", "at_start", "before", "closed_root", "collect", "commit",
           "current", "differs", "discard", "earlier", "every", "forget", "left_behind", "passed_over", "pointer",
           "record_activation", "root", "same", "settle_at_start", "settle_boot", "stage", "wait", "waiting",
           "waits_here"]
