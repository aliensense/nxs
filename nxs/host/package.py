# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""One host package: its `host.yaml` loaded and checked, its claim on a machine, and its facts. It answers
`OwnerFacts`, which the camera family's laws read through the host's `description.laws`."""

from __future__ import annotations

import importlib
import os
import platform
import re
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Mapping

import yaml

from nxs._generated_constants import Personality
from nxs.host.connectors import Connector, discovered

if TYPE_CHECKING:
    from nxs.compose import Program
    from nxs.host.boot import Loader
    from nxs.host.encoders import EncoderRow
    from nxs.host.schema import HostSpec
    from nxs.host.solved import HostSolved
    from nxs.install.system import SystemPackage
    from nxs.roots import Composed

#: A host package's file of facts.
MANIFEST = "host.yaml"
#: The frame sources the camera family's own library serves: plain V4L2 capture, and the same with the
#: host's ISP stage.
V4L2_SOURCES = ("v4l2-raw", "v4l2-isp")
#: The camera family's V4L2 frame library, which the host package that names a V4L2 source carries.
V4L2_LIBRARY = "libnxs-v4l2.so"
#: The format a part is handed out in where the package names none, by the part's word.
ENCODINGS = {"color": ("rgb8",), "mono": ("mono8",)}
#: The device-tree file whose NUL-separated entries a `claim.compatible` entry is one of.
COMPATIBLE = Path("proc") / "device-tree" / "compatible"


class HostPackageError(Exception):
    """A host package whose `host.yaml` does not load or check."""


class HostPackage:
    """One host package on one machine. Its `pair` is the host's lines of a link's part in a synced pair,
    the mapping `frames.pair`, in its order; empty for none."""

    name: str
    directory: Path
    fallback: bool
    spec: HostSpec

    @classmethod
    def of(cls, directory: Path, machine: Path = Path("/"), python: str | None = None) -> HostPackage:
        """The package in `directory`, on the machine rooted at `machine`, its Python imported as `python`,
        None for a package with no Python."""
        from nxs.host import schema

        path = Path(directory) / MANIFEST
        try:
            raw = yaml.safe_load(path.read_text())
        except (OSError, yaml.YAMLError) as exc:
            raise HostPackageError(f"{path}: {exc}") from None
        return cls(Path(directory), schema.check(path, raw), Path(machine), python)

    def __init__(self, directory: Path, spec: HostSpec, machine: Path, python: str | None = None) -> None:
        self.name = spec.host
        self.directory = directory
        self.fallback = spec.fallback
        self.spec = spec
        self._machine = machine
        self._python = python

    def claims(self) -> bool:
        """Whether this machine is the package's: every entry of its `claim` holds. A package that states no
        claim claims a machine only as the fallback."""
        claim = self.spec.claim
        if claim is None:
            return self.fallback
        compatible = claim.get("compatible")
        if compatible and not set(compatible) & set(self._read(COMPATIBLE).split("\x00")):
            return False
        return "file" not in claim or self.on_machine(claim["file"]).exists()

    def serial(self) -> str | None:
        """The machine's serial number, None where the package names no file for it or none stands."""
        return self._stated_line(self.spec.serial) or None

    def release(self) -> str | None:
        """The machine's release, by the package's `release` file and pattern; None where none matches.
        Two groups or more are joined with dots."""
        if self.spec.release is None:
            return None
        found = re.search(self.spec.release["pattern"], self._read(self.spec.release["file"]), re.MULTILINE)
        return ".".join(found.groups()) if found else None

    def stack(self) -> str | None:
        """The word the host's stack is named by before its release (`l4t`), None where the package states
        none."""
        return (self.spec.release or {}).get("stack")

    def product(self) -> str:
        """The product name the tool prints after the host's type, "" where the package states none."""
        return self.spec.product or ""

    def model(self) -> str | None:
        """The machine's model, by the package's `model` file, else the default it states; None where the
        package states no model."""
        if self.spec.model is None:
            return None
        return self._stated_line(self.spec.model) or self.spec.model["default"]

    def connectors(self) -> tuple[Connector, ...]:
        """The camera connectors, stated or found on the machine."""
        if self.spec.connectors is not None:
            return tuple(Connector(name=name, bus=entry["bus"], rows=entry["rows"], boot=entry.get("boot", {}),
                                   streams_max=_places(entry["rows"])) for name, entry in self.spec.connectors.items())
        pattern, rows = self.spec.discover["pattern"], self.spec.discover["rows"]
        alias = pattern.rsplit("-", 1)[0]
        return tuple(Connector(name=name, bus=f"{alias}-{name}", rows=rows, boot={}, streams_max=_places(rows))
                     for name in discovered(pattern, self._machine))

    def boots_no_camera_bus(self) -> bool:
        """Whether the machine boots none of the camera buses the package states: it states a connector, and no
        connector's bus stands on the machine. `nxs generate` says so, and `nxs compose` with no declaration
        takes the host's own boot step for the buses."""
        buses = [connector.bus for connector in self.connectors() if connector.bus]

        return bool(buses) and not any(os.path.exists(self.on_machine(bus)) for bus in buses)

    def rows(self) -> Mapping[str, int]:
        """The host's own rows."""
        return dict(self.spec.rows or {})

    def system_package(self) -> SystemPackage | None:
        """The system package the install brings, None for none."""
        from nxs.install.system import SystemPackage

        stated = self.spec.system_package
        return SystemPackage(**stated) if stated is not None else None

    def files(self, solved: HostSolved) -> dict[str, bytes]:
        """The files a root's composition lays for the port `solved` reads, by path: its boot files."""
        from nxs.host import boot

        return boot.render(self, solved)

    def program_names(self) -> tuple[str, ...]:
        """The roles the package runs a program in, its `programs` list."""
        return tuple(self.spec.programs)

    def programs(self, composed: Composed, view=None) -> Mapping[str, Program]:
        """The role bodies every host shares, by role, for the root `composed` at its port, read through the
        generation's `view` where the root holds none. The host block lays its package module's bodies over
        them."""
        from nxs.host import roles
        from nxs.host.solved import HostSolved

        return roles.programs(self, HostSolved.of(composed, composed.name, self, view), None, print)

    def hold(self, composed: Composed) -> Any:
        """The camera bus of the root `composed`'s port, open, closed by the caller. InfeasibleConfig where
        the package has no connector there or its bus does not open."""
        from nxs import _libnxs
        from nxs.finding import InfeasibleConfig

        bus = self.bus(composed.name)
        if bus is None:
            raise InfeasibleConfig(f"{composed.name}: the {self.name} host has no camera connector there",
                                   alternatives=[f"nxs describe {self.name}"])
        try:
            return _libnxs.Bus.open(bus)
        except OSError as exc:
            raise InfeasibleConfig(f"{bus} does not open: {exc.strerror or exc}",
                                   alternatives=[f"ls -l {bus}"]) from exc

    def masters(self) -> bool:
        """A host flashes the NXS Pods on its ports."""
        return True

    def module(self, name: str) -> ModuleType | None:
        """The package's module `name`, None where the package has no Python or no `<name>.py`."""
        if self._python is None or not (self.directory / f"{name}.py").is_file():
            return None
        return importlib.import_module(f"{self._python}.{name}")

    def loader(self) -> Loader | None:
        """The package's boot loader, from the module `boot.loader` names; None where it names none. A named
        module or `loader` that is missing is refused with the file."""
        name = (self.spec.boot or {}).get("loader")
        if name is None:
            return None
        module = self.module(name)
        if module is None or not hasattr(module, "loader"):
            raise HostPackageError(f"{self.directory / f'{name}.py'}: offers no loader(package) for boot.loader")
        return module.loader(self)

    def on_machine(self, path) -> Path:
        """The machine's file `path`, under the machine's root."""
        return self._machine / str(path).lstrip("/")

    def bus(self, connector: str) -> str | None:
        """The device a consumer's restart opens for `connector`, None for none."""
        return next((c.bus for c in self.connectors() if c.name == connector), None)

    def frames(self) -> tuple[str, str | None] | None:
        """The frame library and its data directory, None for none. The library is this machine's build in
        the package (`frame_place`), where the host's wheel lays it: `v4l2-raw` and `v4l2-isp` name the camera
        family's V4L2 library (`V4L2_LIBRARY`), another name a library of the package's own. The data
        directory is a path in the package, or in the state store where it starts with the `$state` hole."""
        from nxs import store
        from nxs.host import record, template

        frames = self.spec.frames
        if frames is None:
            return None
        source, data = frames["source"], frames.get("data")
        # The state store is read only where the path names it: another package's frames read no store.
        held = {record.STATE: str(store.state_dir())} if data and record.STATE in template.holes(data) else {}
        data = str(self.directory / template.render(data, held)) if data else None
        name = V4L2_LIBRARY if source in V4L2_SOURCES else source

        return str(self.directory / frame_place(name, platform.machine())), data

    def opens_capture_node(self) -> bool:
        """Whether the frame library opens each link's capture node from its record: the camera family's V4L2
        library."""
        return self._frames.get("source") in V4L2_SOURCES

    def encoding(self, part: int) -> str:
        """The format the host hands part `part` out in: the first of the part's list, the camera's own."""
        return self.order(part)[0]

    def order(self, part: int) -> tuple[str, ...]:
        """The formats the frame library hands part `part` out in, in the camera's order: the part's list of
        `frames.encoding`."""
        word = "mono" if int(part) == Personality.SensorPart.MONO else "color"
        return tuple((self._frames.get("encoding") or ENCODINGS)[word])

    def encoders(self) -> tuple[EncoderRow, ...]:
        """The encoder rows the host states, the key `encoders`, in its order; none for no key."""
        return self.spec.encoders

    def encodings(self) -> tuple[str, ...]:
        """The formats the frame library hands a link out in, a colour part's list then a monochrome one's,
        each in the camera's order and each once; none for a package with no frame library."""
        if self.spec.frames is None:
            return ()
        handed = self._frames.get("encoding") or ENCODINGS

        return tuple(dict.fromkeys(encoding for word in ENCODINGS for encoding in handed[word]))

    def restart_ms(self) -> int | None:
        """The first frame's wait before a consumer restarts the output, None for none."""
        return self._frames.get("restart_ms")

    def starts_port_together(self) -> bool:
        """Whether the receiver starts a port's channels behind one closing of the output's gate."""
        return bool(self._frames.get("starts_port_together", False))

    def gate_settle_ms(self) -> int | None:
        """The lanes' rest after the gate switches, in ms, on a host that starts a port together."""
        return self._frames.get("gate_settle_ms")

    def link_owner_depth(self) -> int | None:
        """The depth a link owner opens its capture session at, None for the frame library's own."""
        return self._frames.get("link_owner_depth")

    def record(self) -> Mapping[str, Any]:
        """The lines the host states in each link's capture record, by key in the file's order, and under
        `record` whether the record names its own path (`frames.record`); empty for none."""
        return self._frames_lines("record")

    def head_image(self) -> bool:
        """Whether the frame library runs the camera's image on a passive node's head, which the record names
        (`frames.head_image`)."""
        return bool(self._frames.get("head_image", False))

    def pair(self) -> Mapping[str, Any]:
        return self._frames_lines("pair")

    def needs_stand_in(self) -> bool:
        """Whether a lost link of a pair of one kind takes the other link's stream while it is down."""
        return bool(self._frames.get("stand_in", False))

    @property
    def _frames(self) -> Mapping[str, Any]:
        return self.spec.frames or {}

    def _frames_lines(self, key: str) -> Mapping[str, Any]:
        """The mapping `frames.<key>` of the package, in its order; empty for none."""
        return dict(self._frames.get(key) or {})

    def _stated_line(self, stated: Mapping[str, str] | None) -> str | None:
        """The text of the machine's file a package entry names (`file`), its NULs, spaces and newlines
        stripped; None where the package states no such entry."""
        return None if stated is None else self._read(stated["file"]).strip("\x00 \n")

    def _read(self, path: Any) -> str:
        """The text of the machine's file `path`, "" where none can be read."""
        try:
            return self.on_machine(path).read_bytes().decode(errors="replace")
        except OSError:
            return ""


def frame_place(name: str, machine: str) -> Path:
    """Where a host package's directory holds the build of the frame library `name` for `machine` (`aarch64`,
    `x86_64`): the host's wheel lays each build there (`scripts/wheels/nodes.py`), and the tool loads this
    machine's from there (`HostPackage.frames`)."""
    return Path(machine) / name


def library_path(name: str, beside: Path) -> str:
    """A frame library's path: this machine's build of that name under `beside`, a host package's directory
    (`frame_place`); else the bare name, for a library built beside libnxs or on the linker's path."""
    path = beside / frame_place(name, platform.machine())

    return str(path) if path.is_file() else name


def _places(rows: Mapping[str, Any]) -> int:
    """A connector's stream places: its `vcs` row's value, 0 for none."""
    vcs = rows.get("vcs", 0)
    return int(max(vcs) if isinstance(vcs, list) else vcs)
