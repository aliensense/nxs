# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The packages installed beside the tool, found by their entry points.
Every node is a package, the wheel `aliensense-nxs-<slug>`, which registers
one entry point in the group `nxs.nodes`, the node's type naming the object
that implements it. A family registers one in the group `nxs.families`,
naming its public module, and a checkout's `sdk/` holds the kernel's own
(`scripts/wheels/dev.py`). A node package keeps its files in a top-level
directory of its own, its sealed image among them. Each store reader takes
that directory as a root, after the store and before a source tree's own
(`roots`), so the type resolves through the installed package."""

from __future__ import annotations

import functools
import importlib.metadata
import importlib.util
import os
import sys
import threading
import traceback
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

#: The entry point group every node package registers its type in.
GROUP = "nxs.nodes"
#: The entry point group a family registers in: an entry's value names the family's public module, and
#: its name orders the families.
FAMILIES = "nxs.families"
#: The module beside a family's own, in its package, whose import registers the family's port types
#: alone (ADR 0047): a family that takes another's port type imports that module and not the family.
PORT_TYPES = "port_types"
#: A node package's distribution name, before its slug.
PREFIX = "aliensense-nxs-"
#: The kernel's own distribution, whose families are shipped as a family wheel's are.
_KERNEL = PREFIX[:-1]
#: A sealed image's file suffix.
IMAGE_SUFFIX = ".nxs"
#: The tool's own top-level package: a node package's modules there add
#: modules to the tool and keep no root.
_OWN = __name__.split(".", 1)[0]
#: The packages named on stderr as not loading, once each.
_named: set = set()
#: Why each entry point whose module raised did not import, by its name and value: it is not
#: imported again in the process (`imported`).
_unimported: Dict[Tuple[str, str], Exception] = {}
#: Held while the families load (`load_families`): a second thread waits for the first thread's load.
#: Re-entrant, so a loader a family's own import reaches passes, answered the families imported so far.
_LOADING = threading.RLock()
#: The families imported, None until they load.
_loaded: Optional[Tuple[str, ...]] = None
#: Whether the holder of `_LOADING` is loading them, and the families its load imported so far.
_loading = False
_progress: List[str] = []
#: What a refusal of a type nothing installed describes names, each with the family that registered it.
_ALTERNATIVES: Dict[str, Tuple[str]] = {}
#: The agent skill the SDK ships, which writes a personality from a
#: datasheet.
GENERATION_SKILL = "nxs-generate-personality"
#: The generation offer through an agent, the command line running none: the
#: skill writes the personality, and the MCP server's `install` tool installs it.
AGENT_ALTERNATIVE = (f"nxs mcp (an agent writes the personality with the {GENERATION_SKILL} skill, "
                     f"and its install tool installs it)")


def slug(node_type: str) -> str:
    """The slug of the package that offers a type: the type's model, after
    the vendor's comma, in lower case with dashes (`acme,cam9` is `cam9`,
    `neo_m9n` is `neo-m9n`)."""
    return node_type.rsplit(",", 1)[-1].strip().lower().replace("_", "-")


def wheel_distribution(wheel: zipfile.ZipFile) -> importlib.metadata.Distribution:
    """The metadata of the wheel `wheel` holds, read in place: its name, its
    version, its requirements and its entry points. ValueError for an
    archive that holds no wheel's metadata."""
    info = next((n.split("/", 1)[0] for n in wheel.namelist() if n.endswith(".dist-info/METADATA")), None)
    if info is None:
        raise ValueError("no .dist-info/METADATA")
    return importlib.metadata.PathDistribution(zipfile.Path(wheel, f"{info}/"))


def install_alternative(node_type: str) -> str:
    """The alternative a refusal of a type no package offers names: the
    release's node of its slug, which `nxs install` installs."""
    return f"nxs install {slug(node_type)}"


def alternative(text: str) -> None:
    """Add `text` to what a refusal of a type nothing installed describes
    names, for the family that registers (`registrant`). The same text
    stays with its first holder (`held_elsewhere`)."""
    family = registrant()
    if not held_elsewhere(_ALTERNATIVES, text, family):
        _ALTERNATIVES[text] = (family,)


def alternatives(node_type: str) -> tuple[str, ...]:
    """What a refusal of `node_type`, a type nothing installed describes,
    names beside the release's node (`install_alternative`): each
    family's offer (`alternative`), the families loaded first."""
    load_families()
    return tuple(_ALTERNATIVES)


