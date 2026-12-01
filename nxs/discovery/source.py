# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A personality by its name or its file, and its image. A name resolves
in one order: an explicit file (a `.nxs` of either kind, a `.py`, or the
`.yaml` of a source pair), the store's sealed image, a cam personality
installed into the store under the name (the operator's own, compiled
from its directory), an installed node package's sealed image
(`nxs.packages`), a click personality, a cam personality with a behaviour
class beside its facts. A caller that
knows the sensor passes its compatible: a stored personality of the name
that describes another sensor is passed over for the package's image. What
needs compiling compiles here (`compile_source`)."""

from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from nxs.camera.dsl import CamPersonality
from nxs.personality.dsl.base import ClickPersonality
from nxs.personality.dsl.errors import CompileError
from nxs.image import MODEL_NAMES, ExecutionModel, admit, format_refusal, peek_format
from nxs.image_program import model_refusal, dump

from . import ASSET_NAME, IMAGE_SUFFIX, store_dir, store_refusal

#: The form a personality resolved to: a compiled image, a click
#: personality's class, or a cam personality's class beside its facts.
FORM_IMAGE = "image"
FORM_CLICK = "click"
FORM_CAM = "cam"


class ResolveError(Exception):
    """The argument names nothing the resolver can upload; the message says
    what was searched. `stderr` and `prefix` say how the command prints it."""

    def __init__(self, message: str, stderr: bool = True, prefix: str = "error: ") -> None:
        super().__init__(message)
        self.stderr = stderr
        self.prefix = prefix

    def line(self) -> str:
        return f"{self.prefix}{self}"


class CompileFailed(Exception):
    """A compile refused; `stderr` says which stream the message goes to."""

    def __init__(self, message: str, stderr: bool = True) -> None:
        super().__init__(message)
        self.stderr = stderr


@dataclasses.dataclass
class Source:
    """What a personality argument resolved to."""

    form: str                       # FORM_IMAGE, FORM_CLICK, FORM_CAM
    origin: str                     # file, store, package, built-in, registry, NXS Hub
    name: str
    path: Optional[str] = None
    image: Optional[bytes] = None
    image_model: Optional[int] = None
    driver_cls: Optional[type] = None
    facts: Any = None
    #: The NXS Hub an NXS Hub source belongs to: its serializer tail counts in the
    #: capture rows the trailer carries.
    nxs_hub: Any = None

    @property
    def where(self) -> str:
        return f"{self.origin} {self.path or self.name}"


def resolve(token: str, compatible: Optional[str] = None) -> Source:
    """The source behind a personality argument, in the module's order;
    with `compatible`, the sensor the caller declares, a cam personality of
    the name that describes another sensor is passed over."""
    from nxs import discovery, packages

    if os.path.isfile(token):
        return _resolve_file(token)
    name = token.lower()
    stored = os.path.join(store_dir(), f"{name}{IMAGE_SUFFIX}")
    if os.path.isfile(stored):
        refusal = store_refusal()
        if refusal:
            raise ResolveError(refusal)
        return image_source(stored, name, origin="store")
    # A cam personality installed into the store under a shipped package's
    # name is the operator's own: it compiles from its directory before the
    # package's image of that name is read, when it describes the sensor
    # the caller declares.
    if _extension_of(name):
        found = named_source(name, compatible)
        if found is not None:
            return found
    carried = packages.image(name)
    if carried is not None:
        return image_source(str(carried), name, origin="package")
    try:
        cls = discovery.load_click_personality(name)
    except discovery.ClickPersonalityNotFound as e:
        not_a_driver = str(e)
    else:
        path = discovery.personality_file(name, "py")
        return _class_source(cls, path or _module_file(cls), name,
                             origin="store" if path else "built-in")
    # The name decides wherever a personality holds it, on every host; the
    # sensor decides only where nothing does.
    found = named_source(name, compatible) or registry_source(name)
    if found is not None and _describes(found, compatible):
        return found
    found = registry_source(compatible) if compatible else None
    if found is not None:
        return found
    raise ResolveError(f"No personality or file '{token}': {not_a_driver}", prefix="")


def _describes(source: Source, compatible: Optional[str]) -> bool:
    """Whether a registry source is the sensor `compatible` (any, for None)."""
    return compatible is None or source.facts is None or source.facts.compatible == compatible


def _extension_of(name: str) -> bool:
    """Whether the cam personality `name` resolves to extends the
    product's set: one installed into the store."""
    directory = cam_directory(name)
    return directory is not None and in_store(directory)


# ── the cam personality directories ──────────────────────────────────

