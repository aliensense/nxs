# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A release's assets tarball, read once: its version, its build, its license and one node per package, as
`nxs install` installs them and as a refusal of a type asks the release kept here whether it carries a node
of it. `find` names the tarball: a source given, else the kept copy, else the one fetched from the release
page of the tool's version."""

from __future__ import annotations

import dataclasses
import functools
import io
import platform
import re
import tarfile
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from nxs.discovery import ASSET_NAME, other_build, release_tag
from nxs.install import downloads
from nxs.install.refusal import InstallError
from nxs.version import tool_version

#: The directory of the tarball its node wheels sit in.
WHEELS_MEMBER = "wheels"
_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_LICENSE_MEMBER = "LICENSE"
_MANIFEST_MEMBER = "personalities/manifest.yaml"
_RELEASE_URL = "https://github.com/aliensense/nxs/releases/download/{tag}/nxs-assets-{version}.tar.gz"


@dataclasses.dataclass(frozen=True)
class Node:
    """One wheel of the release: the slug of its package, its version, the types its entry points offer (none
    for a family), the slugs of the packages it requires, its member of the tarball, whether it is a family,
    and whether its entry point names the package's `HOST`."""

    slug: str
    version: str
    types: Tuple[str, ...]
    requires: Tuple[str, ...]
    member: str
    family: bool = False
    host: bool = False


class Release:
    """The assets tarball at `path`, read once by `read`: the manifest's version and build, the license, and
    its nodes by slug."""

    @classmethod
    def read(cls, path: Path) -> Release:
        """The release the tarball at `path` carries. InstallError where a member's path leaves the tarball."""
        with tarfile.open(path) as tar:
            members = _members(tar, Path(path))
            manifest = _manifest(tar, members)
            return cls(Path(path), _stated(manifest), str(manifest["build"]) if manifest.get("build") else None,
                       _text(tar, members, _LICENSE_MEMBER), tarball_nodes(tar, members))

    def __init__(self, path: Path, version: Optional[str], build: Optional[str], terms: Optional[str],
                 nodes: Dict[str, Node]) -> None:
        self._path = path
        self._version = version
        self._build = build
        self._license = terms
        self._nodes = nodes

    def check(self) -> None:
        """InstallError where the tarball is not this tool's release: it names no version, another version or
        another build."""
        tool = tool_version()
        name = self._path.name
        own = f"nxs install --from {_asset(tool)}"
        if self._version is None:
            raise _refusal(f"{name} carries no release version ({_MANIFEST_MEMBER})", own)
        if self._version != tool:
            raise _refusal(f"assets {self._version} in {name}, tool {tool}", own)
        if (fact := other_build(self._build)) is not None:
            raise _refusal(f"{fact} ({name})", f"nxs install --from <the {_asset(tool)} built with this nxs>")

    def node(self, name: str) -> Optional[Node]:
        """The node `name` names: the one whose entry point offers it as a type, else the one of its slug where
        the name carries no vendor."""
        from nxs import packages

        offering = next((node for node in self._nodes.values() if name in node.types), None)
        if offering is None and "," not in name:
            return self._nodes.get(packages.slug(name))
        return offering

    def named(self, names: Sequence[str]) -> List[Node]:
        """The nodes `names` name with every package they require, by slug. InstallError names a name no node
        answers to."""
        picked: Dict[str, Node] = {}
        for name in names:
            node = self.node(name)
            if node is None:
                raise _refusal(f"no node {name} in the release {self._version} (its nodes: "
                                   f"{', '.join(sorted(self._nodes))})", "nxs install")
            picked[node.slug] = node
        queue = list(picked.values())
        while queue:
            for slug in queue.pop().requires:
                if slug not in picked and slug in self._nodes:
                    picked[slug] = self._nodes[slug]
                    queue.append(picked[slug])
        return [picked[slug] for slug in sorted(picked)]

    def families(self) -> List[Node]:
        """The release's families, by slug."""
        return [self._nodes[slug] for slug in sorted(self._nodes) if self._nodes[slug].family]

    @property
    def path(self) -> Path:
        return self._path

    @property
    def version(self) -> Optional[str]:
        return self._version

    @property
    def build(self) -> Optional[str]:
        return self._build

    @property
    def license(self) -> Optional[str]:
        return self._license

    @property
    def nodes(self) -> Dict[str, Node]:
        return dict(self._nodes)


def find(source: str | None, fetch: bool) -> Release:
    """The release: the tarball `source` names, or the tool's in the bundle directory it names; else the kept
    copy of the tool's, else the one fetched from the release page and kept, where `fetch` allows.
    InstallError where none is found."""
    name = _asset(tool_version())
    if source is not None:
        return Release.read(_sourced(Path(source), name))
    kept = downloads.kept(name)
    if kept is None and not fetch:
        raise _refusal(f"no {name} is kept here", "nxs install")
    return Release.read(kept if kept is not None else _fetched(name))


def states(source: str, version: str) -> bool:
    """Whether the bundle `source` names states the release `version` verbatim, candidate number and all: the
    manifest of the tarball it names, or of `version`'s tarball in the directory it names."""
    path = Path(source)
    try:
        with tarfile.open(path / _asset(version) if path.is_dir() else path) as tar:
            return _stated(_manifest(tar, tar)) == version
    except (OSError, tarfile.TarError):
        return False


