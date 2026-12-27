# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The release's files landed under /opt/aliensense: the manifest, the firmware, the models and the profiles.

The landing is one privileged act (`privileged.Act`): the profiles as files, each typed for the owner block that
claims this machine, then the commands that clear what another release left and unpack the rest of the tarball,
its wheels and profiles aside, as root's own. Its first command removes the record of the landing before it and
its last records the release file's sha256 under the root (LANDED), so an install reads whether that very file
landed whole (`landed`), whoever ran the act."""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import tarfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from nxs.discovery import CLICK, EARLIER_PERSONALITY_DIR, PERSONALITY_DIR
from nxs.install.privileged import Act
from nxs.install.release import WHEELS_MEMBER, Release

#: The directory the release lands in.
ROOT = os.path.dirname(PERSONALITY_DIR)
#: The act's name, the word its no-terminal line starts with.
NAME = "assets"
#: The directories under ROOT the release's pod firmware and its rig profiles land in.
FIRMWARE_SUBDIR = "firmware"
PROFILES_SUBDIR = "profiles"
#: The store's directory under ROOT, and its manifest.
STORE_SUBDIR = "personalities"
#: The directory under ROOT an earlier tool installed personalities in, which the store's readers still read.
EARLIER_STORE_SUBDIR = os.path.basename(EARLIER_PERSONALITY_DIR)
MANIFEST = f"{STORE_SUBDIR}/manifest.yaml"
#: The file under ROOT that records the license accepted.
LICENSE_MARKER = ".license-accepted"
#: The file under ROOT that records the sha256 of the release file the last whole landing came from.
LANDED = ".landed-sha256"
#: The bytes the digest of a release file reads at a time.
DIGEST_CHUNK = 1 << 20
_TYPE_LINE = re.compile(r"(?m)^([ \t]+type:[ \t]*)(\S+)[ \t]*$")


def land(found: Release, say) -> Act:
    """The act that lands the files of the release `found` under /opt/aliensense."""
    with tarfile.open(found.path) as tar:
        profiles = _profiles(tar)
        carried = {m.name: tar.extractfile(m).read() for m in tar
                   if m.isfile() and m.name.startswith(STORE_SUBDIR + "/")}
        firmware = any(m.name.split("/", 1)[0] == FIRMWARE_SUBDIR for m in tar)
    files = _typed_profiles(profiles)
    if found.license:
        files[os.path.join(ROOT, LICENSE_MARKER)] = f"accepted for {found.version}\n".encode()
    earlier = _earlier_files()
    stale = _differing(carried, [*earlier, *_shadowing_images()])
    if stale:
        say(f"replaced in the store: {', '.join(os.path.basename(f) for f in stale)}")
    for entry in _unread_sources(earlier):
        name = os.path.basename(entry)
        say(f"{entry}: its facts do not read; nxs personality check {entry} names why, nxs install ./{name} "
            f"replaces it")
    return Act(name=NAME, files=files, modes={},
               commands=(_forget(), *_commands(found, stale, firmware), _record(found)))


def landed(found: Release) -> bool:
    """Whether the release file `found` landed whole: the record the act writes last names its sha256."""
    try:
        with open(os.path.join(ROOT, LANDED), encoding="utf-8") as fh:
            return fh.read().strip() == digest(found.path)
    except OSError:
        return False


def digest(path: os.PathLike) -> str:
    """The sha256 of the file at `path`, in hex."""
    sha = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(DIGEST_CHUNK), b""):
            sha.update(chunk)
    return sha.hexdigest()


def typed(text: str, owner_type: str, owner_types: set[str]) -> str:
    """The profile `text` with its owner node typed `owner_type`, the type of the block that claims this
    machine. `owner_types` holds every owner block's type."""
    def retype(match: "re.Match[str]") -> str:
        return match.group(1) + owner_type if match.group(2) in owner_types else match.group(0)

    return _TYPE_LINE.sub(retype, text)


