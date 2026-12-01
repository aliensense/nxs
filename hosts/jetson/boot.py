# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's boot loader (`loader`), and the extlinux boot configuration it reads as text: the labels, the
overlays and the FDT each carries, the vendor base tree blessed for the module, and the camera package's
companion overlays a port's label needs.

The loader's change installs a port's overlays compiled into the boot directory and writes the generated
label, the DEFAULT, carrying them after the camera package's mux overlay and the other ports' overlays. The
label names the FDT its own line or the label it copies names, each only where the file stands on the
machine, else this module's base tree (`blessed_dtb`). The operator's own labels are never touched, and the original
extlinux.conf is kept beside it once."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Collection, Dict, List, Mapping, Optional

from nxs.host import boot as host_boot
from nxs.host.package import COMPATIBLE
from nxs.install.privileged import Act

from .tree import SYSFS_I2C, _read, bus_index

if TYPE_CHECKING:
    from nxs.host.package import HostPackage

#: Vendor trees end -nv or -nv-super; the suffix-less and kernel_ files beside them share the compatible.
_VENDOR_DTB = re.compile(r"^(?!kernel_).*-nv(-super)?\.dtb$")
#: The GMSL companion overlay's suffix, a file the package does not ship: a label naming one
#: drops it, since an NXS Hub port boots from its universal overlay alone.
RETIRED_OVERLAY_SUFFIX = "-gmsl-overlay.dtbo"
#: How the camera package names the carrier's camera I2C mux overlay, which
#: boots the camera connectors' buses.
MUX_OVERLAY_SUFFIX = "general-mux-ch-overlay.dtbo"
#: What a refusal to pick the base DTB offers: the operator names it.
FDT_ALTERNATIVE = "nxs compose --fdt <dtb>"
#: A carrier port's name in an overlay's file name, `-cam<N>-`.
_PORT_WORD = re.compile(r"[-_](cam\d+)-")
#: The kernel argument a written label's APPEND ends with, `aliensense_label=<label>`,
#: so /proc/cmdline names the label that booted.
LABEL_MARKER = "aliensense_label"


def label_overlays(text: str, label: str) -> List[str]:
    """The OVERLAYS a boot label carries, [] when the label is absent."""
    current = None
    for line in text.splitlines():
        if line.startswith("LABEL "):
            current = line.split(None, 1)[1].strip()
        elif current == label and line.strip().startswith("OVERLAYS"):
            rest = line.strip()[len("OVERLAYS"):].strip()
            return [o.strip() for o in rest.split(",") if o.strip()]
    return []


def label_fdt(text: str, label: Optional[str]) -> Optional[str]:
    """The FDT a boot label names, None when it names none or is absent."""
    current = None
    for line in text.splitlines():
        if line.startswith("LABEL "):
            current = line.split(None, 1)[1].strip()
        elif current == label and line.strip().startswith("FDT"):
            return line.strip()[len("FDT"):].strip() or None
    return None


def _labels(text: str) -> List[str]:
    """The labels the file carries, in its order."""
    return [line.split(None, 1)[1].strip() for line in text.splitlines() if line.startswith("LABEL ")]


def default_label(text: str) -> Optional[str]:
    for line in text.splitlines():
        if line.startswith("DEFAULT "):
            return line.split(None, 1)[1].strip()
    return None


def carried_overlays(text: str, label: str) -> List[str]:
    """The OVERLAYS an install under a label starts from: the label's own
    (installs accumulate before the reboot), else the DEFAULT label's."""
    current = label_overlays(text, label)
    default = default_label(text)
    if not current and default:
        current = label_overlays(text, default)
    return current


def template_label(text: str, label: str) -> Optional[str]:
    """The label `with_label` copies the kernel lines from: the DEFAULT one,
    else the first in the file."""
    default = default_label(text)
    labels = _labels(text)
    if default in labels:
        return default
    return labels[0] if labels else None


def dtb_compatible(path: Path) -> Optional[str]:
    """The first root compatible a DTB file declares; None when it reads none."""
    fdtget = shutil.which("fdtget")
    if fdtget is None:
        raise RuntimeError(
            "the boot entry names no FDT and picking this module's base DTB needs "
            "fdtget, which is not installed — sudo apt install device-tree-compiler")
    result = subprocess.run([fdtget, "-t", "s", str(path), "/", "compatible"],
                            capture_output=True, text=True)
    words = result.stdout.split() if result.returncode == 0 else []
    return words[0] if words else None


