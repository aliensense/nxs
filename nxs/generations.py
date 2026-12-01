# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The generation store: each compose a caller records, as a numbered directory of the store.

A generation holds `record.yaml` (its id, date, release, build, the sha256 of the declaration and
of its report, and per root and per file its CRC-32 and sha256), `declaration.yaml`, each root's
image `roots/<root>.nxs` with what its `Composed` holds beside it in `roots/<root>.yaml`, each
variant's image `roots/<root>/<key>.nxs`, each plan file `files/<name>-<crc8>.nxs` and each law
file at the relative name its law gives. `blobs/<sha256>` holds each file's bytes once, linked
into every generation that holds them, and `activations/<n>/<root>.yaml` each activation of a
root. `current` names the generation that runs. The store names no hardware and reads no state
file: a caller hands `stage` what it compiled."""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import datetime
import fcntl
import hashlib
import os
import shutil
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

import yaml

from nxs._generated_constants import NxsDriverImage
from nxs.laws import LawFile
from nxs.records import context
from nxs.roots import Composed
from nxs.store import file_bytes
from nxs.suite.write import TextDumper
from nxs.suite.compile import Compiled

#: The provisioned machine's state, where the system's store stands when it exists (the state store's
#: `SYSTEM_STATE_DIR`: the kernel reads no group but the contract).
_SYSTEM = "/var/lib/aliensense"
#: A directory under the system's store: setgid, so nxsd and the operator both write it.
_GROUP_DIR = 0o2775
#: The release this tool records, MAJOR.MINOR.PATCH.
_RELEASE = f"{NxsDriverImage.NXS_MAJOR}.{NxsDriverImage.NXS_MINOR}.{NxsDriverImage.NXS_PATCH}"
#: The name that points at the generation that runs.
_CURRENT = "current"
#: A generation's record, beside its files.
_RECORD = "record.yaml"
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

#: Each root this process read back (`Generation.root`), by generation directory, root and its image's CRC-32.
_READ: Dict[Tuple[str, str, int], Composed] = {}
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
    """`path` made with its parents, each under the system's store its group's to write."""
    path.mkdir(parents=True, exist_ok=True)
    system = Path(_SYSTEM)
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
        doc = yaml.load(path.read_text(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (OSError, yaml.YAMLError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _plain(value: Any) -> Any:
    """`value` as YAML holds it: a dataclass as the mapping of its fields, a tuple as a list."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _tuples(value: Any) -> Any:
    """`value` read back from YAML: each list as a tuple, each mapping's items read back the same."""
    if isinstance(value, dict):
        return {key: _tuples(item) for key, item in value.items()}
    if isinstance(value, list):
        return tuple(_tuples(item) for item in value)
    return value


def _composed_doc(composed: Composed) -> Dict[str, Any]:
    """What `roots/<root>.yaml` holds of `composed`: every field but its name and its bytes."""
    return {
        "slices": {node: {"port": b.port, "name": b.name, "index": b.index,
                          "values": [[v.name, v.width] for v in b.values]} for node, b in composed.slices.items()},
        "rows": _plain(composed.rows), "tree": _plain(composed.tree),
        "resources": [[node, port, value] for (node, port), value in composed.resources.items()],
        "entries": _plain(composed.entries), "consumers": _plain(composed.consumers),
        "needs": _plain(composed.needs), "variants": _plain(composed.variants),
        "own_values": _plain(composed.own_values),
        "attributes": _plain(composed.attributes), "files": [[name, crc] for name, crc in composed.files],
        "images": {node: [name, crc] for node, (name, crc) in composed.images.items()},
        "facts": _plain(composed.facts)}