#: The role a cam personality's facts name; a click personality's facts name none.
SENSOR_ROLE = "SEN"
#: Each file read, by its path, its change time and what was read of it, and what it gave.
_read: Dict[Tuple[Path, int, str], Any] = {}
#: The shadow facts this process printed: each once.
_reported: Set[str] = set()


def cam_directories() -> List[Path]:
    """Every cam personality directory on the search path
    (`discovery.cam_roots`) in root order, a directory an earlier root
    hides by name among them. A store directory that hides a shipped
    personality by name is named on stderr once."""
    from nxs import discovery

    try:
        roots = discovery.cam_roots()
    except discovery.PackageError:
        return []
    found = [child for root in roots if root.is_dir() for child in sorted(root.iterdir())
             if _role(child) == SENSOR_ROLE]
    for fact in _shadows(found):
        if fact not in _reported:
            _reported.add(fact)
            print(f"nxs: {fact}: remove it or rename it", file=sys.stderr)
    return found


def cam_directory(key: str, compatible: Optional[str] = None) -> Optional[Path]:
    """The cam personality directory `key` names. With `compatible`, the
    first named `key` that describes it. Without, the first named `key`,
    else the first in root order whose facts name `key` as their sensor,
    the store's before the product's. None for none."""
    found = cam_directories()
    if compatible is not None:
        return next((d for d in found if d.name == key and _sensor(d) == compatible), None)
    return (next((d for d in found if d.name == key), None)
            or next((d for d in found if _sensor(d) == key), None))


def cam_facts(directory: Path):
    """The facts of a cam personality directory, read again only when its
    facts file changes."""
    from nxs.camera.facts import Facts

    return _once(_facts_file(directory), lambda: Facts(directory))


def in_store(directory: Path) -> bool:
    """Whether a cam personality directory sits in a store: an extension of
    the product's set, installed by `nxs install <directory>`."""
    from nxs import discovery

    stores = {Path(discovery.PERSONALITY_DIR).resolve(), Path(discovery.EARLIER_PERSONALITY_DIR).resolve()}
    return directory.parent.resolve() in stores


def sealed_facts() -> List[Any]:
    """The facts every sealed camera image carries in its trailer, the
    store's then each node package's, the first image of a name winning.
    An image this tool cannot read is named on stderr and passed over."""
    from nxs import discovery

    out, seen = [], set()
    for root in dict.fromkeys([discovery.store_dir(), *discovery.personality_dirs()]):
        for path in sorted(Path(root).glob(f"*{IMAGE_SUFFIX}")) if os.path.isdir(root) else ():
            if path.stem not in seen:
                seen.add(path.stem)
                facts = image_facts(path)
                out += [facts] if facts is not None else []
    return out


def image_facts(path: Path) -> Optional[Any]:
    """The facts a sealed camera image carries, read again only when the
    file changes; None for an image of another kind or one that does not read,
    which is named on stderr at its one read."""
    from nxs.camera import trailer as cam_trailer
    from nxs.image import trailer_bytes
    from nxs.personality import records
    from nxs.image_program import load

    def read() -> Optional[Any]:
        try:
            data = path.read_bytes()
            if peek_format(data)[2] != ExecutionModel.ENTRIES:
                return None
            return cam_trailer.facts_from_trailer(trailer_bytes(load(data).trailer))
        except (OSError, ValueError, records.RecordError) as exc:
            print(f"nxs: {path}: not a readable cam personality ({exc})", file=sys.stderr)
            return None

    return _once(path, read)


def _facts_file(directory: Path) -> Path:
    return directory / f"{directory.name}.yaml"


def _once(path: Path, read, what: str = "facts"):
    """`read()` of the file at `path`, kept while the file stands unchanged."""
    try:
        key = (path, path.stat().st_mtime_ns, what)
    except OSError:
        return read()
    if key not in _read:
        _read[key] = read()
    return _read[key]


def _role(directory: Path) -> Optional[str]:
    """The role a directory's `<name>.yaml` names in its `meta`, None for a
    directory with no such file or a file that does not parse."""
    import yaml

    path = _facts_file(directory)

    def meta_role() -> Optional[str]:
        try:
            doc = yaml.safe_load(path.read_text())
        except (OSError, yaml.YAMLError):
            return None
        meta = doc.get("meta") if isinstance(doc, dict) else None
        return meta.get("role") if isinstance(meta, dict) else None

    return _once(path, meta_role, "role") if path.is_file() else None


def _sensor(directory: Path) -> Optional[str]:
    """The compatible a directory's facts name, None for facts that do not read."""
    try:
        return cam_facts(directory).compatible
    except Exception:        # noqa: BLE001 (facts that do not read name no sensor)
        return None