def fdtoverlay_result(base: str, overlay: str) -> Optional[str]:
    """What `fdtoverlay` says of applying `overlay` to `base`, as one line:
    the command, its exit status and its stderr; None where it is not
    installed."""
    tool = shutil.which("fdtoverlay")
    if tool is None:
        return None
    shown = f"fdtoverlay -i {base} -o {os.devnull} {overlay}"
    try:
        result = subprocess.run([tool, "-i", base, "-o", os.devnull, overlay],
                                capture_output=True, text=True)
    except OSError as exc:
        return f"{shown}: {exc.strerror or exc}"
    said = "; ".join(line.strip() for line in (result.stderr or "").splitlines() if line.strip())
    return f"{shown}: exit {result.returncode}" + (f", {said}" if said else "")


def blessed_dtb(dtb_dir: Path, base_dtb_dir: Path, compatible: Optional[str]) -> Path:
    """This module's base DTB: the one kernel_*.dtb, the one of several that
    declares the booted compatible, else the vendor tree declaring it; anything
    else refuses, never guesses."""
    found = sorted(Path(dtb_dir).glob("kernel_*.dtb"))
    if len(found) == 1:
        return found[0]
    if found:
        return _declaring(found, Path(dtb_dir), compatible)
    vendor = sorted(p for p in Path(base_dtb_dir).glob("*.dtb") if _VENDOR_DTB.match(p.name))
    if not vendor:
        raise RuntimeError(
            f"the boot entry names no FDT, {dtb_dir} holds no kernel_*.dtb and "
            f"{base_dtb_dir} no vendor base DTB (*-nv.dtb, *-nv-super.dtb), and overlays "
            f"apply only under an FDT line naming this module's DTB\n  - {FDT_ALTERNATIVE}")
    return _declaring(vendor, Path(base_dtb_dir), compatible)


def _declaring(candidates: List[Path], where: Path, compatible: Optional[str]) -> Path:
    """The one candidate whose first root compatible is the booted tree's."""
    names = ", ".join(p.name for p in candidates)
    if compatible is None:
        raise RuntimeError(
            f"the boot entry names no FDT and the booted tree's compatible is "
            f"unreadable, so none of {names} in {where} can be picked\n  - {FDT_ALTERNATIVE}")
    declaring = [p for p in candidates if dtb_compatible(p) == compatible]
    if len(declaring) == 1:
        return declaring[0]
    if not declaring:
        raise RuntimeError(
            f"the boot entry names no FDT and no base DTB in {where} declares "
            f"{compatible} ({names})\n  - {FDT_ALTERNATIVE}")
    names = ", ".join(p.name for p in declaring)
    raise RuntimeError(
        f"the boot entry names no FDT and several base DTBs in {where} declare "
        f"{compatible} ({names})\n  - {FDT_ALTERNATIVE}")


