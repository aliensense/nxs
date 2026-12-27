# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A system package installed from a named release page.

The package is a Debian package built per machine release and per release of nxs. Its file is the spec's
`file` with `${release}` and `${arch}` (dpkg's architecture) filled, on the release page
`<release>+nxs<version>` of the spec's `owner/repository`, the tool's version verbatim. A bundle directory
that holds the file serves it, and a fetched one stays in the kept downloads in a folder named after the
page, so a copy kept from one page is never served for another. Its version is `<release>+nxs<M.N.P>`, with
an optional Debian revision `-<n>` that numbers the package's builds, and dpkg orders two builds of one
release by it, none before 1.

With no bundle file and no kept copy, the page's file is fetched, also over a package installed at that
release. A bundle's file is kept as a fetched one is where the bundle states the tool's version, so the copy
is the page's own, and a file of any other bundle is kept nowhere. A copy kept from any other page gives way
only to a kept copy of the tool's page, once its version passed. A page out of reach leaves an installed
package of that release as it is. Over a package installed at that release, the file at hand installs where
it is newer. An older one leaves the installed package where it is the page's own and is refused where a
bundle hands it over. An equal one stays, unless it carries other files than are installed, by dpkg's MD5
record or, where it recorded none, by the files themselves. Where the running kernel holds a module the
package leaves installed with another ELF build id, the install asks for the restart.

`install` writes nothing: the apt step is the act it answers, which the caller applies with the other acts
of the install (`nxs.install.privileged`)."""

from __future__ import annotations

import dataclasses
import gzip
import hashlib
import io
import lzma
import re
import shlex
import string
import struct
import subprocess
import tarfile
from pathlib import Path
from typing import Any, Optional

from nxs.install import downloads
from nxs.install.privileged import Act
from nxs.install.refusal import InstallError
from nxs.install.release import states
from nxs.store import file_bytes

#: A package's file on its release page, and the page of its releases.
RELEASE_URL = "https://github.com/{repository}/releases/download/{tag}/{file}"
RELEASES_URL = "https://github.com/{repository}/releases"
#: The install that serves a file the release page does not.
OFFLINE = "nxs install --from <the release's offline bundle directory>"
#: What apt hands dpkg for a conffile the host holds already: the host's stays, and dpkg asks nothing. An act
#: writes its files before its commands, so a package's first install meets the host package's system files,
#: and with no terminal dpkg's question ends the install.
KEEP_CONFFILES = ("-o", "Dpkg::Options::=--force-confold")
#: The status dpkg gives an installed package.
INSTALLED = "install ok installed"
#: Where the files of an installed package lie, by the paths dpkg records.
ROOT = Path("/")
#: Where the running kernel lists its modules, each loaded one with its notes.
SYS_MODULE = Path("/sys/module")
#: A kernel module's file, plain or compressed as kmod reads it.
MODULE_FILE = re.compile(r"\.ko(\.xz|\.gz|\.zst)?$")
#: The ELF section type of notes, and the GNU note that holds the build id.
SHT_NOTE = 7
NT_GNU_BUILD_ID = 3
#: Per ELF class, the word, and where e_shoff, e_shentsize and a section's sh_offset lie.
ELF_LAYOUT = {1: ("I", 0x20, 0x2E, 0x10), 2: ("Q", 0x28, 0x3A, 0x18)}


@dataclasses.dataclass(frozen=True)
class SystemPackage:
    """A system package as an owner block names it: the repository of its release page, its file's name, and
    the machine releases it serves."""

    repository: Any
    file: Any
    releases: Any


@dataclasses.dataclass(frozen=True)
class Took:
    """What an install of a system package did: whether it installed, whether a restart is needed, its line,
    and the act it made, if any. The line is the closing text, the restart's two lines under it where the
    restart is needed."""

    installed: bool
    restart: bool
    line: str
    act: Act | None


def install(spec: SystemPackage, release: str, version: str, source: str | None, say) -> Took:
    """Install the system package `spec` at `version` for the machine release `release`, from `source` where
    given, else from its release page.

    `version` is this tool's release, `M.N.P` or its candidate `M.N.PrcN`. With no file at hand the page's
    file is fetched even over a package of the tool's release, so a build a candidate's page serves reaches a
    host that installed an earlier candidate's. Where that page is not reached the installed package stays,
    said in one line. The page's file is kept under its page, and a bundle's where the bundle states
    `version`, so the next run fetches nothing.

    Each judgement is said as it is made. Where the installed package stays, its line is said too and no act
    is made. Where the file installs, the act holds the apt step, and the caller says the line once the act
    applied. The line ends with the restart's fact and its `sudo reboot` where a loaded module differs from
    the file the install leaves. InstallError names what refuses: a release the package is not built for, no
    dpkg, a file of another version, an older build a bundle hands over, a page that does not fetch over no
    package of the tool's release."""
    name = spec.repository.split("/", 1)[1]
    want = _wanted(release, version)
    file = _file(spec, name, release)
    tag = _tag(release, version)
    kept = _kept_as(file, tag)
    have = dpkg_status(name)
    ours = _revision(have, want) is not None
    handed = _at_hand(_beside(source, file), want)
    deb = handed or _at_hand(downloads.kept(kept), want)
    landed = _download(spec.repository, tag, file, ours, say) if deb is None else None
    deb = deb or landed
    carried = _check_version(deb, file, kept, want) if deb is not None else have
    if landed is not None:
        # Only a copy of the tool's release replaces the copies of other pages, an earlier release's among them.
        downloads.keep(landed, kept, _replaces(name))
    line = _stays(name, have, want, deb, handed is not None, say) if ours else None
    _keep_bundled(handed, source, version, kept, _replaces(name))
    if line is not None:
        return _stayed(name, line, say)
    again = ("--reinstall",) if carried == have else ()
    act = Act(name=name, files={}, modes={},
              commands=(("apt-get", "install", "-y", *KEEP_CONFFILES, *again, str(deb)),))
    return _closing(name, deb, f"installed {name} {carried}", act)


def _stayed(name: str, line: str, say) -> Took:
    """What the install took where the installed package stays: `line` and the restart's lines, said, and no
    act."""
    took = _closing(name, None, line, None)
    for said in took.line.splitlines():
        say(said)
    return took


def current(spec: SystemPackage, release: str, version: str) -> bool:
    """Whether dpkg holds the system package `spec` as this tool's `version` builds it for the machine release
    `release`, at any Debian revision, and the next install leaves it: no newer build kept from the tool's
    release page waits to replace it (`waiting`). Without the network the page's own file is unknown until it
    is kept."""
    name = spec.repository.split("/", 1)[1]
    installed = _revision(dpkg_status(name), _wanted(release, version)) is not None

    return installed and waiting(spec, release, version) is None


def waiting(spec: SystemPackage, release: str, version: str) -> Optional[str]:
    """The line `install` says where a newer build kept from the release page of this tool at `version` waits
    to replace the installed package of its release, the installed build, the file and the build it carries;
    None where none waits or the downloads do not read."""
    name = spec.repository.split("/", 1)[1]
    want = _wanted(release, version)
    have = dpkg_status(name)
    deb = _kept_page_file(spec, name, release, version) if _revision(have, want) is not None else None
    carried = _version(deb) if deb is not None else None
    kept = _revision(carried, want)
    return _newer(name, have, deb.name, carried) if kept is not None and kept > _revision(have, want) else None


def _kept_page_file(spec: SystemPackage, name: str, release: str, version: str) -> Optional[Path]:
    """The package file kept from the release page of this tool at `version`; None where none is kept or the
    downloads do not read."""
    try:
        return downloads.kept(_kept_as(_file(spec, name, release), _tag(release, version)))
    except (InstallError, OSError):
        return None


def _newer(name: str, have: str, file: str, carried: str) -> str:
    """The line of the package installed at `have` where the file `file` carries the newer build `carried`."""
    return f"{name} {have} is installed, and {file} carries the newer {carried}"


def _tag(release: str, version: str) -> str:
    """The release page of the package for the machine release `release` that this tool at `version` takes.
    Each release of nxs and each of its candidates has its own page, so a page never changes."""
    return f"{release}+nxs{version}"


def _kept_as(file: str, tag: str) -> str:
    """Where the package file `file` fetched from the release page `tag` is kept, under the kept downloads."""
    return f"{tag}/{file}"


def _wanted(release: str, version: str) -> str:
    """The package version this tool at `version` takes for the machine release `release`. A package is built
    per release of nxs, so a candidate `M.N.PrcN` takes the package of `M.N.P`."""
    return f"{release}+nxs{re.sub(r'rc[0-9]+$', '', version)}"


def _closing(name: str, deb: Optional[Path], line: str, act: Act | None) -> Took:
    """What the install took: `line`, with the restart's lines under it where a loaded module differs from the
    file the install leaves, the one `deb` carries where it installs, else the installed one."""
    differ = _restarts(name, deb)
    if differ:
        # A module's file loads at the next boot: the kernel keeps the build it loaded.
        line += (f"\n{name}: the running kernel holds another build of {', '.join(differ)} than the installed "
                 f"files\n  - sudo reboot")
    return Took(installed=act is not None, restart=bool(differ), line=line, act=act)


def dpkg_status(package: str) -> Optional[str]:
    """The version of `package` dpkg holds installed; None for none."""
    answer = _query(["dpkg-query", "-W", "-f=${Status}|${Version}", package]) or ""
    status, _, version = answer.partition("|")
    return version or None if status == INSTALLED else None


def carried_sums(deb: Path) -> Optional[dict[str, str]]:
    """The MD5 of each regular file `deb` installs, by the path dpkg records it under; None where the file does
    not read as a package."""
    carried = _carried(deb)
    return None if carried is None else {path: hashlib.md5(data).hexdigest() for path, data in carried.items()}


def installed_sums(package: str) -> dict[str, str]:
    """The MD5 dpkg recorded for each file of the installed `package`, by its path; empty where it recorded
    none."""
    return dict(reversed(line.split("  ", 1)) for line in _control_lines(package, "md5sums") if "  " in line)


def same_modules(package: str, deb: Path) -> Optional[bool]:
    """Whether the installed `package` holds the files `deb` carries: each regular file `deb` carries is
    installed with its MD5, the one dpkg recorded, else the file's own under ROOT, and each file dpkg recorded
    is in `deb`. A conffile is the operator's and is not compared. None where `deb` does not read as a
    package, or where no file differs and one is installed but does not read for this user."""
    carried = carried_sums(deb)
    if carried is None:
        return None
    recorded = installed_sums(package)
    conffiles = {line.strip().lstrip("/") for line in _control_lines(package, "conffiles") if line.strip()}
    if any(path not in carried for path in recorded if path not in conffiles):
        return False
    found = {_installed_sum(recorded, path) for path in carried if path not in conffiles}
    if any(digest not in (carried[path], _UNREAD) for path, digest in found):
        return False

    return None if any(digest == _UNREAD for _, digest in found) else True


#: The digest of an installed file that does not read for this user.
_UNREAD = ""


def _installed_sum(recorded: dict[str, str], path: str) -> tuple[str, Optional[str]]:
    """`(path, MD5)` of the installed file at `path`: dpkg's record, else the file's own under ROOT, None
    where none is installed, `_UNREAD` where it does not read for this user."""
    if path in recorded:
        return path, recorded[path]
    try:
        return path, hashlib.md5((ROOT / path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return path, None
    except OSError:
        return path, _UNREAD


def _query(argv: list[str]) -> Optional[str]:
    """A dpkg command's answer, None where it fails or dpkg is absent."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True)
    except OSError:
        return None
    out = (done.stdout or "").strip()
    return out if done.returncode == 0 and out else None


def machine_release(host: str, spec: SystemPackage, release: str | None) -> str:
    """The release of the machine's system, which `spec` is built per, as the host package `host` read it.
    InstallError where it did not read."""
    if release is None:
        raise InstallError(f"{host}: its release does not read, and {spec.repository.split('/', 1)[1]} is built per "
                           f"release", RELEASES_URL.format(repository=spec.repository))

    return release


def refuse_release(spec: SystemPackage, release: str, alternative: str) -> None:
    """InstallError for a machine release `spec` is not built for, with `alternative` under its line."""
    if release not in spec.releases:
        raise InstallError(f"{spec.repository.split('/', 1)[1]} is built for {', '.join(sorted(spec.releases))}, "
                           f"and this machine runs {release}", alternative)


def _file(spec: SystemPackage, name: str, release: str) -> str:
    """The package file's name for `release` and dpkg's architecture. InstallError for a release the package
    is not built for, no dpkg, or a name that holds another placeholder."""
    refuse_release(spec, release, RELEASES_URL.format(repository=spec.repository))
    arch = _query(["dpkg", "--print-architecture"])
    if arch is None:
        raise InstallError(f"dpkg does not run here, and {name} is a Debian package")
    try:
        return string.Template(spec.file).substitute(release=release, arch=arch)
    except KeyError as exc:
        raise InstallError(f"{name}: its file {spec.file} names ${exc.args[0]}, and a file names "
                           f"$release and $arch alone") from exc


def _version(deb: Path) -> Optional[str]:
    """The version a package file carries; None for a file that is no package."""
    return _query(["dpkg-deb", "-f", str(deb), "Version"])


def _revision(version: Optional[str], want: str) -> Optional[int]:
    """The Debian revision of `version` where it is `want` with an optional `-<n>`, 0 for none, the number dpkg
    orders such versions by; None for another version."""
    found = re.fullmatch(re.escape(want) + r"(?:-(\d+))?", version or "")
    return None if found is None else int(found.group(1) or 0)


def _fsys(deb: Path) -> Optional[bytes]:
    """The tar of the files a package file installs; None where dpkg-deb does not run or refuses the file."""
    try:
        done = subprocess.run(["dpkg-deb", "--fsys-tarfile", str(deb)], capture_output=True)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def _carried(deb: Path) -> Optional[dict[str, bytes]]:
    """The bytes of each regular file `deb` installs, by the path dpkg records it under; None where the file
    does not read as a package."""
    data = _fsys(deb)
    if data is None:
        return None
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {_recorded_path(member.name): tar.extractfile(member).read() for member in tar if member.isreg()}


def _recorded_path(member: str) -> str:
    return member[2:] if member.startswith("./") else member.lstrip("/")


def _control_lines(package: str, member: str) -> list[str]:
    """The lines of the installed `package`'s control file `member`; none where dpkg keeps no such file."""
    path = _query(["dpkg-query", "--control-path", package, member])
    try:
        return Path(path).read_text().splitlines() if path else []
    except OSError:
        return []


def _stays(name: str, have: str, want: str, at_hand: Optional[Path], handed: bool, say) -> Optional[str]:
    """The line of the package installed at version `have` of the release `want` where it stays: none is at
    hand to compare, the file at hand is an older build of the tool's own page, or the same build and carries
    its files. None where the file at hand installs, said. InstallError where a bundle hands over (`handed`)
    an older build (`_older`)."""
    carried = _version(at_hand) if at_hand is not None else have
    order = _revision(carried, want) - _revision(have, want)
    if order < 0:
        return _older(name, have, at_hand, carried, handed)
    if order > 0:
        say(_newer(name, have, at_hand.name, carried))
        return None
    same = same_modules(name, at_hand) if at_hand is not None else None
    if same is False:
        say(f"{name} {have} is installed with other files than {at_hand.name} carries")
        return None

    return f"{name} {have} is installed" + (f" with the files {at_hand.name} carries" if same else "")


def _older(name: str, have: str, at_hand: Path, carried: str, handed: bool) -> str:
    """The line of the package installed at version `have` where the file `at_hand` carries the older build
    `carried`: a newer installed build stays over the file of the tool's own page. InstallError where a bundle
    hands the file over (`handed`), with the two commands that end the refusal, each run as printed: the
    file's removal, or its install on purpose."""
    if handed:
        path = shlex.quote(str(at_hand))
        raise InstallError(f"{name} {have} is installed, and {at_hand.name} carries the older {carried}",
                           f"rm {path}", f"sudo apt-get install --allow-downgrades {path}")

    return f"{name} {have} is installed"


def _beside(source: Optional[str], file: str) -> Optional[Path]:
    """The file `file` in the bundle directory `source` names, or beside the tarball it names; None where it
    holds none."""
    if not source:
        return None
    directory = Path(source) if Path(source).is_dir() else Path(source).parent
    # Absolute, since apt reads a bare name as a package name, not a file.
    found = (directory / file).resolve()
    return found if found.is_file() else None


def _at_hand(deb: Optional[Path], want: str) -> Optional[Path]:
    """The package file `deb`, a bundle's or the kept download, where it is of the release `want`; None
    otherwise. With neither at hand the install fetches the page's file."""
    return deb if deb is not None and _revision(_version(deb), want) is not None else None


def _keep_bundled(handed: Optional[Path], source: Optional[str], version: str, kept: str, replaces: str) -> None:
    """Keep the file `handed` of the bundle `source` as `kept`, in place of the copies the glob `replaces`
    matches, where the bundle states the tool's `version` (`release.states`): its file is then the tool's
    page's own. A file of any other bundle is installed as given and kept nowhere."""
    if handed is not None and states(source, version):
        downloads.keep(handed, kept, replaces)


def _download(repository: str, tag: str, file: str, ours: bool, say) -> Optional[Path]:
    """The package file `file` from the release page `tag`, kept once fetched beside the copies other pages
    served, which give way once it passes the version check (`install`). Where it does not fetch: None, said
    in one line, where the installed package is of the tool's release (`ours`), so a host with no network
    keeps it; InstallError otherwise."""
    name = repository.split("/", 1)[1]
    url = RELEASE_URL.format(repository=repository, tag=tag, file=file)
    try:
        return downloads.fetch(url, _kept_as(file, tag), "", say)
    except OSError as exc:
        if not ours:
            raise InstallError(f"{file} does not fetch: {exc}", OFFLINE) from exc
        say(f"{name}: the release page {tag} is not reached: {exc}")
        return None


def _replaces(name: str) -> str:
    """The glob of the kept copies of the package `name`, from any page, that a newly kept copy replaces."""
    return f"**/{name}_*.deb"


def _check_version(deb: Path, file: str, kept: str, want: str) -> str:
    """The version of the package file `deb`. InstallError where it is not of the release `want`; the
    download kept as `kept` is then forgotten."""
    have = _version(deb)
    if _revision(have, want) is None:
        if deb == downloads.kept(kept):
            downloads.forget(kept)
        raise InstallError(f"{file} is {have or 'no Debian package'}, and this nxs takes {want}", OFFLINE)
    return have


def _restarts(name: str, deb: Optional[Path]) -> list[str]:
    """The modules the package ships that the running kernel holds with another build id than the file the
    install leaves, by name."""
    return sorted(module for module, built in _modules(name, deb).items()
                  if built is not None and _loaded_build_id(module) not in (None, built))


def _modules(name: str, deb: Optional[Path]) -> dict[str, Optional[str]]:
    """The build id of each module the package ships, by module name: of the files `deb` carries, else of the
    files dpkg lists installed. None for a file whose build id does not read."""
    if deb is not None:
        files = {path: data for path, data in (_carried(deb) or {}).items() if MODULE_FILE.search(path)}
    else:
        listed = (_query(["dpkg-query", "-L", name]) or "").splitlines()
        files = {path: file_bytes(ROOT / path.lstrip("/")) for path in listed if MODULE_FILE.search(path)}
    return {Path(path).name.split(".ko", 1)[0].replace("-", "_"): _file_build_id(path, data)
            for path, data in files.items()}


def _loaded_build_id(module: str) -> Optional[str]:
    """The build id of the module `module` the running kernel holds, in hex; None where it holds none or its
    note does not read."""
    try:
        notes = (SYS_MODULE / module / "notes" / ".note.gnu.build-id").read_bytes()
    except OSError:
        return None
    return _note_build_id(notes, "=")


def _file_build_id(path: str, data: Optional[bytes]) -> Optional[str]:
    """The build id of the module file `path` holding `data`, in hex; None where it does not read or carries
    none. Python reads a plain, xz or gzip file itself; its library has no zstd, so `zstd` unpacks a `.zst`."""
    unpack = {".xz": lzma.decompress, ".gz": gzip.decompress, ".zst": _unzstd}.get(Path(path).suffix, bytes)
    try:
        return None if data is None else _elf_build_id(unpack(data))
    except (OSError, lzma.LZMAError, EOFError, struct.error):
        return None


def _unzstd(data: bytes) -> bytes:
    """The bytes the zstd stream `data` holds. OSError where `zstd` does not run or refuses it."""
    done = subprocess.run(["zstd", "-dcq"], input=data, capture_output=True)
    if done.returncode != 0:
        raise OSError(f"zstd: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def _elf_build_id(data: bytes) -> Optional[str]:
    """The GNU build id an ELF image carries in a note section, in hex; None for no ELF or no such note.
    struct.error for a truncated image."""
    if data[:4] != b"\x7fELF" or data[4:5] not in (b"\x01", b"\x02") or data[5:6] not in (b"\x01", b"\x02"):
        return None
    order = "<" if data[5] == 1 else ">"
    word, shoff_at, entsize_at, offset_at = ELF_LAYOUT[data[4]]
    (shoff,) = struct.unpack_from(order + word, data, shoff_at)
    entsize, count = struct.unpack_from(order + "HH", data, entsize_at)
    for at in range(shoff, shoff + entsize * count, entsize):
        (kind,) = struct.unpack_from(order + "I", data, at + 4)
        offset, size = struct.unpack_from(order + word * 2, data, at + offset_at)
        found = _note_build_id(data[offset:offset + size], order) if kind == SHT_NOTE else None
        if found is not None:
            return found
    return None


def _note_build_id(notes: bytes, order: str) -> Optional[str]:
    """The GNU build id among the ELF notes `notes` in byte order `order`, in hex; None where none is."""
    at = 0
    while at + 12 <= len(notes):
        namesz, descsz, kind = struct.unpack_from(order + "III", notes, at)
        desc = at + 12 + (namesz + 3) // 4 * 4
        if kind == NT_GNU_BUILD_ID and notes[at + 12:at + 12 + namesz] == b"GNU\0":
            return notes[desc:desc + descsz].hex()
        at = desc + (descsz + 3) // 4 * 4
    return None
