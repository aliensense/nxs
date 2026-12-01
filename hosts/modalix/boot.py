# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's boot loader (`loader`), and U-Boot's environment it reads: both boot slots, the
environment's two copies with their CRC, and the overlays its `dtbos` names.

U-Boot's boot script loads the base tree and every overlay `dtbos` names from the slot its `boot_path`
names, `/boot/boot-0/` or `/boot/boot-1/`. So the loader's change wants each of a port's overlays compiled
into both slots, and `dtbos` naming the bus overlay and the port's last, in place of a carrier's own camera
overlay, set by `fw_setenv` in the act. The state `fw_setenv` sets is keyed by `/boot/uboot.env`, its
bytes the value U-Boot takes of the two copies, since `fw_setenv` writes one copy of a redundant pair. An
image without the slots saves no environment: there its overlays go to the partition's top, and the line
for U-Boot's prompt is the operator's."""

from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs.host import boot as host_boot
from nxs.host import template
from nxs.install.privileged import Act

if TYPE_CHECKING:
    from nxs.host.package import HostPackage

#: U-Boot's two boot slots, directories of the FAT partition the image mounts at /boot.
BOOT_SLOTS = ("boot/boot-0", "boot/boot-1")
#: U-Boot's environment on that partition, a copy and its redundant twin.
UBOOT_ENV = ("boot/uboot.env", "boot/uboot-redund.env")
#: A carrier's own camera overlay, which U-Boot boots on SiMa's developer kit. It connects the
#: same mux and power-down lines and declares the carrier's cameras, so the bus overlay takes its place.
CARRIER_OVERLAY = re.compile(r"-carrier-som\.dtbo$")


def uboot_env(paths: Tuple[Path, ...]) -> Dict[str, str]:
    """The U-Boot environment the boot partition holds, {} when no copy
    reads whole. A copy is a CRC32 of its data, a flag byte in the
    redundant layout, then `name=value` strings. Of two redundant copies
    U-Boot takes the one written last, by the flag that counts up and
    wraps from 255 to 0, the first on a tie; a copy of the plain layout
    stands in without one."""
    body = _taken(*_copies(paths))

    return _variables(body) if body is not None else {}


def _copies(paths: Tuple[Path, ...]) -> Tuple[List[Tuple[int, bytes]], List[bytes]]:
    """The copies at `paths` that read whole: each redundant one's flag and data, and each plain one's data."""
    redundant: List[Tuple[int, bytes]] = []
    plain: List[bytes] = []
    for path in paths:
        try:
            data = Path(path).read_bytes()
        except OSError:
            continue
        if len(data) < 6:
            continue
        crc = struct.unpack("<I", data[:4])[0]
        if zlib.crc32(data[5:]) & 0xFFFFFFFF == crc:
            redundant.append((data[4], data[5:]))
        elif zlib.crc32(data[4:]) & 0xFFFFFFFF == crc:
            plain.append(data[4:])
    return redundant, plain


def _taken(redundant: List[Tuple[int, bytes]], plain: List[bytes]) -> Optional[bytes]:
    """The data U-Boot takes of the copies: of two redundant ones the one written last, else the one
    redundant, else the first plain one; None for none."""
    if len(redundant) == 2:
        (a, body_a), (b, body_b) = redundant
        return body_a if _written_after(a, b) else body_b
    if redundant:
        return redundant[0][1]
    return plain[0] if plain else None


def _written_after(a: int, b: int) -> bool:
    """Whether the copy flagged `a` was written after, or with, the one flagged `b`: the flag counts up and
    wraps from 255 to 0."""
    return (a == 0 and b == 255) or (a >= b and not (a == 255 and b == 0))


def _variables(body: bytes) -> Dict[str, str]:
    """The `name=value` strings of a copy's data, up to the first empty one."""
    env: Dict[str, str] = {}
    for item in body.split(b"\x00"):
        if not item:
            break
        key, _, value = item.partition(b"=")
        env[key.decode(errors="replace")] = value.decode(errors="replace")
    return env


def dtbos_with(booted: Sequence[str], name: str) -> Tuple[List[str], List[str]]:
    """`dtbos` once it names `name`: last, after the overlays it names, in
    place of a carrier's own camera overlay where one boots. The new list,
    and the carrier overlays it dropped."""
    carriers = [dtbo for dtbo in booted if CARRIER_OVERLAY.search(dtbo)]
    kept = [dtbo for dtbo in booted if dtbo not in carriers and dtbo != name]

    return kept + [name], carriers