def with_label(text: str, label: str, overlays: List[str], select: bool,
               fdt: Optional[str] = None) -> str:
    """extlinux.conf with a LABEL carrying these OVERLAYS: replaced when present,
    appended otherwise (LINUX/INITRD/FDT/APPEND copied from the DEFAULT label,
    `fdt` named instead of the copied line when given, the APPEND ending with
    the label's marker in place of the copied one); DEFAULT moves only on
    request."""
    lines = text.splitlines()
    blocks: List[List[str]] = []
    head: List[str] = []
    current: Optional[List[str]] = None
    for line in lines:
        if line.startswith("LABEL "):
            current = [line]
            blocks.append(current)
        elif current is not None:
            current.append(line)
        else:
            head.append(line)
    default = default_label(text)
    if select:
        head = [f"DEFAULT {label}" if l.startswith("DEFAULT ") else l for l in head]
        if default is None:
            head.insert(0, f"DEFAULT {label}")
    template = next((b for b in blocks if b[0].split(None, 1)[1].strip() == default), None)
    if template is None and blocks:
        template = blocks[0]
    body: List[str] = [f"LABEL {label}",
                       f"      MENU LABEL {label} (nxs-generated camera overlays)"]
    copied = {}
    for line in (template or [])[1:]:
        key = line.strip().split(None, 1)[0] if line.strip() else ""
        if key in ("LINUX", "INITRD", "FDT", "APPEND"):
            copied[key] = line
    for key in ("LINUX", "INITRD", "FDT", "APPEND"):
        if key == "FDT" and fdt:
            body.append(f"      FDT {fdt}")
        elif key == "APPEND" and key in copied:
            line = copied[key]
            args = [a for a in line.split()[1:] if not a.startswith(f"{LABEL_MARKER}=")]
            body.append(f"{line[:len(line) - len(line.lstrip())]}APPEND "
                        + " ".join(args + [f"{LABEL_MARKER}={label}"]))
        elif key == "APPEND":
            # A template without one boots on the bootloader's arguments
            # alone; the marker rides them, so the command line names the label.
            body.append(f"      APPEND ${{cbootargs}} {LABEL_MARKER}={label}")
        elif key in copied:
            body.append(copied[key])
    body.append("      OVERLAYS " + ",".join(overlays))
    blocks = [b for b in blocks if b[0].split(None, 1)[1].strip() != label]
    blocks.append(body)
    out = list(head)
    if out and out[-1].strip():
        out.append("")
    for block in blocks:
        out.extend(l for l in block if l.strip() or l == "")
        if out and out[-1].strip():
            out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def mux_overlay(boot_dir: Path) -> Optional[str]:
    """The camera package's mux overlay, which boots the camera buses; None
    when the package put none there."""
    found = sorted(Path(boot_dir).glob(f"*{MUX_OVERLAY_SUFFIX}")) if Path(boot_dir).is_dir() else []
    return str(found[0]) if found else None


def with_companions(order: List[str], companions: Dict[str, str]) -> List[str]:
    """The label's overlays with the package's mux overlay first; one the
    list already carries stays where it is."""
    mux = companions.get("mux")
    if mux and Path(mux).name not in {Path(o).name for o in order}:
        order = [mux] + order
    return order


def overlay_port(entry: str) -> Optional[str]:
    """The carrier port a label entry is an overlay of, by the port's name in
    the file name (the generated `…universal-cam0-2lane-overlay.dtbo`); None
    for the mux overlay and any other."""
    found = _PORT_WORD.search(Path(entry).name)
    return found.group(1) if found else None


def undeclared_overlays(current: List[str], port: str,
                        declared: Optional[Collection[str]]) -> Dict[str, str]:
    """The label entries that are overlays of a port outside ``declared``,
    {entry: that port}; ``port``, the one being installed, counts as declared.
    None declares every port the label names."""
    if declared is None:
        return {}
    keep = {*declared, port}
    return {entry: owner for entry in current
            if (owner := overlay_port(entry)) is not None and owner not in keep}


def label_overlay_order(current: List[str], port: str, names: List[str], boot_dir: Path,
                        companions: Optional[Dict[str, str]] = None,
                        declared: Optional[Collection[str]] = None) -> List[str]:
    """The boot label's OVERLAYS with this port's overlays replaced in place by
    the newly compiled ones under ``boot_dir``, the overlays of a port outside
    ``declared`` left out (`undeclared_overlays`), a retired companion left
    out, and everything else kept in order. ``companions`` fills in the
    package's."""
    fresh = {n: str(boot_dir / n) for n in names}
    undeclared = undeclared_overlays(current, port, declared)
    out: List[str] = []
    slot = None
    for entry in current:
        name = Path(entry).name
        if entry in undeclared or name.endswith(RETIRED_OVERLAY_SUFFIX):
            continue
        if f"-{port}-" not in name:
            out.append(entry)
            continue
        if name in fresh:
            out.append(fresh.pop(name))
        slot = len(out)
    leftovers = list(fresh.values())
    if slot is None:
        out.extend(leftovers)
    else:
        out[slot:slot] = leftovers
    return with_companions(out, companions or {})