def _hidden(directory: Path, found: List[Path]):
    """The facts of what the store directory `directory` takes the name of: the first directory of `found` of
    its name outside the stores, else the node package's image of it; None where nothing has its name, and
    for facts that do not read, which hide nothing."""
    from nxs import packages

    shipped = next((d for d in found if d.name == directory.name and not in_store(d)), None)
    carried = packages.image(directory.name) if shipped is None else None
    try:
        return cam_facts(shipped) if shipped is not None else carried and image_facts(carried)
    except Exception:        # noqa: BLE001 (facts that do not read hide nothing)
        return None


def _shadows(found: List[Path]) -> List[str]:
    """The fact of each store directory that takes a shipped personality's
    name while describing another sensor: it hides the first directory of
    its name outside the stores, else the node package's image of it."""
    facts = []
    for directory in (d for d in found if in_store(d)):
        hidden = _hidden(directory, found)
        own = _sensor(directory)
        if hidden and own is not None and hidden.compatible != own:
            facts.append(f"{directory} describes {own} and hides the shipped {hidden.name} "
                         f"for {hidden.compatible} by name")
    return facts


def _module_file(cls) -> Optional[str]:
    module = sys.modules.get(cls.__module__)
    return getattr(module, "__file__", None)


def _resolve_file(path: str) -> Source:
    ext = os.path.splitext(path)[1].lower()
    stem = os.path.splitext(os.path.basename(path))[0]
    if ext == ".py":
        return _class_source(load_class(path, stem), path, stem, origin="file")
    if ext in (".yaml", ".yml"):
        py = os.path.splitext(path)[0] + ".py"
        if not os.path.isfile(py):
            raise ResolveError(f"{path}: a source pair needs {py} beside it")
        return _resolve_file(py)
    return image_source(path, stem, origin="file")


def class_in(path: str, label: str) -> Optional[type]:
    """The personality class a source file defines, None when it defines none;
    loaded as `nxs_local_drivers.<label>` so the class finds its sibling
    facts. A file with no facts beside it takes, as its `FACTS_PATH`, those
    of the installed personality its class names (a shipped class copied
    elsewhere). A file that fails to import is an error, never None."""
    from nxs import discovery
    from nxs.personality.device_errors import import_failure_detail

    try:
        mod = discovery.load_source(f"nxs_local_drivers.{label}", path)
    except Exception as e:
        raise ResolveError(f"{path} failed to import: "
                           f"{import_failure_detail(e, path)}") from None
    for attr in dir(mod):
        obj = getattr(mod, attr)
        if (isinstance(obj, type) and issubclass(obj, ClickPersonality)
                and obj is not ClickPersonality and obj.__module__ == mod.__name__):
            if not os.path.isfile(os.path.splitext(path)[0] + ".yaml"):
                mod.FACTS_PATH = discovery.personality_file(obj.__name__.lower(), "yaml")
            return obj
    return None


def load_class(path: str, label: str) -> type:
    """The one personality class a source file defines."""
    cls = class_in(path, label)
    if cls is None:
        raise ResolveError(f"No ClickPersonality found in {label}", stderr=False, prefix="")
    return cls


def _class_source(cls: type, path: Optional[str], name: str, origin: str) -> Source:
    """A personality class as a source; a cam personality needs its facts,
    the `<name>.yaml` beside its file."""
    if not issubclass(cls, CamPersonality):
        return Source(FORM_CLICK, origin, name, path=path, driver_cls=cls)
    yaml_path = f"{os.path.splitext(path)[0]}.yaml" if path else None
    if not yaml_path or not os.path.isfile(yaml_path):
        # A behaviour class alone compiles (a development image); without its datasheet the trailer
        # holds its ports alone, so no host learns the sensor from it.
        print(f"note: no datasheet beside {path or cls.__name__} "
              f"({os.path.basename(yaml_path) if yaml_path else 'no source file'}): "
              f"the image carries no record of the sensor", file=sys.stderr)
        return Source(FORM_CAM, origin, name, path=path, driver_cls=cls)
    return Source(FORM_CAM, origin, name, path=path, driver_cls=cls,
                  facts=_facts_at(yaml_path))


def _facts_at(yaml_path: str):
    """The facts file of a source pair: the NXS Hub layout (`<x>/<x>.yaml`)
    loads with its blobs and provenance, a flat pair by its facts alone."""
    import yaml as _yaml

    from nxs.camera.facts import Facts
    from nxs.records.fields import ContractError

    root = Path(yaml_path).resolve().parent
    stem = Path(yaml_path).stem
    try:
        if root.name == stem:
            return Facts(root)
        with open(yaml_path, encoding="utf-8") as fh:
            doc = _yaml.safe_load(fh)
        if not isinstance(doc, dict):
            raise ResolveError(f"{yaml_path}: not a facts file mapping")
        return Facts.from_data(doc, stem)
    except (ContractError, _yaml.YAMLError, OSError) as e:
        raise ResolveError(f"{yaml_path}: {e}") from None


