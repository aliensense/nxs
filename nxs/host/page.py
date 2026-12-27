# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The host page `nxs describe host` prints: its rows, and the same as a document. A node built on the host
states its own row and document (`nodes_of`), and the page names no node."""

from __future__ import annotations

import platform
import shutil
from typing import TYPE_CHECKING, Any, Mapping, NamedTuple, Sequence

from nxs.personality import _libnxs_device

if TYPE_CHECKING:
    from nxs.host.boot import Loader
    from nxs.host.package import HostPackage


#: The nodes `nxs install` builds on the host, in the page's order (`nxs.install.programs.LEADING`).
BUILT = ("ros2", "gstreamer")


class Node(NamedTuple):
    """A node built on the host as the page shows it: its name, the text of its row, and its document."""

    name: str
    text: str
    document: Mapping[str, Any]


def nodes_of(package: HostPackage) -> tuple[Node, ...]:
    """Each node `nxs install` builds on the host (`BUILT`) as its package states it (`on_host`), and as not installed
    where its package is not in the tool's environment. None on a host that names no frame library: no node is built
    there."""
    if package.frames() is None:
        return ()

    return tuple(node for node in map(_node, BUILT) if node is not None)


def _node(name: str) -> Node | None:
    """The node `name` as the object its package registers states it, a block of the kernel's or not; None where it
    states none. A package that does not load is not installed for the host, and its row says why."""
    from nxs import packages

    entry = packages.entry(name)
    if entry is None:
        return Node(name, "not installed", {"installed": False})
    held = packages.loaded(entry)

    return held.on_host() if held is not None else Node(name, "its package does not load", {"installed": False})


def rows(package: HostPackage, nodes: Sequence[Node] = (), loader: Loader | None = None) -> list[tuple[str, str]]:
    """The page's rows of `package`, each a label and its text: the host, each of `nodes` in order, the boot
    entry `loader`'s state names where one is given, then the libraries the tool runs. A boot overlay is a
    row with no label, under the entry's row."""
    found = [("host", f"{_host(package)}, {_stack(package)}" + ("" if _dtc() else " (dtc not installed)"))]
    found += [(node.name, node.text) for node in nodes]
    boot = _boot(loader)
    if boot["boot_label"]:
        found += [("boot label", boot["boot_label"]), *(("", overlay) for overlay in boot["boot_overlays"])]
    return found + [(name, path or "not installed") for name, path in _libnxs_device.libraries().items()]


def text(page_rows: Sequence[tuple[str, str]]) -> str:
    """`page_rows` as the page prints them, a line each: `<label>: <text>`, a row with no label indented."""
    return "".join(f"{label}: {row}\n" if label else f"  {row}\n" for label, row in page_rows)


def document(package: HostPackage, nodes: Sequence[Node] = (), loader: Loader | None = None) -> dict:
    """The page of `package` as a document: the host, its type and stack, whether `dtc` is found, the
    libraries, each of `nodes`' documents under its name, and the boot entry `loader`'s state names."""
    found = {"host": _host(package), "type": package.name, "stack": _stack(package), "dtc": _dtc(),
             "libraries": _libnxs_device.libraries()}
    return found | {node.name: dict(node.document) for node in nodes} | _boot(loader)


def _host(package: HostPackage) -> str:
    """The host's type, with the machine's model where the package states one."""
    model = package.model()
    return f"{package.name} ({model})" if model else package.name


def _stack(package: HostPackage) -> str:
    """The stack the host runs, `<stack>-<release>`, else the kernel's release where either does not read."""
    word, release = package.stack(), package.release()
    return f"{word}-{release}" if word and release else f"linux-{platform.release()}"


def _dtc() -> bool:
    return shutil.which("dtc") is not None


def _boot(loader: Loader | None) -> dict:
    """The boot entry and its overlays as `loader`'s state names them, none without a loader."""
    state = loader.state() if loader is not None else {}
    return {"boot_label": state.get("entry"), "boot_overlays": list(state.get("overlays") or ())}