#: The machine's path the loader keys U-Boot's `dtbos` by, and the partition's top.
DTBOS_KEY = "/" + UBOOT_ENV[0]
TOP = "/boot"
#: The suffix of an overlay source among a port's boot files, and of the overlay the loader installs.
SOURCE_SUFFIX, DTBO_SUFFIX = ".dts", ".dtbo"
#: Why the bus overlay takes a carrier's own camera overlay's place.
STANDS_IN = "it connects the camera mux and power-down lines, and declares no camera"


def loader(package: HostPackage) -> "UBoot":
    """The Modalix's loader over `package`'s machine."""
    return UBoot(package)


class UBoot:
    """The U-Boot loader: a port's overlays in both boot slots and `dtbos`, judged and installed as one act."""

    #: U-Boot's boot script loads the base tree itself, so `nxs compose --fdt` names none here.
    NAMES_FDT = False

    def __init__(self, package: HostPackage) -> None:
        self._package = package

    def change(self, port: str, files: Mapping[str, bytes], declared) -> host_boot.Change:
        """The change that installs the port `port`'s overlay sources `files` compiled, named in `dtbos` for
        the declared ports `declared` (None for every port `dtbos` names)."""
        own = self._overlay(port)
        # The port's own overlay last, as `dtbos` names it.
        compiled = dict(sorted(_compiled(files).items(), key=lambda item: item[0] == own))
        booted = self._dtbos()
        dtbos, carriers = self._named(booted, compiled, port)
        dtbos, stray = self._declared(dtbos, port, declared)

        return self._made(f"{self._package.name}-boot-{port}", compiled, booted, dtbos, carriers, stray)

    def entry(self, fdt: Optional[str]) -> host_boot.Change:
        """The host's own change of `dtbos`, outside any port's: where the machine boots no camera bus
        (`HostPackage.boots_no_camera_bus`), the overlays every port lays beside its own (`boot.shared`, the
        bus overlay) copied into both slots and named in `dtbos`, in place of a carrier's own camera overlay.
        Empty where a bus stands. `fdt` names nothing here (`NAMES_FDT`)."""
        del fdt
        name = f"{self._package.name}-boot"
        if not self._package.boots_no_camera_bus():
            return host_boot.Change(act=Act(name=name, files={}, modes={}, commands=()), wanted={}, installed={},
                                    lines=())
        compiled = _compiled(host_boot.shared(self._package))
        booted = self._dtbos()
        dtbos, carriers = self._named(booted, compiled, None)

        return self._made(name, compiled, booted, dtbos, carriers, [])

    def _made(self, name: str, compiled: Mapping[str, bytes], booted: List[str], dtbos: List[str], carriers,
              stray: List[str]) -> host_boot.Change:
        """The change, named `name` as its act is, that copies the overlays `compiled` into both slots and sets
        `dtbos` from `booted` to `dtbos`, with the lines of the carrier overlays it drops and of `stray`."""
        slots = self._slots()
        places = slots or (TOP,)
        wanted, installed = self._held(compiled, places)
        if slots:
            wanted[DTBOS_KEY], installed[DTBOS_KEY] = _value(dtbos), self._booted_value(booted)
        changed = _differing(wanted, installed)
        setenv = wanted.get(DTBOS_KEY) != installed.get(DTBOS_KEY)
        lines = (*_copied(changed, places), *stray, *_named_lines(dtbos, carriers, slots, setenv))
        act = Act(name=name, files=changed, modes={}, commands=_setenv(dtbos) if setenv else ())

        return host_boot.Change(act=act, wanted=wanted, installed=installed,
                                lines=lines if changed or setenv else (), dropped=tuple(stray) if setenv else ())

    def state(self) -> Mapping[str, Any]:
        """`dtbos` and the overlays it names, as the host page prints them; none where it names none."""
        overlays = self._dtbos()
        return {"entry": "dtbos", "overlays": overlays} if overlays else {}

    def _booted_value(self, booted: List[str]) -> Optional[bytes]:
        """The value of `dtbos` U-Boot boots with, where its environment reads: an environment that reads and
        names no overlay stands, as an empty `dtbos`."""
        return _value(booted) or (b"" if self._env() else None)

    def _held(self, compiled: Mapping[str, bytes], places: Sequence[str]) -> Tuple[Dict[str, bytes], Dict[str, Any]]:
        """Each overlay wanted at each of `places`, and what stands at each of those paths."""
        wanted = {f"{place}/{name}": data for place in places for name, data in compiled.items()}
        return wanted, {path: self._read(path) for path in wanted}

    def _named(self, booted: List[str], compiled: Mapping[str, bytes],
               port: Optional[str]) -> Tuple[List[str], List[str]]:
        """`dtbos` once it names the bus overlay, where it names none yet, then each port's overlay `compiled`
        holds in the connectors' order, `port`'s among them, after it, none for the host's own change (`port`
        None): the list, and the carrier overlays it dropped. Every port's change of one generation names them
        in one order."""
        dtbos, carriers = list(booted), []
        owns = [own for own in (self._overlay(c.name) for c in self._package.connectors()) if own in compiled]
        if port is not None and self._overlay(port) not in owns:
            owns = [*owns, self._overlay(port)]
        for name in [name for name in compiled if name not in owns and name not in booted] + owns:
            dtbos, dropped = dtbos_with(dtbos, name)
            carriers += [(name, carrier) for carrier in dropped]

        return dtbos, carriers

    def _declared(self, dtbos: List[str], port: str, declared) -> Tuple[List[str], List[str]]:
        """`dtbos` without the overlay of each port outside `declared` and `port`, and a line each."""
        if declared is None:
            return dtbos, []
        stray = {self._overlay(other): other for other in (c.name for c in self._package.connectors())
                 if other not in {*declared, port} and self._overlay(other) in dtbos}

        return ([name for name in dtbos if name not in stray],
                [f"dropped {name} from U-Boot's dtbos: port {other} is not declared" for name, other in stray.items()])

    def _overlay(self, port: str) -> str:
        """The overlay the package names for the port `port`."""
        return template.render(self._package.spec.boot["name"], {"port": port}) + DTBO_SUFFIX

    def _dtbos(self) -> List[str]:
        """The overlays `dtbos` names, as U-Boot takes the environment; [] where it does not read."""
        return self._env().get("dtbos", "").split()

    def _env(self) -> Dict[str, str]:
        """U-Boot's environment as U-Boot takes it, {} where no copy reads (`uboot_env`)."""
        return uboot_env(tuple(self._package.on_machine(path) for path in UBOOT_ENV))

    def _slots(self) -> Tuple[str, ...]:
        """Both boot slots by the machine's path, none on an image without them."""
        slots = tuple(f"/{slot}" for slot in BOOT_SLOTS)
        return slots if all(self._package.on_machine(slot).is_dir() for slot in slots) else ()

    def _read(self, path: str) -> Optional[bytes]:
        on_machine = self._package.on_machine(path)
        return on_machine.read_bytes() if on_machine.is_file() else None