#: The machine's extlinux configuration, the boot directory the overlays install into, and the label the
#: loader writes.
EXTLINUX = "/boot/extlinux/extlinux.conf"
BOOT_DTBO_DIR = "/boot/camera-dtbos"
GENERATED_LABEL = "aliensense_gen"
#: The kernel's command line, whose label marker names the label that booted.
CMDLINE = "/proc/cmdline"
#: Where this module's kernel trees lie, and the vendor trees beside them.
BOOT_DTB_DIR, BASE_DTB_DIR = "/boot/dtb", "/boot"
#: Where the original extlinux.conf is kept, once, beside it.
BACKUP_SUFFIX = ".bak-nxs"
#: What the last line of an installed change asks.
REBOOT_TO_APPLY = "reboot to apply: sudo reboot"
#: The suffix of a port's overlay source among its boot files, and of the overlay the loader installs.
SOURCE_SUFFIX, DTBO_SUFFIX = ".dts", ".dtbo"


def loader(package: HostPackage) -> "Extlinux":
    """The Jetson's loader over `package`'s machine."""
    return Extlinux(package)


class Extlinux:
    """The extlinux loader: a port's overlays and the generated label, judged and installed as one act."""

    #: The generated label names the base tree it boots, which `nxs compose --fdt` names.
    NAMES_FDT = True

    def __init__(self, package: HostPackage) -> None:
        self._package = package

    def change(self, port: str, files: Mapping[str, bytes], declared) -> host_boot.Change:
        """The change that installs the overlay sources `files` compiled, the port `port`'s and those of other
        ports beside it, each port's in place of its own under the generated label, for the declared ports
        `declared` (None for every port the label names)."""
        text = self._text()
        dtbos = _compiled(files)
        current = carried_overlays(text, GENERATED_LABEL)
        order = self._order(current, dtbos, port, declared)
        kept = [entry for entry in order if entry in dtbos or self._stands(entry)]
        fdt, carried = self._fdt(text)
        wanted = {**dtbos, EXTLINUX: with_label(text, GENERATED_LABEL, kept, True, fdt).encode()}
        installed = {path: self._read(path) for path in wanted}
        changed = {path: data for path, data in wanted.items() if installed[path] != data}
        lines, dropped = (), ()
        if EXTLINUX in changed:
            dropped = tuple(_dropped(current, port, declared))
            lines = (*dropped, *_installed(changed, dtbos),
                     *self._label_lines(text, [entry for entry in order if entry not in kept], fdt, carried))
            changed.update(self._backup(text))
        elif changed:
            lines = tuple(_installed(changed, dtbos))
        act = Act(name=f"{self._package.name}-boot-{port}", files=changed, modes={}, commands=())

        return host_boot.Change(act=act, wanted=wanted, installed=installed, lines=lines, dropped=dropped)

    def _order(self, current: List[str], dtbos: Mapping[str, bytes], port: str, declared) -> List[str]:
        """The label's overlays `current` with each port's overlays of `dtbos` in place of its own: an overlay
        names its port, else it is `port`'s."""
        ported = {path: overlay_port(path) or port for path in dtbos}
        order = current
        for each in sorted(set(ported.values())):
            order = label_overlay_order(order, each, [Path(path).name for path, at in ported.items() if at == each],
                                        Path(BOOT_DTBO_DIR), self._companions(), declared)
        return order

    def entry(self, fdt: Optional[str]) -> host_boot.Change:
        """The host's own change of the generated label, outside any port's, made the DEFAULT with its overlays
        kept: the camera kernel package's mux overlay first where the machine boots no camera bus
        (`HostPackage.boots_no_camera_bus`), and the base device tree `fdt` (`nxs compose --fdt`) where it
        names another than the label's. Empty where neither holds. InfeasibleConfig where the label booted, by
        the marker on the kernel's command line, and the machine holds no camera bus, since another reboot
        boots the same, and where it boots no camera bus and the package's mux overlay stands nowhere."""
        text = self._text()
        own = label_fdt(text, GENERATED_LABEL)
        bare, mux = self._bare_mux(text, fdt, own)
        current = carried_overlays(text, GENERATED_LABEL)
        kept = [entry for entry in current if self._stands(entry)]
        wanted, named, carried = self._entry_wanted(text, fdt, own, kept, mux if bare else None)
        installed = {path: self._read(path) for path in wanted}
        changed = {path: data for path, data in wanted.items() if installed[path] != data}
        missing = [entry for entry in current if entry not in kept]
        lines = self._entry_lines(text, missing, bool(changed), bare, named, carried)
        changed.update(self._backup(text) if changed else {})
        act = Act(name=f"{self._package.name}-boot", files=changed, modes={}, commands=())

        return host_boot.Change(act=act, wanted=wanted, installed=installed, lines=lines)

    def _bare_mux(self, text: str, fdt: Optional[str], own: Optional[str]) -> tuple:
        """(whether the machine boots no camera bus, the camera package's mux overlay in the boot directory),
        refused where the generated label booted bare (`_refuse_bare_boot`) or the machine boots no camera bus
        and the mux overlay stands nowhere."""
        from nxs.finding import InfeasibleConfig
        from nxs.host import roles

        if fdt is None or fdt == own:
            self._refuse_bare_boot(text, own)
        bare = self._package.boots_no_camera_bus()
        mux = self._companions().get("mux")
        if bare and mux is None:
            raise InfeasibleConfig(f"no camera kernel package for {platform.release()}",
                                   alternatives=[roles.KERNEL_PACKAGE])
        return bare, mux

    def _entry_wanted(self, text: str, fdt: Optional[str], own: Optional[str], kept: List[str],
                      mux: Optional[str]) -> tuple:
        """(the extlinux.conf the host's own change wants, the FDT its label is written with, the FDT its
        template names): the generated label carrying `kept`, after the mux overlay `mux` where the machine
        boots no camera bus, and the base tree `fdt` where it names another than the label's own `own`; no
        file, and no FDT, where neither holds."""
        if mux is None and (fdt is None or fdt == own):
            return {}, None, None
        named, carried = (fdt, self._fdt(text)[1]) if fdt is not None else self._fdt(text)
        overlays = with_companions(kept, {"mux": mux}) if mux is not None else kept
        return {EXTLINUX: with_label(text, GENERATED_LABEL, overlays, True, named).encode()}, named, carried

    def _entry_lines(self, text: str, missing: List[str], changed: bool, bare: bool, named: Optional[str],
                     carried: Optional[str]) -> tuple:
        """What the host's own change says where it writes the label: the mux it installs where the machine
        boots no camera bus, else the FDT it names; nothing where it writes nothing."""
        if changed and bare:
            return (f"camera bus mux installed under {GENERATED_LABEL} (FDT {named or carried})",
                    *self._label_lines(text, missing, None, None)[:-1])
        if changed:
            return tuple(self._label_lines(text, missing, named, carried))
        return ()

    def state(self) -> Mapping[str, Any]:
        """The DEFAULT label and the overlays it carries, as the host page prints them, and each connector's
        booted lanes and modes, as the booted tree declares them (`booted_lanes`, `booted_modes`)."""
        text = self._text()
        entry = default_label(text)
        sysfs = str(self._package.on_machine(SYSFS_I2C))
        ports = {connector.name: {"lanes": booted_lanes(str(self._package.on_machine(connector.bus)), sysfs),
                                  "modes": booted_modes(str(self._package.on_machine(connector.bus)), sysfs)}
                 for connector in self._package.connectors()}

        return {"entry": entry, "overlays": label_overlays(text, entry) if entry else [], "ports": ports}

    def _text(self) -> str:
        found = self._read(EXTLINUX)
        return found.decode() if found is not None else ""

    def _read(self, path: str) -> Optional[bytes]:
        on_machine = self._package.on_machine(path)
        return on_machine.read_bytes() if on_machine.is_file() else None

    def _stands(self, path: Optional[str]) -> bool:
        """Whether the machine holds the file `path` names: a label names only files the launcher can read."""
        return path is not None and self._package.on_machine(path).is_file()

    def _refuse_bare_boot(self, text: str, own: Optional[str]) -> None:
        """Refuse where the generated label, the DEFAULT, booted with every file it names standing and the
        machine holds no camera bus: what `fdtoverlay` says of its first overlay on its FDT, and `--fdt`."""
        from nxs.finding import InfeasibleConfig

        overlays = label_overlays(text, GENERATED_LABEL)
        if (default_label(text) != GENERATED_LABEL or self._booted_label() != GENERATED_LABEL
                or not self._stands(own) or not all(self._stands(entry) for entry in overlays)
                or not self._package.boots_no_camera_bus()):
            return
        said = fdtoverlay_result(str(self._package.on_machine(own)),
                                 str(self._package.on_machine(overlays[0]))) if overlays else None
        raise InfeasibleConfig("\n".join([f"the boot entry {GENERATED_LABEL} booted without its overlays",
                                          *([said] if said else [])]), alternatives=[FDT_ALTERNATIVE])

    def _booted_label(self) -> Optional[str]:
        """The label the running kernel booted, by the marker its command line ends with; None for none."""
        cmdline = self._read(CMDLINE)
        named = [arg.split("=", 1)[1] for arg in (cmdline or b"").decode(errors="replace").split()
                 if arg.startswith(f"{LABEL_MARKER}=")]

        return named[-1] if named else None

    def _companions(self) -> Dict[str, str]:
        """The camera package's mux overlay in the boot directory, by the machine's path."""
        mux = mux_overlay(self._package.on_machine(BOOT_DTBO_DIR))
        return {"mux": f"{BOOT_DTBO_DIR}/{Path(mux).name}"} if mux else {}

    def _fdt(self, text: str) -> tuple:
        """(the FDT the label is written with, None to copy its template's; the FDT that template names): the
        label's own, else its template's, each where it stands, else this module's base tree (`blessed_dtb`).
        InfeasibleConfig where none qualifies or several do and the machine boots an extlinux.conf; a machine
        with none boots through no label, and its label names no FDT."""
        template = template_label(text, GENERATED_LABEL)
        own, carried = self._standing_fdts(text, template)
        if own is not None and template == GENERATED_LABEL:
            # The label copies its own FDT line as it stands, so a judgement of no change writes nothing.
            return None, own
        if own is not None or carried is not None:
            return own, carried

        return self._blessed_fdt(text)

    def _standing_fdts(self, text: str, template: Optional[str]) -> tuple:
        """(the FDT the generated label names, the FDT its template `template` names), each where it stands on
        the machine, else None."""
        own, copied = (found if self._stands(found) else None
                       for found in (label_fdt(text, GENERATED_LABEL), label_fdt(text, template)))

        return own, own if template == GENERATED_LABEL else copied

    def _blessed_fdt(self, text: str) -> tuple:
        """(this module's base tree, None) where no label's FDT stands (`blessed_dtb`): InfeasibleConfig where
        none qualifies or several do and the machine boots an extlinux.conf, (None, None) where it boots none."""
        from nxs.finding import InfeasibleConfig, parse_refusal

        root = self._package.on_machine("/")
        compatible = (self._read(f"/{COMPATIBLE}") or b"").split(b"\0")[0].decode(errors="replace") or None
        try:
            picked = blessed_dtb(root / BOOT_DTB_DIR.lstrip("/"), root / BASE_DTB_DIR.lstrip("/"), compatible)
        except RuntimeError as exc:
            if text:
                raise InfeasibleConfig(*parse_refusal(str(exc))) from None
            return None, None

        return f"/{picked.relative_to(root)}", None

    def _label_lines(self, text: str, missing: List[str], fdt: Optional[str], carried: Optional[str]) -> List[str]:
        """What the loader says once the label is written: each carried overlay it drops for want of a file,
        the FDT it names, and the label."""
        backup = EXTLINUX + BACKUP_SUFFIX
        lines = [f"dropped {gone} from {GENERATED_LABEL}: no such file (a label naming a missing overlay boots "
                 f"none)" for gone in missing]
        if fdt is not None:
            lines.append(f"FDT {fdt} named in {GENERATED_LABEL}: the boot entry it copies names "
                         + (carried if carried is not None else "no device tree, and overlays apply only under one"))
        kept = f"; original extlinux.conf at {backup}" if text or self._stands(backup) else ""

        return lines + [f"boot label {GENERATED_LABEL} (DEFAULT) written; {REBOOT_TO_APPLY}{kept}"]

    def _backup(self, text: str) -> Dict[str, bytes]:
        """The original extlinux.conf kept beside it, once."""
        backup = EXTLINUX + BACKUP_SUFFIX
        return {backup: text.encode()} if text and not self._stands(backup) else {}