def _commands(found: Release, stale: Sequence[str], firmware: bool) -> Tuple[Tuple[str, ...], ...]:
    """The act's commands: the root made, another release's entries and firmware removed, the tarball unpacked
    with root as the owner whatever the archive names, then every file root's own."""
    commands: List[Tuple[str, ...]] = [("install", "-d", "-m", "755", ROOT)]
    if stale:
        # The store is read before the node packages: another release's images and families there, and an image a
        # package now carries, would shadow this release's.
        commands.append(("rm", "-rf", *stale))
    if firmware:
        # The pod firmware is the release's alone: an image an earlier release left would meet the switch's search
        # for the pin.
        commands.append(("rm", "-rf", os.path.join(ROOT, FIRMWARE_SUBDIR)))
    # tar keeps the archive's owners when it runs as root, and a directory an earlier install left under another
    # owner keeps it through an extraction.
    commands.append(("tar", "--no-same-owner", f"--exclude={WHEELS_MEMBER}", f"--exclude={PROFILES_SUBDIR}",
                     "-xzf", str(found.path), "-C", ROOT))
    commands.append(("chown", "-R", "root:root", ROOT))
    return tuple(commands)


def _forget() -> Tuple[str, ...]:
    """The act's first command: the record of the landing before it removed, so a landing cut short names none."""
    return ("rm", "-f", os.path.join(ROOT, LANDED))


def _record(found: Release) -> Tuple[str, ...]:
    """The act's last command: the release file's sha256 written to the record under ROOT."""
    return ("sh", "-c", f"echo {digest(found.path)} > {shlex.quote(os.path.join(ROOT, LANDED))}")


def _profiles(tar: tarfile.TarFile) -> Dict[str, str]:
    """The text of each rig profile the tarball carries, by its name under the profiles directory."""
    return {m.name.split("/", 1)[1]: tar.extractfile(m).read().decode("utf-8") for m in tar
            if m.isfile() and m.name.startswith(PROFILES_SUBDIR + "/") and m.name.count("/") == 1}


def _typed_profiles(profiles: Dict[str, str]) -> Dict[str, bytes]:
    """Each profile as the file the act writes, its owner node typed for the block that claims this machine.
    Where no block claims it but a fallback, the profiles land as the tarball carries them."""
    owner_type, owner_types = _owner()
    return {os.path.join(ROOT, PROFILES_SUBDIR, name): (text if owner_type is None else
                                                        typed(text, owner_type, owner_types)).encode()
            for name, text in profiles.items()}


def _owner() -> Tuple[Optional[str], Set[str]]:
    """The type of the host package that claims this machine, None for the fallback or none, and every installed
    host package's type (`nxs.discovery.hosts`)."""
    from nxs.discovery import hosts

    claiming = hosts.claiming()
    return (None if claiming is None or claiming.fallback else claiming.name), set(hosts.installed())


def _store_manifest() -> Optional[dict]:
    """The store's manifest, None where it does not read as a mapping."""
    import yaml
    from nxs.store import load_yaml

    try:
        with open(os.path.join(ROOT, MANIFEST), encoding="utf-8") as fh:
            doc = load_yaml(fh)
    except (OSError, yaml.YAMLError):
        return None
    return doc if isinstance(doc, dict) else None


def holds(found: Release) -> bool:
    """Whether the store holds the release `found`: its manifest names the version and the build."""
    doc = _store_manifest()
    if doc is None:
        return False
    return _stated(doc) == found.version and (str(doc["build"]) if doc.get("build") else None) == found.build


def stored_release() -> str:
    """The release whose assets the store holds, by its manifest; "" where it names none or does not read."""
    return _stated(_store_manifest() or {})


def _stated(doc: dict) -> str:
    """The release the manifest `doc` names, "" for none."""
    return str(doc.get("release") or doc.get("version") or "").lstrip("v")