def _differing(wanted: Mapping[str, bytes], installed: Mapping[str, Any]) -> Dict[str, bytes]:
    """Each overlay file `wanted` that differs from what stands at its path, `dtbos` aside."""
    return {path: data for path, data in wanted.items() if path != DTBOS_KEY and installed[path] != data}


def _setenv(dtbos: List[str]) -> Tuple[Tuple[str, ...], ...]:
    """The command that sets U-Boot's `dtbos` to `dtbos`."""
    return (("fw_setenv", "dtbos", " ".join(dtbos)),)


def _compiled(files: Mapping[str, bytes]) -> Dict[str, bytes]:
    """Each overlay source of `files` compiled, by the overlay's file name."""
    return {f"{Path(name).stem}{DTBO_SUFFIX}": host_boot.compiled(name, source)
            for name, source in files.items() if name.endswith(SOURCE_SUFFIX)}


def _value(dtbos: Sequence[str]) -> Optional[bytes]:
    """`dtbos` as the loader keys it: the names, then a newline; None where it names none."""
    return (" ".join(dtbos) + "\n").encode() if dtbos else None


def _copied(changed: Mapping[str, bytes], places: Sequence[str]) -> List[str]:
    """A line per overlay the change copies, with the places it goes."""
    names = dict.fromkeys(Path(path).name for path in changed)
    return [f"{name} into {' and '.join(place for place in places if f'{place}/{name}' in changed)}"
            for name in names]


def _named_lines(dtbos: List[str], carriers, slots, setenv: bool) -> List[str]:
    """What the loader says of `dtbos`: its new list with the overlay that stands in for a carrier's own, or,
    on an image without the slots, the line for U-Boot's prompt."""
    note = "".join(f" ({name} stands in for {carrier}: {STANDS_IN})" for name, carrier in carriers)
    if not slots:
        own = dtbos[-1]
        return [f"this image saves no U-Boot environment, so its boot script has to name {own}",
                f'  - at U-Boot\'s prompt: env set dtbos "{" ".join(dtbos)}"; boot{note}']

    return [f"U-Boot's dtbos: {' '.join(dtbos)}{note}"] if setenv else []