def _read() -> Tuple[importlib.metadata.EntryPoint, ...]:
    return tuple(importlib.metadata.entry_points(group=GROUP))


@functools.lru_cache(maxsize=1)
def entry_points() -> Tuple[importlib.metadata.EntryPoint, ...]:
    """Every installed node package's entry point, by the type it names,
    read once until `reset_cache`."""
    return tuple(sorted(_read(), key=lambda ep: ep.name))


def reset_cache() -> None:
    """Forget the entry points, the roots and the families read: a package
    was installed or removed."""
    global _loaded
    entry_points.cache_clear()
    roots.cache_clear()
    families.cache_clear()
    _loaded = None


def _read_families() -> Tuple[importlib.metadata.EntryPoint, ...]:
    return tuple(importlib.metadata.entry_points(group=FAMILIES))


@functools.lru_cache(maxsize=1)
def families() -> Tuple[str, ...]:
    """Every family's public module, each once, in the order they load:
    the shipped families first (`_shipped`), then every other, each by
    entry name. So a family installed beside the tool that claims a
    shipped family's words is the side refused, whatever its name."""
    return tuple(ep.module for ep in _family_entries())


def _family_entries() -> Tuple[importlib.metadata.EntryPoint, ...]:
    """Each family's entry point, once per module, in the order they load (`families`)."""
    first: Dict[str, importlib.metadata.EntryPoint] = {}
    for ep in sorted(_read_families(), key=lambda ep: (not _shipped(ep), ep.name)):
        first.setdefault(ep.module, ep)
    return tuple(first.values())


def _shipped(ep: importlib.metadata.EntryPoint) -> bool:
    """Whether the family `ep` names is shipped: its distribution is the
    kernel's (`_KERNEL`) or its name begins with `PREFIX`."""
    name = _distribution_name(ep)
    return name == _KERNEL or name.startswith(PREFIX)


def _distribution_name(ep: importlib.metadata.EntryPoint) -> str:
    dist = getattr(ep, "dist", None)
    return _name(dist) if dist is not None else ""


def _name(dist: importlib.metadata.Distribution) -> str:
    return (dist.metadata["Name"] or "").lower().replace("_", "-")


def load_families() -> Tuple[str, ...]:
    """Import every family once until `reset_cache`, in their order
    (`families`): its import registers its port types, its block
    resolvers, its pins and its runner library. Every loader of another
    vendor's module asks this first, so the shipped families register
    before it. One thread loads (`_LOADING`), and another waits for it.
    Returns the families imported."""
    global _loaded, _loading
    if _loaded is not None:
        return _loaded
    with _LOADING:
        if _loaded is not None or _loading:
            return _loaded or tuple(_progress)
        _loading = True
        try:
            for ep in _family_entries():
                if _this_tools(ep) and _import_family(ep.module):
                    _progress.append(ep.module)
            _loaded = tuple(_progress)
        finally:
            _loading = False
            _progress.clear()
        return _loaded


def _this_tools(ep: importlib.metadata.EntryPoint) -> bool:
    """Whether the family `ep` names runs with this tool: a family wheel
    (its distribution begins with `PREFIX`) of another version than the
    kernel's installed distribution, which it pins exactly, is named once
    and not imported, so `nxs install` runs with no family loaded."""
    if not _distribution_name(ep).startswith(PREFIX):
        return True
    try:
        tool = importlib.metadata.version(_KERNEL)
    except importlib.metadata.PackageNotFoundError:
        return True
    if ep.dist.version == tool:
        return True
    _name_once(f"nxs: the family {ep.name} {ep.dist.version} is not this tool's {tool}; nxs install brings it")
    return False


def port_types(family: str) -> str:
    """The module of `family`'s port types (`PORT_TYPES`), beside the family's module in its package."""
    return f"{family.rpartition('.')[0]}.{PORT_TYPES}"


def registrant() -> str:
    """Who registers, asked by a kernel registry's registration as it
    runs: the innermost family whose import runs among the registration's
    callers, else the innermost entry point module whose import runs, else
    the module that calls the registration. A family's second module and a
    block's entry module it imports register as the family, and a family
    another imports registers as itself. A family's port types module
    (`port_types`) registers as its family whoever imports it (`_beside`),
    so a family that takes a type of another holds none of it."""
    caller = sys._getframe(2)
    found = _importing(caller, set(families())) or _importing(caller, {ep.module for ep in entry_points()})
    return found or caller.f_globals.get("__name__", "")