def tarball_nodes(tar: tarfile.TarFile, members) -> Dict[str, Node]:
    """The node of each wheel among `members` of the release's tarball `tar`, by slug. Where a slug has several
    builds, the node is the build of this machine's platform tag, else the pure one, whatever the members'
    order."""
    nodes: Dict[str, Node] = {}
    for member in members:
        if member.isfile() and member.name.endswith(".whl") and member.name.split("/", 1)[0] == WHEELS_MEMBER:
            node = _wheel_node(member.name, tar.extractfile(member).read())
            if node is not None and (node.slug not in nodes
                                     or _build_rank(node.member) < _build_rank(nodes[node.slug].member)):
                nodes[node.slug] = node
    return nodes


def kept_nodes() -> Optional[Dict[str, Node]]:
    """The nodes of this tool's release kept in the downloads, by slug, read without a fetch; None where none
    is kept here or the kept one does not read."""
    path = downloads.kept(_asset(tool_version()))
    if path is None:
        return None
    try:
        stat = path.stat()
        return dict(_read_nodes(str(path), stat.st_mtime_ns, stat.st_size))
    except (OSError, tarfile.TarError):
        return None


def _refusal(fact: str, *alternatives: str) -> Exception:
    """The InstallError of `fact` and its `alternatives`."""
    return InstallError(fact, *alternatives)


def _asset(version: str) -> str:
    return ASSET_NAME.replace("<version>", version)


def _sourced(path: Path, name: str) -> Path:
    """The tarball the source `path` names: the file, or `name` in the directory. InstallError for none."""
    found = path / name if path.is_dir() else path
    if not found.is_file():
        raise _refusal(f"no such file {found}", f"nxs install --from <a downloaded {name}>")
    return found


def _fetched(name: str) -> Path:
    """The tool's tarball `name` fetched from its release page and kept in place of another version's.
    InstallError where the tool's version has no page or the fetch fails."""
    tool = tool_version()
    try:
        url = _RELEASE_URL.format(tag=release_tag(tool), version=tool)
        return downloads.fetch(url, name, _asset("*"), print)
    except (OSError, ValueError) as exc:
        raise _refusal(f"cannot fetch the assets for {tool}: {exc}",
                           "nxs install --from <a downloaded nxs-assets-<version>.tar.gz>") from exc


def _members(tar: tarfile.TarFile, path: Path) -> List[tarfile.TarInfo]:
    """The members of `tar`. InstallError where one's path leaves the tarball."""
    members = tar.getmembers()
    for member in members:
        if member.name.startswith("/") or ".." in member.name.split("/"):
            raise _refusal(f"{path} carries an unsafe path {member.name}")
    return members


def _manifest(tar: tarfile.TarFile, members: Iterable[tarfile.TarInfo]) -> dict:
    """The release's manifest as a mapping; empty where the tarball carries none or it does not read as one."""
    import yaml
    from nxs.store import load_yaml

    text = _text(tar, members, _MANIFEST_MEMBER)
    try:
        doc = load_yaml(text) if text is not None else None
    except yaml.YAMLError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _stated(manifest: dict) -> Optional[str]:
    """The release the manifest `manifest` states, without a leading `v`; None where it states none."""
    version = manifest.get("release") or manifest.get("version")
    return str(version).lstrip("v") if version else None


def _text(tar: tarfile.TarFile, members: Iterable[tarfile.TarInfo], name: str) -> Optional[str]:
    """The text of the file `name` among the `members` of `tar`; None where the tarball carries no such file."""
    member = next((m for m in members if m.name == name and m.isfile()), None)
    return None if member is None else tar.extractfile(member).read().decode("utf-8", "replace")


@functools.lru_cache(maxsize=2)
def _read_nodes(path: str, mtime_ns: int, size: int) -> Dict[str, Node]:
    """The nodes of the tarball at `path`, read once while its time and size stand."""
    del mtime_ns, size
    with tarfile.open(path) as tar:
        return tarball_nodes(tar, tar.getmembers())


def _build_rank(member: str) -> int:
    """0 for a wheel built for this machine (a Linux platform tag of its architecture), 1 for a pure wheel, 2
    for another machine's build. The platform tag is the last field of the wheel's file name, its compressed
    tags joined by dots."""
    tags = Path(member).name[:-len(".whl")].rsplit("-", 1)[-1].split(".")
    if platform.system() == "Linux":
        own = platform.machine()
        if any(tag.startswith(("manylinux_", "linux_")) and tag.endswith(f"_{own}") for tag in tags):
            return 0
    return 1 if "any" in tags else 2


def _wheel_node(member: str, data: bytes) -> Optional[Node]:
    """The node a wheel's metadata names; None for a file that is no node's wheel."""
    from nxs import packages

    try:
        dist = packages.wheel_distribution(zipfile.ZipFile(io.BytesIO(data)))
        name = str(dist.metadata["Name"] or "").lower().replace("_", "-")
    except (zipfile.BadZipFile, ValueError, KeyError):
        return None
    if not name.startswith(packages.PREFIX):
        return None
    entries = [ep for ep in dist.entry_points if ep.group == packages.GROUP]
    types = tuple(ep.name for ep in entries)
    return Node(slug=name[len(packages.PREFIX):], version=str(dist.version), types=types,
                requires=_required_slugs(dist), member=member, family=not types,
                host=any(ep.value.rsplit(":", 1)[-1] == "HOST" for ep in entries))


def _required_slugs(dist) -> Tuple[str, ...]:
    """The slugs of the node packages a wheel's distribution `dist` requires."""
    from nxs import packages

    found = [m.group(1).lower().replace("_", "-") for m in map(_REQUIREMENT.match, dist.requires or ()) if m]
    return tuple(name[len(packages.PREFIX):] for name in found if name.startswith(packages.PREFIX))


__all__ = ["Node", "Release", "WHEELS_MEMBER", "find", "kept_nodes", "states", "tarball_nodes"]