def _composed(name: str, image: bytes, doc: Mapping[str, Any], files: Mapping[Tuple[str, int], bytes]) -> Composed:
    """A root's `Composed` from its image, its `roots/<root>.yaml` and the plan files it names."""
    slices = {node: context.Block(b["port"], b["name"], b["index"], tuple(context.Value(*v) for v in b["values"]))
              for node, b in _held(doc, "slices", {}).items()}
    return Composed(name=name, image=image, files=files, slices=slices, rows=_tuples(_held(doc, "rows", {})),
                    tree=_tuples(_held(doc, "tree", {})),
                    resources={(node, port): value for node, port, value in _held(doc, "resources", ())},
                    entries=_held(doc, "entries", {}), consumers=_tuples(_held(doc, "consumers", [])),
                    needs=_tuples(_held(doc, "needs", [])), variants=_held(doc, "variants", {}),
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
        """The root `name`: its image with `roots/<root>.yaml` read back."""
        image = self.image(name)
        if image is None:
            raise KeyError(f"generation {self.id} holds no root {name}")
        key = (str(self.path), name, _crc(image))
        held = _READ.get(key)
        if held is None:
            doc = _load(self.path / _ROOTS / f"{name}.yaml")
            files = {(n, c): self.find(n, c) for n, c in doc.get("files") or ()}
            held = _READ[key] = _composed(name, image, doc, files)
        return held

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
    """The store of this machine's generations."""
    system = Path(_SYSTEM)
    if system.is_dir():
        return system / "generations"
    # Resolved, never created: a dry run reads the generations and writes nothing.
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "nxs" / "generations"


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
        variants[key] = {"values": _plain(composed.variants.get(key) or {}), "crc32": _crc(image),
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
    """`current` names generation `number`, replaced by a rename; a `current` that names it
    already is left as it is, so a reader that holds it reads the same pointer."""
    if (base / _CURRENT).is_symlink() and os.readlink(base / _CURRENT) == str(number):
        return
    staged = base / f".{_CURRENT}.tmp"
    staged.unlink(missing_ok=True)
    os.symlink(str(number), staged)
    os.replace(staged, base / _CURRENT)


def commit(staged, current: bool = True) -> Generation:
    """`staged` as the store's next generation, the one `current` names where `current` is true. A commit
    holds the store's directory locked from the number it reads to the generation it lands
    (`_committing`), so two commits at once, as a compose from two shells, land two generations, each
    whole."""
    base = staged.store
    _made(base)
    with _committing(base):
        return _landed(staged, base, current)


@contextlib.contextmanager
def _committing(base: Path):
    """The store directory `base` locked exclusive with `flock` for one commit, the next waiting for it."""
    fd = os.open(base, os.O_RDONLY)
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


def activate(id: int, store: Optional[Path] = None) -> Generation:
    """The generation `id`, which `current` then names. LookupError for one the store does not keep."""
    base = root() if store is None else Path(store)
    kept = every(base)
    found = next((g for g in kept if g.id == int(id)), None)
    if found is None:
        raise LookupError(f"no generation {id} (kept: {', '.join(str(g.id) for g in kept) or 'none'})")
    _point(base, found.id)

    return found


def collect(keep: int = 5, store: Optional[Path] = None) -> List[int]:
    """Remove every generation but the last `keep` and the current one: the ids removed."""
    base = root() if store is None else Path(store)
    kept = every(base)
    now = current(base)
    removed = []
    for generation in kept[:max(0, len(kept) - int(keep))]:
        if now is not None and generation.id == now.id:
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
    """Remove each blob of `base` no generation names."""
    blobs = base / _BLOBS
    for blob in (blobs.iterdir() if blobs.is_dir() else ()):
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
    _land(_activation_path(generation, root), yaml.dump(_plain(entry), Dumper=TextDumper, sort_keys=False).encode())


def forget() -> None:
    """Drop every root this process read back."""
    _READ.clear()


__all__ = ["Generation", "View", "activate", "activation", "before", "collect", "commit", "current", "differs",
           "discard", "earlier", "every", "forget", "pointer", "record_activation", "root", "same",
           "stage"]