def _importing(frame, modules) -> Optional[str]:
    """The innermost of `modules` whose import runs at `frame` or among its callers, a family's port
    types module standing for its family (`_beside`); None for none."""
    while frame is not None:
        name = frame.f_globals.get("__name__") if frame.f_code.co_name == "<module>" else None
        found = name if name in modules else _beside(name, modules)
        if found is not None:
            return found
        frame = frame.f_back
    return None


def _beside(name: Optional[str], modules) -> Optional[str]:
    """The family whose port types module is `name` (`port_types`): the one of `modules` beside it, else
    the module `family` of its package; None for a module that is no port types module."""
    package, _, leaf = (name or "").rpartition(".")
    if not package or leaf != PORT_TYPES:
        return None
    return next((module for module in modules if port_types(module) == name), f"{package}.family")


def held_elsewhere(registry: Dict[Any, Tuple[Any, ...]], key: Any, registrant: str) -> bool:
    """Whether a registrant other than `registrant` holds `key` in
    `registry`. A held entry stays with its first holder: a second
    registrant never takes it over, so its failed import drops nothing of
    another's (`drop`)."""
    held = registry.get(key)
    return held is not None and held[0] != registrant


def drop(family: str, *registries: Dict[Any, Tuple[Any, ...]]) -> None:
    """Drop from each of `registries` every entry `family` filed: each
    kernel registry holds an entry by its key, its registrant
    (`registrant`) first and what it registered after."""
    for registry in registries:
        for key in [key for key, held in registry.items() if held[0] == family]:
            del registry[key]


def _import_family(name: str) -> bool:
    """Import the family module `name`: False for one that does not import,
    a module absent among them, named once on stderr, and what it
    registered before it failed dropped from every registry
    (`_forget_unimported`). A family whose module runs again replaces what
    it registered before, its port types module (`port_types`) run again
    with it."""
    if name not in sys.modules:
        _forget(name)
        sys.modules.pop(port_types(name), None)
    try:
        importlib.import_module(name)
    except Exception as exc:        # noqa: BLE001 (a family's own module that does not import)
        _forget_unimported(name)
        _name_once(_raised_in_line(exc) or f"nxs: the family {name} does not load ({exc})")
        return False
    return True


def _forget_unimported(name: str) -> None:
    """Drop from every registry what the import of `name` registered, and
    what each family whose module it left unimported registered: an import
    that raised leaves nothing behind."""
    for gone in dict.fromkeys([name, *(family for family in families() if family not in sys.modules)]):
        _forget(gone)


def _forget(name: str) -> None:
    """Drop what the module `name` registered from each kernel registry, so
    its types read as unknown and its ids and words are free again."""
    # Imported here: each registry imports this module at its top.
    from nxs import blocks, commands, laws, ports, runners

    for registry in (ports, blocks, laws, runners, commands):
        registry.forget(name)
    drop(name, _ALTERNATIVES)


def unimportable(exc: BaseException) -> Optional[str]:
    """The line that ends a command which meets a distribution it cannot import: the family or node
    distribution whose module raised `exc` (`_raised_in_line`), else the module of the tool's own package an
    ImportError names that nothing installed here carries. Each line names `nxs install`. None for any other
    failure, which is the command's own."""
    line = _raised_in_line(exc)
    name = getattr(exc, "name", None) or ""
    if line is None and isinstance(exc, ImportError) and name.split(".", 1)[0] == _OWN and _absent(name):
        line = f"nxs: {name} is not installed ({exc}); nxs install installs it"
    return line


def name_unimportable(exc: BaseException) -> bool:
    """Name the line of `exc` (`unimportable`) once on stderr: whether it has one."""
    line = unimportable(exc)
    if line is not None:
        _name_once(line)
    return line is not None


def _raised_in_line(exc: BaseException) -> Optional[str]:
    """The line of a family or node distribution, one of `PREFIX`, that carries the innermost file of `exc`'s
    traceback such a distribution carries; None where none does."""
    carriers = _carriers()
    for frame in reversed(traceback.extract_tb(exc.__traceback__)):
        dist = carriers.get(os.path.realpath(frame.filename))
        if dist is not None:
            return f"nxs: {_name(dist)} {dist.version} does not import with this nxs ({exc}); nxs install replaces it"
    return None