def _compiled(files: Mapping[str, bytes]) -> Dict[str, bytes]:
    """Each overlay source of `files` compiled, by the machine's path it installs at in the boot directory."""
    return {f"{BOOT_DTBO_DIR}/{Path(name).stem}{DTBO_SUFFIX}": host_boot.compiled(name, source)
            for name, source in files.items() if name.endswith(SOURCE_SUFFIX)}


def _installed(changed: Mapping[str, bytes], dtbos: Mapping[str, bytes]) -> List[str]:
    """A line per overlay the change writes."""
    return [f"installed {path}" for path in changed if path in dtbos]


def _dropped(current: List[str], port: str, declared: Optional[Collection[str]]) -> List[str]:
    """A line per entry the label drops: a port outside `declared`, a retired GMSL companion."""
    undeclared = undeclared_overlays(current, port, declared)
    retired = [entry for entry in current if Path(entry).name.endswith(RETIRED_OVERLAY_SUFFIX)
               and entry not in undeclared]

    return ([f"dropped {entry} from {GENERATED_LABEL}: port {owner} is not declared"
             for entry, owner in undeclared.items()]
            + [f"dropped {entry} from {GENERATED_LABEL}: the package's GMSL overlay is retired" for entry in retired])


def booted_lanes(bus: str, sysfs_i2c: str = SYSFS_I2C) -> Optional[int]:
    """The lane count the booted overlay declares for the sensor behind
    ``bus``, or None when the device tree does not say (no such bus, no
    sensor node, not a Jetson)."""
    index = bus_index(bus)
    if index is None:
        return None
    node = os.path.join(sysfs_i2c, f"i2c-{index}", "of_node")
    try:
        children = sorted(os.listdir(node))
    except OSError:
        return None
    for child in children:
        path = os.path.join(node, child, "mode0", "num_lanes")
        try:
            with open(path, "rb") as fh:
                return int(fh.read().rstrip(b"\0").decode() or 0)
        except (OSError, ValueError):
            continue
    return None


