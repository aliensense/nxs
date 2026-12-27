# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A port's boot files: rendered from the package's templates and the solved table, checked, and judged
against the running boot.

`took` answers False where the installed bytes differ from the wanted ones. Where they are equal and the
tool's record names the running boot, it answers False: that boot staged or landed them. A record of another
boot that saw the bytes land answers True. Any other file, one another hand wrote or one a step staged in
another boot landed, is judged by its time against the boot's start. It answers None where no file stands,
where the boot's start is unknown, or where the file is dated after the present. A clock that lost its time in
a power cut and started behind the file dates it so.

The port's boot file is its overlay, rendered from the package's `port` template. Every other template is a
child joined into the hole of its name: `mode` once per row of the port's capture table, `channel` once per
stream. A row's values are its record's fields; a port's are its name, its staged rows by their suffix, the
connector's boot facts and the host rows. A package whose templates need values no fact states as it stands
offers a slot function in its module `slots`, `slots(package, solved) -> (values, rows)`: its values are laid
over the port's, and its rows, each a list or a function of the values the child joins into, over the
children's by name. The overlays `boot.shared` names, each rendered from the host rows alone, lie beside
every port's own."""

from __future__ import annotations

import dataclasses
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, Protocol

from nxs.host import template
from nxs.host.package import HostPackageError
from nxs.host.template import Rows

if TYPE_CHECKING:
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved
    from nxs.install.privileged import Act

#: The template a port's boot file is rendered from.
PORT = "port"
#: The package module that offers the slot function.
SLOTS = "slots"
#: Where a port's overlay source lies among its boot files, by the overlay's name.
OVERLAY = "overlay/{name}.dts"
#: The suffix of an overlay source among a port's boot files, and of the overlay a loader installs.
SOURCE_SUFFIX, DTBO_SUFFIX = ".dts", ".dtbo"
#: The tools that check a boot file, and the package that brings them.
TOOLS = ("dtc", "fdtoverlay")
TOOLS_PACKAGE = "device-tree-compiler"


@dataclasses.dataclass(frozen=True)
class Written:
    """The tool's record of a boot file: the boot it wrote the record in, the file's sha256, and whether that
    boot saw the bytes land, else only staged them."""

    boot_id: str
    sha256: str
    landed: bool


@dataclasses.dataclass(frozen=True)
class Boot:
    """The running boot: its id, its start, the boot file's modification time and the present on the same
    clock, each None where unknown."""

    id: str | None
    started: float | None
    modified: float | None
    now: float | None = None


@dataclasses.dataclass(frozen=True)
class Change:
    """A port's boot-table change as its loader makes it. `wanted` is the whole wanted state by the machine's
    path, changed or not, in the form the loader installs, a state a command sets keyed by the file that holds
    it. `installed` is what stands at each of those paths, None where nothing does. `act` leaves `wanted`
    installed and is empty where nothing differs. `lines` are what the loader says once the act applied, and
    `dropped` the ones of them that name an entry the change leaves out, which the judgement says as it stages
    the act."""

    act: Act
    wanted: Mapping[str, bytes]
    installed: Mapping[str, bytes | None]
    lines: tuple[str, ...]
    dropped: tuple[str, ...] = ()


class Loader(Protocol):
    """A host's boot loader: a port's boot-table change, and its state. A loader module offers it as
    `loader(package: HostPackage) -> Loader`, and names its act `<host>-boot-<port>`."""

    def change(self, port: str, files: Mapping[str, bytes], declared) -> Change:
        """The change that installs the boot files `files`, the port `port`'s and those of the generation's other
        declared ports on the host, for the declared ports `declared`, None for every port the entry names.
        Each declared port's change installs the same entry."""

    def state(self) -> Mapping[str, Any]:
        """The loader's state as the host page prints it."""


def render(package: HostPackage, solved: HostSolved) -> dict[str, bytes]:
    """The boot files of the port `solved` reads, from `package`'s templates, by name."""
    stated = package.spec.boot
    if stated is None:
        return {}
    texts = {name: (package.directory / path).read_text() for name, path in stated["templates"].items()}
    slot_values, slot_rows = _slotted(package, solved)
    values = {**_port_values(package, solved), **slot_values}
    rows = {**{name: rows_of(solved) for name, rows_of in _ROWS.items()}, **slot_rows}
    children = {name: (text, rows.get(name, ())) for name, text in texts.items() if name != PORT}
    try:
        name = template.render(stated["name"], values)
        port = {OVERLAY.format(name=name): template.render(texts[PORT], values, children).encode()}
    except template.TemplateError as exc:
        raise template.TemplateError(f"{package.directory / stated['templates'][PORT]}: {exc}") from None
    return {**port, **shared(package)}


def check(base_dtb: Path, sources: Mapping[str, bytes]) -> None:
    """Refuse a source of `sources` that does not compile over the base device tree `base_dtb`."""
    tools = {tool: shutil.which(tool) for tool in TOOLS}
    missing = [tool for tool, found in tools.items() if found is None]
    if missing:
        verb = "is" if len(missing) == 1 else "are"
        raise HostPackageError(f"{' and '.join(missing)} {verb} not installed, so no boot file is checked\n"
                               f"  - sudo apt install {TOOLS_PACKAGE}")
    with tempfile.TemporaryDirectory() as scratch:
        blobs = [_compiled(tools["dtc"], name, source, Path(scratch) / f"{index}.dtbo")
                 for index, (name, source) in enumerate(sources.items())]
        said = _run([tools["fdtoverlay"], "-i", str(base_dtb), "-o", str(Path(scratch) / "applied.dtb"), *blobs])
    if said is not None:
        raise HostPackageError(f"{', '.join(sources)}: fdtoverlay does not apply them over {base_dtb}: {said}")