def registry_source(name: str) -> Optional[Source]:
    """A cam personality by name or compatible from the registry: the facts
    of the directory it resolves to and the behaviour class beside them;
    None when no directory carries the name."""
    directory = cam_directory(name)

    return directory_source(cam_facts(directory), name) if directory is not None else None


def named_source(name: str, compatible: Optional[str] = None) -> Optional[Source]:
    """The cam personality directory named `name` that describes
    `compatible` (any, for None), the first in the registry's root order;
    None where no directory of the name describes it."""
    if compatible is not None:
        directory = cam_directory(name, compatible)
    else:
        directory = next((d for d in cam_directories() if d.name == name), None)
    return directory_source(cam_facts(directory), name) if directory is not None else None


def directory_source(facts, asked: str) -> Source:
    """A cam personality directory's facts with the behaviour class beside
    them: one directory gives both, so the class compiles with its own
    facts. ResolveError for a directory that ships no class."""
    source = behaviour(facts)
    if source is None:
        raise ResolveError(
            f"cam personality {asked!r} ({facts.compatible}) ships no behaviour "
            f"class ({facts.name}.py beside {facts.name}.yaml): "
            f"nothing to compile")
    cls = load_class(str(source), facts.name)
    if not issubclass(cls, CamPersonality):
        raise ResolveError(
            f"{source}: {cls.__name__} is not a CamPersonality; a cam personality's "
            f"behaviour class compiles to a cam personality")
    return Source(FORM_CAM, "registry", facts.name, path=str(source), driver_cls=cls, facts=facts)


def behaviour(facts) -> Optional[Path]:
    """The `<name>.py` beside a cam personality's facts file, so a class
    compiles with the facts of its own directory; None for facts no
    directory holds, or a directory that ships no class."""
    if facts.source is None:
        return None
    path = facts.source.parent / f"{facts.source.stem}.py"
    return path if path.is_file() else None


def image_source(path: str, name: str, origin: str) -> Source:
    """A sealed image file as a source, its format judged and the image
    admitted under its kind's cap (`admit`), as a compile admits the image
    it serializes: every image the tool sends passes one of the two.
    ResolveError names an image of another format, of no model this tool
    knows, or past its cap."""
    with open(path, "rb") as fh:
        img = fh.read()
    try:
        major, minor, model, _flags = peek_format(img)
    except ValueError:
        raise ResolveError(f"{path} is not an NXS image — upload the personality "
                           f"name instead: nxs <nxs-pod> run upload {name}") from None
    refusal = format_refusal(major, minor)
    if refusal is not None:
        text = refusal.replace("<name>", name)
        if origin == "store":
            text += (f"; the store holds another release's personalities — "
                     f"install the {ASSET_NAME} of this nxs")
        raise ResolveError(text)
    if model not in MODEL_NAMES:
        raise ResolveError(f"{path}: {model_refusal(model)}")
    try:
        admit(img, name, schedule=model == ExecutionModel.SCHEDULE)
    except CompileError as exc:
        raise ResolveError(str(exc)) from None
    return Source(FORM_IMAGE, origin, name, path=path, image=img, image_model=model)


def compile_source(source: Source, config: Dict[str, Any]):
    """`(compiled, image bytes)` for a click or cam personality source; a cam
    personality's trailer is the datasheet's records with the compiled
    parameter indices, then the records the compiler writes, its ports.
    CompileFailed carries the user-facing line."""
    try:
        compiled = source.driver_cls().compile(dict(config))
    except (CompileError, FileNotFoundError, ValueError) as e:
        raise CompileFailed(f"Error: {e}") from None
    if (source.form == FORM_CAM and source.facts is not None
        and compiled.model == ExecutionModel.ENTRIES):
        from nxs.camera import trailer as cam_trailer
        from nxs.finding import InfeasibleConfig
        from nxs.personality import records
        try:
            compiled.trailer = cam_trailer.encode_trailer(source.facts, compiled.params,
                                                          nxs_hub=source.nxs_hub,
                                                          bound_ms=compiled.run_bound_ms) + compiled.trailer
        except (records.RecordError, InfeasibleConfig) as e:
            # A law family refuses facts it cannot encode by name: a native
            # mode that states no rate is a refusal, never a traceback.
            raise CompileFailed(f"Error: {e}") from None
    try:
        img = dump(compiled)
    except CompileError as e:
        raise CompileFailed(f"Error: {e}") from None
    return compiled, img