def booted_modes(bus: str, sysfs_i2c: str = SYSFS_I2C) -> list:
    """The capture modes the booted tree offers on a port's bus, one dict per
    ``modeN`` (index, pool, width, height, bit_depth, lanes, vc, max_fps,
    default_fps, max_exp_us, and pclk_khz: the pixel clock the mode states
    for the receiver, its `serdes_pix_clk_hz` in kHz, 0 where it names none
    and the receiver times the stream's own lanes). Empty when the tree is
    silent."""
    index = bus_index(bus)
    if index is None:
        return []
    node = os.path.join(sysfs_i2c, f"i2c-{index}", "of_node")
    try:
        children = sorted(os.listdir(node))
    except OSError:
        return []
    modes = []
    for child in children:
        cdir = os.path.join(node, child)
        try:
            names = [n for n in os.listdir(cdir) if re.fullmatch(r"mode\d+", n)]
        except OSError:
            continue
        for name in sorted(names, key=lambda n: int(n[4:])):
            mdir = os.path.join(cdir, name)

            def prop(key: str, default: str = "") -> str:
                value = _read(os.path.join(mdir, key))
                return value.strip() if value else default

            factor = int(prop("framerate_factor", "1") or 1) or 1
            modes.append({
                "index": int(name[4:]),
                "pool": [c for c in prop("aliensense_sensors_pool").split(";") if c],
                "width": int(prop("active_w", "0") or 0),
                "height": int(prop("active_h", "0") or 0),
                "bit_depth": int(prop("csi_pixel_bit_depth", "0") or 0),
                "lanes": int(prop("num_lanes", "0") or 0),
                "vc": int(prop("vc_id", "0") or 0),
                "max_fps": int(prop("max_framerate", "0") or 0) / factor,
                "default_fps": int(prop("default_framerate", "0") or 0) / factor,
                "max_exp_us": int(prop("max_exp_time", "0") or 0),
                "pclk_khz": int(prop("serdes_pix_clk_hz", "0") or 0) // 1000,
            })
    return modes