def compiled(name: str, source: bytes) -> bytes:
    """The overlay source `source` compiled to the bytes a loader installs, its labels kept so the boot loader
    resolves references to the base tree. Refused by its `name` where dtc is not installed or refuses it."""
    dtc = shutil.which("dtc")
    if dtc is None:
        raise HostPackageError(f"dtc is not installed, so {name} does not compile\n  - sudo apt install {TOOLS_PACKAGE}")
    with tempfile.TemporaryDirectory() as scratch:
        return Path(_compiled(dtc, name, source, Path(scratch) / "overlay.dtbo")).read_bytes()


def compiled_overlays(files: Mapping[str, bytes], directory: str = "") -> dict[str, bytes]:
    """Each overlay source of `files` compiled (`compiled`), by the overlay's file name, under `directory`
    where one is given: the overlays a loader installs."""
    prefix = f"{directory}/" if directory else ""

    return {f"{prefix}{Path(name).stem}{DTBO_SUFFIX}": compiled(name, source)
            for name, source in files.items() if name.endswith(SOURCE_SUFFIX)}


def took(installed: bytes | None, wanted: bytes, written: Written | None, boot: Boot) -> bool | None:
    """Whether the running boot took the wanted file, as the module's text says."""
    if installed is None:
        return None
    if installed != wanted:
        return False
    if (recorded := _recorded(installed, written, boot)) is not None:
        return recorded
    if boot.started is None or boot.modified is None:
        return None
    if boot.now is not None and boot.modified > boot.now:
        return None

    return boot.modified < boot.started


def _recorded(installed: bytes, written: Written | None, boot: Boot) -> bool | None:
    """What the tool's record `written` of `installed` answers: False where it names the running boot, True where
    another boot saw the bytes land, None where it says neither or names other bytes."""
    if written is None or written.sha256 != hashlib.sha256(installed).hexdigest():
        return None
    if written.boot_id == (boot.id or ""):
        return False

    return True if written.landed else None


def shared(package: HostPackage) -> dict[str, bytes]:
    """The overlays `boot.shared` names, which every port lays beside its own and a host's own boot step lays
    alone, each rendered from the host rows, by name; none where the package names none."""
    values = _scalars(package.rows())
    files = {}
    for name, path in (package.spec.boot or {}).get("shared", {}).items():
        try:
            files[OVERLAY.format(name=name)] = template.render((package.directory / path).read_text(), values).encode()
        except template.TemplateError as exc:
            raise template.TemplateError(f"{package.directory / path}: {exc}") from None
    return files


def _slotted(package: HostPackage, solved: HostSolved) -> tuple[Mapping[str, str], Mapping[str, Rows]]:
    """The values and rows the package's slot function adds for the port `solved` reads; none where it offers
    none."""
    module = package.module(SLOTS)
    if module is None:
        return {}, {}

    return module.slots(package, solved)


def _port_values(package: HostPackage, solved: HostSolved) -> dict[str, str]:
    """A port's values: its name, its staged rows by their suffix, its connector's boot facts and the host rows."""
    prefix = f"{solved.port}_"
    staged = {key[len(prefix):]: value for key, value in solved.staged.items() if key.startswith(prefix)}
    return {**_scalars(package.rows()), **_scalars(solved.connector.boot), **_scalars(staged), "port": solved.port}


def _mode_rows(solved: HostSolved) -> list[dict[str, str]]:
    """The rows of the port's capture table, each with its index. Every stream carries the port's table."""
    table = next(iter(solved.modes.values()), ())
    return [{**_scalars(vars(row)), "index": str(index)} for index, row in enumerate(table)]


def _channel_rows(solved: HostSolved) -> list[dict[str, str]]:
    """The port's streams, each with its node's form by its word."""
    return [_scalars({**vars(stream), "form": stream.form.value}) for stream in solved.streams]


#: The rows of each child template the tool knows, by the child's name.
_ROWS: Mapping[str, Callable[[Any], list[dict[str, str]]]] = {"mode": _mode_rows, "channel": _channel_rows}


def _scalars(values: Mapping[str, Any]) -> dict[str, str]:
    """The numbers and words of `values` as a template's text, a truth as 1 or 0."""
    return {key: str(int(value) if isinstance(value, bool) else value) for key, value in values.items()
            if isinstance(value, (int, float, str))}


def _compiled(dtc: str, name: str, source: bytes, blob: Path) -> str:
    """The path of `source` compiled to `blob`, refused by its `name` where dtc refuses it."""
    source_path = blob.with_suffix(".dts")
    source_path.write_bytes(source)
    said = _run([dtc, "-q", "-@", "-I", "dts", "-O", "dtb", "-o", str(blob), str(source_path)])
    if said is not None:
        raise HostPackageError(f"{name}: dtc refuses it: {said}")

    return str(blob)


def _run(argv: list[str]) -> str | None:
    """None where `argv` succeeds, else its exit and its error lines as one line."""
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode == 0:
        return None
    lines = "; ".join(line.strip() for line in done.stderr.splitlines() if line.strip())

    return f"exit {done.returncode}" + (f", {lines}" if lines else "")
