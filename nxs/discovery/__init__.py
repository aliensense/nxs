# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The packages a host holds: where they live, how one is found by its
type or its name, and how its code loads. A package lives in the
personality store (`nxs install`, the release's assets), in an
installed node package's root (`nxs.packages`), or in a source tree beside
`nxs/`; the roots a bench names in ``$NXS_CAM_PERSONALITIES`` come first.
A package's module loads under a namespace reserved for its kind with its
handle set before it runs: a law family's as `nxs_cam_laws.<family>`, a
head's physics module as `nxs_cam_personality` with `FACTS`, a click
personality's as `nxs_click_personalities`. The cam personalities
(`nxs.discovery.source`) are found by type on these roots, and a personality
by name resolves through `nxs.discovery.source` too. An NXS Hub is a node
package, found by its entry point (`nxs.blocks.find`). The DSL asks this
module nothing: the law families it binds load through this module, which
the camera package hands its laws when it loads (`laws.use_loader`). This
module imports no module of the camera family."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Optional, Set, Tuple

from nxs.laws import Found
from nxs.version import release_tag, tool_base_version, tool_build, tool_build_identity

# ── where the packages live ──────────────────────────────────────────

#: The personality store: one directory per personality, `<name>/<name>.{py,yaml}`,
#: and the release's sealed images `<name>.nxs`, written by `nxs personality
#: install` and `nxs install`; a flat `<name>.py` pair is read too.
PERSONALITY_DIR = "/opt/aliensense/personalities"
#: The store's earlier location, read after PERSONALITY_DIR and never
#: written, so an install that filled it keeps resolving.
EARLIER_PERSONALITY_DIR = "/opt/aliensense/patches"
#: The variable that moves the store of sealed images.
STORE_ENV = "NXS_PERSONALITIES"
#: A sealed image's file suffix.
IMAGE_SUFFIX = ".nxs"
#: The directory of the store the model assets sit in, beside the images.
MODELS_DIR = "models"
#: The release asset a store of another release belongs to.
ASSET_NAME = "nxs-assets-<version>.tar.gz"
#: The roots a bench reads ahead of the shipped ones.
PERSONALITIES_ENV = "NXS_CAM_PERSONALITIES"
#: A source tree's packages, beside `nxs/`: an installed tool carries none.
_TREE = Path(__file__).resolve().parents[2]
CAM_TREE = _TREE / "cam_personalities"
CLICK_TREE = _TREE / "nxs" / "click_personalities"


class PackageError(RuntimeError):
    """A root names nothing, or a package's module does not load."""


def store_dir() -> str:
    """The store of sealed images: `$NXS_PERSONALITIES`, else the store."""
    return os.environ.get(STORE_ENV) or PERSONALITY_DIR


def personality_dirs(personalities_dir: Optional[str] = None) -> List[str]:
    """The directories a personality name resolves in: the one given, else
    every store, the current location first; then the installed node
    packages' roots (`nxs.packages`) and a source tree's own, either way."""
    from nxs import packages

    stores = [personalities_dir] if personalities_dir is not None \
        else [PERSONALITY_DIR, EARLIER_PERSONALITY_DIR]
    return [*stores, *(str(root) for root in packages.roots()), str(CLICK_TREE)]


def personality_file(name: str, ext: str, personalities_dir: Optional[str] = None) -> Optional[str]:
    """`<dir>/<name>/<name>.<ext>` or `<dir>/<name>.<ext>` in the first
    directory that carries the personality, or None. An installed node
    package's root offers the first form alone: a flat module there is the
    node's own (`_installed_roots`)."""
    installed = _installed_roots()
    for directory in personality_dirs(personalities_dir):
        flat = () if directory in installed else (os.path.join(directory, f"{name}.{ext}"),)
        for candidate in (os.path.join(directory, name, f"{name}.{ext}"), *flat):
            if os.path.exists(candidate):
                return candidate
    return None


def _installed_roots() -> Set[str]:
    """The installed node packages' roots as `personality_dirs` names them:
    each holds its personality packages, `<name>/<name>.py`, beside modules
    of the node's own."""
    from nxs import packages

    return {str(root) for root in packages.roots()}


def named_roots(env: str, what: str, error: type = PackageError) -> List[Path]:
    """The roots `$env` names, each of which must exist: a bench never
    runs the shipped `what` believing it runs its own."""
    roots: List[Path] = []
    for entry in os.environ.get(env, "").split(":"):
        entry = entry.strip()
        if not entry:
            continue
        if not Path(entry).is_dir():
            raise error(f"${env} names {entry}, which does not exist; unset it to run the shipped {what}")
        roots.append(Path(entry))
    return roots


def cam_roots(error: type = PackageError) -> List[Path]:
    """Where cam personalities and their law families are read from, most
    specific first: the roots ``$NXS_CAM_PERSONALITIES`` names, then the
    stores, then each installed node package's root. A source tree's own
    directory is read when the variable names no root: a bench names its
    copy of the tree, a checkout finds its own."""
    from nxs import packages

    named = named_roots(PERSONALITIES_ENV, "cam personalities", error)
    tree = [CAM_TREE] if not named and CAM_TREE.is_dir() else []
    return [*named, Path(PERSONALITY_DIR), Path(EARLIER_PERSONALITY_DIR), *packages.roots(), *tree]


# ── the store's release ──────────────────────────────────────────────

def other_build(found: Optional[str]) -> Optional[str]:
    """The refusal's fact when an assets manifest names a build other than
    this wheel's: the wheel runs the NXS Hub images and the NXS Hub its own build
    compiled, so assets of another build of the same version disagree with
    it. None when they agree or either side names none."""
    own = tool_build()
    if not found or not own or found == own:
        return None
    return f"the assets are build {found}, this nxs is build {own}"


def store_other_build(store: Optional[str] = None) -> Optional[str]:
    """Why the store serves another build than this nxs's, or None: the
    fact of `other_build` for another build of this release, and the two
    releases for a store of another release, an upgrade's assets among
    them. None where the store serves this build, holds no manifest, or
    its manifest does not read. `store_refusal` says its own texts."""
    import yaml

    from nxs.version import VERSION

    try:
        found, built = _manifest(store or store_dir())
    except (OSError, yaml.YAMLError):
        return None
    if found != VERSION:
        return f"the assets are release {found or '?'}, this nxs is release {VERSION}"
    return other_build(built)


def _manifest(store: str) -> Tuple[str, str]:
    """The release and the build the store's manifest.yaml names, empty
    where it names none; OSError or yaml.YAMLError where it does not read."""
    import yaml

    with open(os.path.join(store, "manifest.yaml"), encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    if not isinstance(doc, dict):
        return "", ""
    return str(doc.get("version", "")), str(doc.get("build") or "")


def _loose_images(store: str, asset: str) -> Optional[str]:
    """Why a store with no manifest cannot serve this nxs: it holds images a hand
    put there. None where it holds none, or is no directory."""
    try:
        images = [n for n in os.listdir(store) if n.endswith(IMAGE_SUFFIX)]
    except OSError:
        images = []
    if not images:
        return None
    return (f"the personality store {store} carries {len(images)} image(s) and no "
            f"manifest.yaml: install {asset}")


def store_refusal(store: Optional[str] = None) -> Optional[str]:
    """Why the personality store cannot serve this nxs, or None: its
    manifest names another release (the assets tarball is versioned
    with the wheel: install that release's), or it holds images with no
    manifest at all (a hand-filled store)."""
    import yaml

    from nxs.version import VERSION

    store = store or store_dir()
    manifest = os.path.join(store, "manifest.yaml")
    asset = ASSET_NAME.replace("<version>", VERSION)
    if not os.path.isfile(manifest):
        return _loose_images(store, asset)
    try:
        found, built = _manifest(store)
    except (OSError, yaml.YAMLError) as exc:
        return f"{manifest}: unreadable ({exc}); install {asset}"
    if found != VERSION:
        return (f"the personality store {store} is release {found or '?'}, this nxs is "
                f"{VERSION} — install {asset}")
    if (fact := other_build(built)) is not None:
        return f"in the personality store {store} {fact} — install the {asset} built with it"
    return None


def installed_model(name: str) -> Optional[Dict[str, str]]:
    """The model asset `name` as the installed assets carry it: the
    manifest's entry beside the store's images, its `sha256` the hash of
    the file as it stands, since a model is known by its bytes. None where
    the manifest lists no model of that name, or its file is gone."""
    import hashlib

    import yaml

    store = store_dir()
    try:
        with open(os.path.join(store, "manifest.yaml"), encoding="utf-8") as fh:
            manifest = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(manifest, dict):
        return None
    entry = next((m for m in manifest.get("models") or () if isinstance(m, dict)
                  and m.get("name") == name), None)
    if entry is None:
        return None
    try:
        with open(os.path.join(store, str(entry.get("file", ""))), "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None
    return {"name": name, "file": str(entry["file"]), "sha256": digest}


# ── loading a package's module ───────────────────────────────────────

class _Uncached(importlib.machinery.SourceFileLoader):
    """A source file loaded with no `__pycache__` written beside it."""

    def set_data(self, path, data, *, _mode=0o666):
        """The cache is the one thing the loader would write: dropped."""


#: One load at a time. A module registers under a synthetic name in `sys.modules`, and its
#: submodules import against that registration: a second thread's load of the same name would
#: replace or remove it under the first. nxsd loads from its ports' looks, its capture watch and
#: its main thread. Re-entrant, since a module that loads may ask for another.
LOADING = threading.RLock()
#: What each name `load_module` registered was loaded from: the module, its files' identity and its handles.
_loaded: Dict[str, Tuple[ModuleType, tuple, Dict[str, Any]]] = {}


def load_source(module_name: str, path: str) -> ModuleType:
    """The module `path` defines, run as `module_name` and registered so its
    classes find their sibling facts file, with no cache written beside
    it. An import that fails leaves the registration it found and raises
    as it failed."""
    from nxs import packages

    packages.load_families()
    with LOADING:
        spec = importlib.util.spec_from_file_location(module_name, path,
                                                      loader=_Uncached(module_name, path))
        module = importlib.util.module_from_spec(spec)
        held = sys.modules.get(module_name)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            _registered(module_name, held, {})
            raise
        return module


def _loaded_as(name: str, held: Optional[ModuleType], identity: tuple, handles: Dict[str, Any]) -> bool:
    """Whether `held`, the module registered as `name`, is the one a load of the files `identity` names with
    `handles` made."""
    module, files, given = _loaded.get(name, (None, None, {}))

    return (held is not None and module is held and files == identity and given.keys() == handles.keys()
            and all(given[key] is value for key, value in handles.items()))


def _spec(name: str, path: Path, error: type) -> importlib.machinery.ModuleSpec:
    """The spec that loads the module or package at `path` as `name`; `error` where none does."""
    if path.is_dir():
        spec = importlib.util.spec_from_file_location(name, path / "__init__.py",
                                                      submodule_search_locations=[str(path)])
    else:
        spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise error(f"cannot load {path}")

    return spec


def _identity(path: Path) -> tuple:
    """What a load of `path` runs, by each source file's name, size and
    time of change: a file written again is another load."""
    found = []
    for source in (sorted(path.rglob("*.py")) if path.is_dir() else [path]):
        try:
            stat = source.stat()
        except OSError:
            continue
        found.append((str(source), stat.st_size, stat.st_mtime_ns))
    return tuple(found)


def _registered(name: str, held: Optional[ModuleType], below: Dict[str, ModuleType]) -> None:
    """`name` registered as a failed load found it: `held`, None for no
    module, with the submodules `below` it. What the failed load registered
    is gone."""
    for stale in [n for n in sys.modules if n == name or n.startswith(name + ".")]:
        del sys.modules[stale]
    if held is not None:
        sys.modules[name] = held
    sys.modules.update(below)


def _stub(name: str, path: List[str], replace: bool = False) -> None:
    """A package of nothing but its search path, so a dotted module name
    resolves under it."""
    if replace or name not in sys.modules:
        stub = ModuleType(name)
        stub.__path__ = path
        sys.modules[name] = stub


def _parent(name: str) -> None:
    """The package `name` registered: the one the interpreter finds, imported
    with its search path, else a package of no search path (`_stub`). A
    registration that stands is kept."""
    if name in sys.modules:
        return
    if importlib.util.find_spec(name) is not None:
        importlib.import_module(name)
    else:
        _stub(name, [])


def load_module(name: str, path: Path, error: type = PackageError, **handles: Any) -> ModuleType:
    """The module or package at `path` run as `name`, each of `handles`
    set on it before it runs. Its parents are the packages the interpreter
    finds, so a later import of a sibling searches their real path, and a
    stub where it finds none (`_parent`). A package's submodules import
    against this one, so an earlier root's stay out. One load runs at a
    time (`LOADING`). A load of the files and the handles `name` is
    registered with answers that module and runs nothing, so a second
    caller disturbs no import of the first. `error` names the file where it
    does not load, and the registration the load found stands again."""
    from nxs import packages

    packages.load_families()
    with LOADING:
        held, identity = sys.modules.get(name), _identity(path)
        if _loaded_as(name, held, identity, handles):
            return held
        parts = name.split(".")
        for depth in range(1, len(parts)):
            _parent(".".join(parts[:depth]))
        spec = _spec(name, path, error)
        below = {n: m for n, m in sys.modules.items() if n.startswith(name + ".")}
        for stale in below:
            del sys.modules[stale]
        module = importlib.util.module_from_spec(spec)
        for key, value in handles.items():
            setattr(module, key, value)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            _registered(name, held, below)
            raise error(f"error loading {path}: {exc}") from exc
        _loaded[name] = (module, identity, dict(handles))
        return module


# ── the law families ─────────────────────────────────────────────────

#: The namespace a family's modules load under, one package per family so a
#: family module imports its siblings by a relative import.
FAMILY_PACKAGE = "nxs_cam_laws"
#: The namespace a cam personality's own physics module loads under.
PHYSICS_PACKAGE = "nxs_cam_personality"
#: Loaded modules by their file: the families' and the physics modules.
_modules: Dict[Path, ModuleType] = {}
_epoch = 0


def is_family(directory: Path) -> bool:
    """Whether `directory` holds a law family: its module and no facts."""
    name = directory.name
    return (directory / f"{name}.py").is_file() and not (directory / f"{name}.yaml").exists()


def _family_roots() -> List[Path]:
    """Where a family is read from: the camera family's own
    (`nxs/camera/families/`), then the roots the cam personalities are
    read from (`cam_roots`), each installed law family's wheel among them
    by its entry point (`nxs.packages.roots`), then the source tree's
    directory."""
    roots = [Path(__file__).resolve().parents[1] / "camera" / "families", *cam_roots()]
    return roots + ([CAM_TREE] if CAM_TREE.is_dir() and CAM_TREE not in roots else [])


def families() -> List[str]:
    """Every family the search path offers, by name."""
    return sorted({child.name for root in _family_roots() if root.is_dir()
                   for child in root.iterdir() if child.is_dir() and is_family(child)})


def family(name: str) -> ModuleType:
    """The module of the family `name`, loaded from the first root that
    carries it (cached), in a package of its own. ContractError names the
    families offered when no root carries it."""
    from nxs.records.fields import ContractError

    directory = next((root / name for root in _family_roots() if is_family(root / name)), None)
    if directory is None:
        raise ContractError(f"no law family {name!r} beside the cam personalities; "
                            f"have {families()}")
    path = directory / f"{name}.py"
    with LOADING:
        if path not in _modules:
            package = f"{FAMILY_PACKAGE}.{name}"
            _stub(package, [str(directory)], replace=True)
            _modules[path] = load_module(f"{package}.{name}", path, ContractError)
        return _modules[path]


def physics(facts) -> Optional[ModuleType]:
    """The physics module beside a head's facts (cached), its facts set as
    its `FACTS`; None without one. A behaviour class beside facts naming no
    family is refused by file (`ContractError`)."""
    from nxs.camera.dsl import CamPersonality
    from nxs.camera.nxs_hub_dsl import NxsHubDevice
    from nxs.records.fields import ContractError

    path = facts.source.with_suffix(".py") if facts.source is not None else None
    if path is None or not path.is_file():
        return None
    with LOADING:
        if path not in _modules:
            _modules[path] = load_module(f"{PHYSICS_PACKAGE}.{facts.name}", path, ContractError,
                                         FACTS=facts)
        module = _modules[path]
    if any(isinstance(obj, type) and issubclass(obj, CamPersonality)
           and not issubclass(obj, NxsHubDevice) and obj is not CamPersonality
           for obj in vars(module).values()):
        raise ContractError(f"{path}: a cam personality's behaviour class needs its laws — name "
                          f"the law family in {facts.name}.yaml meta.chip "
                          f"({', '.join(families())})")
    return module


def forget_modules() -> None:
    """Forget the loaded family and physics modules, and with them every
    description a reader keeps (`epoch`): the cam personalities' roots
    moved, or a test made its own."""
    from nxs import description

    global _epoch
    _modules.clear()
    _epoch += 1
    description.reset_cache()
    _hand_the_laws_their_loader()


def epoch() -> int:
    """How many times the loaded modules were forgotten: a reader that
    keeps a description forgets it when this moves."""
    return _epoch


# ── click personalities ──────────────────────────────────────────────

#: A personality's two kinds: a click personality, a cam personality.
CLICK = "click"
CAM = "cam"


class ClickPersonalityNotFound(Exception):
    """No personality source for a declaration's `personality:` name; message lists the
    searched locations and the generation path."""


def kind_of(doc: dict, where: str) -> str:
    """`meta.kind`, or the kind the facts' shape implies. ValueError names
    the file where neither tells."""
    meta = doc.get("meta") or {}
    kind = meta.get("kind")
    if kind in (CLICK, CAM):
        return kind
    if kind is not None:
        raise ValueError(f"{where}: meta.kind must be {CLICK} or {CAM}, got {kind!r}")
    if "params" in doc or "personality" in meta:
        return CLICK
    if "compatible" in meta or "registers" in doc:
        return CAM
    raise ValueError(f"{where}: cannot tell the personality kind — set meta.kind: "
                     f"{CLICK} or {CAM}")


def _is_camera_personality(directory: str, name: str) -> bool:
    """Whether the store entry is a cam personality; both kinds share the
    `<name>/<name>.py` layout and only the facts beside the module tell."""
    import yaml

    for candidate in (os.path.join(directory, name, f"{name}.yaml"),
                      os.path.join(directory, f"{name}.yaml")):
        if not os.path.exists(candidate):
            continue
        try:
            with open(candidate) as handle:
                doc = yaml.safe_load(handle)
            return kind_of(doc if isinstance(doc, dict) else {}, candidate) == CAM
        except (OSError, yaml.YAMLError, ValueError):
            return False          # unreadable: let the loader say why
    return False


def known_click_personalities(personalities_dir: Optional[str] = None) -> List[str]:
    """The click personalities the tool can load: the store first, then the
    installed packages' and a source tree's; a store name shadows a shipped
    one. Cam personalities and the law families beside them are skipped. An
    installed node package offers only its click personality packages
    (`<name>/<name>.py` beside its facts), never a module of its own root."""
    installed = _installed_roots()
    names: List[str] = []
    for directory in personality_dirs(personalities_dir):
        if os.path.isdir(directory):
            names += [name for name in (_click_name(directory, entry, directory in installed)
                                        for entry in sorted(os.listdir(directory))) if name is not None]
    seen: set = set()
    return [n for n in names if not (n in seen or seen.add(n))]


def _click_name(directory: str, entry: str, installed: bool) -> Optional[str]:
    """The click personality `entry` of `directory` offers: a flat `<name>.py` of a store or a source tree, a
    `<name>/<name>.py` package; None for a module of an installed package's root (`installed`), a private
    entry, a law family or a cam personality."""
    if entry.startswith("_"):
        return None
    if entry.endswith(".py"):
        name = None if installed else entry[:-3]
    elif is_family(Path(directory, entry)) or not os.path.exists(os.path.join(directory, entry, f"{entry}.py")):
        name = None
    else:
        name = entry
    return None if name is None or _is_camera_personality(directory, name) else name


def is_click_personality(name: str, personalities_dir: Optional[str] = None) -> bool:
    """Whether the file `personality_file` finds for `name` is a click
    personality's, by the rule `known_click_personalities` lists by: a flat
    `<root>/<name>.py`, or `<root>/<name>/<name>.py` beside its facts
    `<name>.yaml`, and no cam personality's facts. A host package's module
    or a law family is none."""
    path = personality_file(name, "py", personalities_dir)
    if path is None:
        return False
    directory = os.path.dirname(path)
    root = os.path.dirname(directory)
    if os.path.basename(directory) == name and root in personality_dirs(personalities_dir):
        if not os.path.exists(os.path.join(directory, f"{name}.yaml")):
            return False
        directory = root
    return not _is_camera_personality(directory, name)


def click_personality_for(active: str, personalities_dir: Optional[str] = None) -> Optional[str]:
    """The personality module whose class compiles to the personality name the
    device reports (`Fxos8700` -> `fxos8700`), or None."""
    for name in known_click_personalities(personalities_dir):
        try:
            cls = load_click_personality(name, personalities_dir)
        except ClickPersonalityNotFound:
            continue
        if cls.__name__ == active:
            return name
    return None


def load_click_personality(name: str, personalities_dir: Optional[str] = None) -> type:
    """A click personality's class: `<name>/<name>.py` (or a flat
    `<name>.py`) in the store first, then among the installed and shipped
    ones, loaded as `nxs_click_personalities.<name>`."""
    from nxs import packages
    from nxs.personality.device_errors import import_failure_detail
    from nxs.personality.dsl.base import ClickPersonality

    path = personality_file(name, "py", personalities_dir)
    if path is None:
        searched = ", ".join(f"{d}/{name}/{name}.py" for d in personality_dirs(personalities_dir))
        raise ClickPersonalityNotFound(
            f"personality '{name}' not found (searched {searched}). Generate one from the "
            f"sensor's datasheet with the {packages.GENERATION_SKILL} skill, then "
            f"nxs install its directory.")
    try:
        module = load_source(f"nxs_click_personalities.{name}", str(path))
    except Exception as e:
        raise ClickPersonalityNotFound(
            f"{path}: import failed: {import_failure_detail(e, str(path))}") from e
    classes = [obj for obj in vars(module).values()
               if isinstance(obj, type) and issubclass(obj, ClickPersonality)
               and obj.__module__ == module.__name__]
    if not classes:
        raise ClickPersonalityNotFound(f"{path} defines no ClickPersonality subclass")
    if len(classes) > 1:
        names = ", ".join(sorted(c.__name__ for c in classes))
        raise ClickPersonalityNotFound(
            f"{path} defines {len(classes)} personality classes ({names}) — "
            f"one personality per file")
    return classes[0]


def click_facts(name: str, personalities_dir: Optional[str] = None) -> dict:
    """A click personality's facts file (meta and parameters) by name, judged
    by its schema: the store first, then the installed and shipped ones. No
    personality code is imported. FileNotFoundError where none is found or
    the code found has no facts beside it."""
    from nxs.personality.dsl.facts import load_facts_file

    # A personality is a .py + .yaml pair: the store's facts count only
    # beside a store personality, so the declaration offers what gets compiled.
    code = personality_file(name, "py", personalities_dir)
    if code is None:
        raise FileNotFoundError(f"no facts file for the click personality {name!r}")
    beside = os.path.splitext(code)[0] + ".yaml"
    if not os.path.exists(beside):
        raise FileNotFoundError(
            f"no facts file beside {code} — a personality is a "
            f".py and a .yaml; install both")
    return load_facts_file(beside)


def _hand_the_laws_their_loader() -> None:
    """This module handed again to the camera laws a process has imported, as `forget_modules` does once the
    family `nxs install` installed imports. The camera package hands it at its own import, so a process
    that loads no camera loads no module of the camera family here."""
    laws = sys.modules.get("nxs.camera.laws")
    if laws is not None:
        laws.use_loader(sys.modules[__name__])


def found_click(pod_node: str, click: Optional[str]) -> List[Found]:
    """The Click `click` on the mikroBUS socket of the NXS Pod `pod_node`, as a scan names what it
    found; none for none or for a personality the tool does not know (`known_click_personalities`)."""
    if click is None or click not in known_click_personalities():
        return []
    name = f"click-{pod_node}"

    return [Found(name, click, connections={f"{name}.mikrobus": (f"{pod_node}.mikrobus",)})]