def _earlier_files() -> List[str]:
    """What another release's assets put in the store: the images and the law families its manifest names, which
    this release's packages replace. A personality the operator installed stays."""
    doc = _store_manifest()
    if doc is None:
        return []
    named = [e.get("file") for e in doc.get("personalities") or () if isinstance(e, dict)]
    named += sorted({e.get("family") for e in doc.get("laws") or () if isinstance(e, dict)})
    return [os.path.join(ROOT, STORE_SUBDIR, str(n)) for n in named
            if n and "/" not in str(n) and str(n) not in (".", "..")]


def _unread_sources(earlier: Sequence[str]) -> List[str]:
    """The personality sources an operator installed in either store, the store and the one an earlier tool
    wrote, whose facts this release does not read (`_facts_read`), each a store entry's directory. The
    entries another release's manifest names (`earlier`) are the landing's to replace."""
    found = []
    for store in (os.path.join(ROOT, STORE_SUBDIR), os.path.join(ROOT, EARLIER_STORE_SUBDIR)):
        try:
            names = sorted(os.listdir(store))
        except OSError:
            continue
        entries = [os.path.join(store, n) for n in names if os.path.isfile(os.path.join(store, n, f"{n}.yaml"))]
        found += [entry for entry in entries if entry not in earlier and not _facts_read(entry)]
    return found


def _facts_read(entry: str) -> bool:
    """Whether the facts of the store entry `entry` read in this release: its kind, its name and its
    kind's schema. No module of the entry is loaded."""
    from nxs import schemas
    from nxs.personality.dsl.facts import load_facts_file
    from nxs.personality.store import PersonalityError, locate

    try:
        personality = locate(entry)
        if personality.kind == CLICK:
            load_facts_file(personality.yaml_path)
            return True
    except (PersonalityError, ValueError, OSError):
        return False

    return not schemas.findings(personality.doc, schemas.CAM_PERSONALITY, personality.yaml_path)


def _shadowing_images() -> List[str]:
    """The images in the store's root that an installed package now carries under the same name. The store is
    read before the packages, so such a file would shadow the package's image; an operator's own personality,
    one no package carries, stays."""
    from nxs import packages

    store = os.path.join(ROOT, STORE_SUBDIR)
    try:
        names = sorted(os.listdir(store))
    except OSError:
        return []
    return [os.path.join(store, n) for n in names
            if n.endswith(packages.IMAGE_SUFFIX) and os.path.isfile(os.path.join(store, n))
            and packages.image(n[:-len(packages.IMAGE_SUFFIX)]) is not None]


def _differing(carried: Dict[str, bytes], paths: Sequence[str]) -> List[str]:
    """The store entries `paths`, each a file or a directory, whose files differ from those the tarball carries
    at the same path (`carried`); one that does not read differs."""
    stale = []
    for path in paths:
        name = os.path.relpath(path, ROOT)
        try:
            same = _entry_files(path) == {k: v for k, v in carried.items() if k == name or k.startswith(name + "/")}
        except OSError:
            same = False
        stale += [] if same else [path]
    return stale


def _entry_files(path: str) -> Dict[str, bytes]:
    """The bytes of each file of the store entry `path` by its path under ROOT, Python's caches aside and never
    entered. OSError where a file or a directory of it does not read."""
    files = [path] if os.path.isfile(path) else []
    for directory, below, names in ([] if files else os.walk(path, onerror=_raise)):
        below[:] = [name for name in below if name != "__pycache__"]
        files += [os.path.join(directory, name) for name in names]
    return {os.path.relpath(f, ROOT): Path(f).read_bytes() for f in files}


def _raise(exc: OSError) -> None:
    """A directory of the entry that does not read: the entry does not read."""
    raise exc


__all__ = ["LANDED", "LICENSE_MARKER", "NAME", "ROOT", "digest", "holds", "land", "landed", "typed"]