def _carriers() -> Dict[str, importlib.metadata.Distribution]:
    """Each file an installed distribution of `PREFIX` records, by its real path, with the distribution."""
    found: Dict[str, importlib.metadata.Distribution] = {}
    for dist in importlib.metadata.distributions():
        if _name(dist).startswith(PREFIX):
            found.update({os.path.realpath(dist.locate_file(path)): dist for path in dist.files or ()})
    return found


def _absent(name: str) -> bool:
    """Whether no module `name` is installed: none is found, or only a directory no `__init__.py` makes a
    package of, which a family's wheel carries."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return True
    return spec is None or spec.origin is None


def _name_once(line: str) -> None:
    if line not in _named:
        _named.add(line)
        print(line, file=sys.stderr)


class Clash(LookupError):
    """Two packages, or two of the families' resolvers, describe one type: a type has one block."""


def entry(node_type: str) -> Optional[importlib.metadata.EntryPoint]:
    """The entry point of the installed package that offers `node_type`,
    None where none does. Clash where two packages offer it."""
    offered = {ep.value: ep for ep in entry_points() if ep.name == node_type}
    if len(offered) > 1:
        first, second = sorted(offered)[:2]
        raise Clash(f"{node_type}: two packages offer this type, {first} and {second}; uninstall one")
    return next(iter(offered.values()), None)


def loaded(ep: importlib.metadata.EntryPoint) -> Optional[Any]:
    """The object an entry point names; None for a package whose module
    does not import, named once on stderr with the command that repairs it."""
    named, why = imported(ep)
    if why is not None:
        name_unloaded(ep, why)
    return named


def imported(ep: importlib.metadata.EntryPoint) -> Tuple[Optional[Any], Optional[Exception]]:
    """The object an entry point names and None, else None and why its
    module does not import on its own. An import that raises leaves
    nothing it registered (`_forget_unimported`) and is kept with its
    reason, so it is not tried again in the process. Nothing is printed: a
    family may load that module itself (`blocks.resolve`)."""
    held = _unimported.get((ep.name, ep.value))
    if held is not None:
        return None, held
    load_families()
    try:
        return ep.load(), None
    except Exception as exc:        # noqa: BLE001 (a package's own module that does not import)
        _forget_unimported(ep.module)
        _unimported[(ep.name, ep.value)] = exc
        return None, exc


def name_unloaded(ep: importlib.metadata.EntryPoint, why: Exception) -> None:
    """Name once on stderr a package whose module does not import (`imported`), with the command that repairs it."""
    _name_once(f"nxs: {ep.name}: {ep.value} does not load ({why}); {install_alternative(ep.name)} reinstalls it")


@functools.lru_cache(maxsize=1)
def roots() -> Tuple[Path, ...]:
    """The top-level directory of every installed node package that keeps
    one, in the entry points' order: the root a store reader takes, which
    holds the node's directory or its sealed image, and the law family it
    binds. A package whose modules join the tool's own package keeps none."""
    found = []
    for ep in entry_points():
        top = ep.module.split(".", 1)[0]
        if top == _OWN:
            continue
        try:
            spec = importlib.util.find_spec(top)
        except (ImportError, ValueError):
            continue
        for location in (spec.submodule_search_locations or ()) if spec is not None else ():
            path = Path(location)
            if path.is_dir() and path not in found:
                found.append(path)
    return tuple(found)


def image(name: str) -> Optional[Path]:
    """The sealed personality `<name>.nxs` an installed node package
    carries, None where none does. An image of another kind at a package's
    root, a subsystem's, is passed over (`image_model.kind`); one that
    does not load stays, for its reader to refuse."""
    found = (root / f"{name}{IMAGE_SUFFIX}" for root in roots())

    return next((path for path in found if path.is_file() and _personality(path)), None)


def _personality(path: Path) -> bool:
    """Whether the image at `path` is a personality, or does not load."""
    from nxs.image_model import PERSONALITY_KINDS, kind
    from nxs.image_program import load

    try:
        return kind(load(path.read_bytes())) in PERSONALITY_KINDS
    except (OSError, ValueError):
        return True


__all__ = ["AGENT_ALTERNATIVE", "Clash", "FAMILIES", "GENERATION_SKILL", "GROUP", "IMAGE_SUFFIX", "PORT_TYPES",
           "PREFIX", "alternative", "alternatives", "drop", "entry", "entry_points", "families", "held_elsewhere",
           "image", "imported", "install_alternative", "load_families", "loaded", "name_unimportable", "name_unloaded",
           "port_types", "registrant", "reset_cache", "roots", "slug", "unimportable", "wheel_distribution"]
