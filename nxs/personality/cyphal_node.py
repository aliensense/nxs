# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A Cyphal node as the tool reads it from the node itself: the identity
`GetInfo` serves and every register with its value and its flags. The
reading is cached in the state store under the node's unique ID, so
`nxs describe`, its declaration check and a dry run describe the node with no
bus. What the reading means, its ports, its rows and its outputs, is
`nxs.personality.description_cyphal.describe`'s to say."""

from __future__ import annotations

import contextlib
import dataclasses
import os
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

import yaml

from nxs.personality._libnxs_cyphal import NodeInfo, Register, RegisterValue

#: The name an NXS pod's `GetInfo` serves: a node of it is a pod, whose own protocol the pod
#: client speaks.
POD_NAME = "com.aliensense.nxs"
#: Where the readings live under the state store.
CACHE_DIR = "cyphal-nodes"
#: How long a discovery listens for heartbeats: a node beats at least once a second.
LISTEN_MS = 1500


@dataclasses.dataclass(frozen=True)
class CyphalNode:
    """One node's reading: the name, the unique ID and the software version
    its `GetInfo` serves, the transport it answered on (`cyphal-can`,
    `cyphal-serial`), and each register by name in the order the node lists
    them."""

    name: str
    unique_id: bytes
    software: Tuple[int, int]
    transport: str
    registers: Tuple[Tuple[str, Register], ...] = ()

    @property
    def serial(self) -> str:
        """The unique ID as the hex digits a declaration pins."""
        return self.unique_id.hex()

    def register(self, name: str) -> Optional[Register]:
        """Register `name`, None for one the node does not list."""
        return next((register for found, register in self.registers if found == name), None)


def read(link, node_id: int, transport: str) -> CyphalNode:
    """The reading of the node at `node_id` on an open `CyphalLink`: its
    identity, then every register it lists, each read once. TimeoutError
    where the node stops answering."""
    info = link.get_info(node_id)
    registers = tuple((name, link.access(node_id, name)) for name in link.register_names(node_id))
    return CyphalNode(name=info.name, unique_id=info.unique_id, software=info.software,
                      transport=transport, registers=registers)


def heard(link, window_ms: int = LISTEN_MS) -> List[Tuple[int, NodeInfo]]:
    """Every node whose heartbeat arrives within `window_ms`, with the
    identity its `GetInfo` serves, lowest node-ID first; a node that beats
    and answers no `GetInfo` is left out."""
    out = []
    for beat in link.listen(window_ms):
        try:
            out.append((beat.node_id, link.get_info(beat.node_id)))
        except TimeoutError:
            continue
    return out


# ── the cache ────────────────────────────────────────────────────────────

#: The readings a run holds beside the kept ones (`held`), by serial.
_HELD: Dict[str, CyphalNode] = {}
#: The kept readings' names, by the directory they were read from: its modification time then, and
#: each reading's name with its serial, newest first. A reading written or removed moves the time.
_NAMES: Dict[Path, Tuple[int, Tuple[Tuple[str, str], ...]]] = {}


@contextlib.contextmanager
def held(nodes: Iterable[CyphalNode]) -> Iterator[None]:
    """The readings `nodes` found as kept while the block runs, none of them
    written: a dry run's, which keeps no file."""
    saved = dict(_HELD)
    _HELD.update({node.serial: node for node in nodes})
    try:
        yield
    finally:
        _HELD.clear()
        _HELD.update(saved)


def cache_path(serial: str) -> Path:
    """`<state store>/cyphal-nodes/<serial>.yaml`."""
    return _cache_dir() / f"{_plain_serial(serial)}.yaml"


def cache(node: CyphalNode) -> Path:
    """Keep the reading under its unique ID; the file written."""
    from nxs import store
    from nxs.suite.write import TextDumper

    record = {"name": node.name, "unique_id": node.serial, "software": list(node.software),
              "transport": node.transport,
              "registers": [_register_record(name, register) for name, register in node.registers]}
    store.state_dir()  # Made with the rights of a store.
    store.ensure_dir(_cache_dir())
    path = cache_path(node.serial)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(yaml.dump(record, Dumper=TextDumper, sort_keys=False, allow_unicode=True),
                   encoding="utf-8")
    os.replace(tmp, path)
    return path


def cached(serial: str) -> Optional[CyphalNode]:
    """The reading held or kept under `serial`, None where none is or the
    file does not read."""
    if _plain_serial(serial) in _HELD:
        return _HELD[_plain_serial(serial)]
    return _kept(cache_path(serial))


def _kept(path: Path) -> Optional[CyphalNode]:
    """The reading kept in the file `path`, None where it does not read."""
    from nxs import store

    try:
        return _from_record(store.load_yaml(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError):
        return None


def cached_of_type(name: str, serial: Optional[str] = None) -> Optional[CyphalNode]:
    """The reading of a node whose `GetInfo` names `name`: the one kept under
    `serial` where it is of that name, else the newest of that name; None
    where none is kept."""
    if serial:
        found = cached(serial)
        if found is not None and found.name == name:
            return found
    found = next((node for node in _HELD.values() if node.name == name), None)
    if found is not None:
        return found
    for kept in _kept_serials(name):
        found = cached(kept)
        if found is not None and found.name == name:
            return found
    return None


def _kept_serials(name: str) -> List[str]:
    """The serials of the kept readings whose node serves `name`, newest first."""
    return [serial for kept, serial in _kept_names(_cache_dir()) if kept == name]


def _kept_names(directory: Path) -> Tuple[Tuple[str, str], ...]:
    """The name each kept reading serves, with its serial, newest first:
    read from the files once, and again once a reading written or removed
    moves the directory's modification time. A held reading never enters it."""
    try:
        stamp = directory.stat().st_mtime_ns
    except OSError:
        return ()
    held = _NAMES.get(directory)
    if held is None or held[0] != stamp:
        paths = sorted(directory.glob("*.yaml"), key=lambda p: p.stat().st_mtime, reverse=True)
        named = ((_kept(path), path.stem) for path in paths)
        held = (stamp, tuple((node.name, serial) for node, serial in named if node is not None))
        _NAMES.clear()
        _NAMES[directory] = held
    return held[1]


def _cache_dir() -> Path:
    """Where the readings live; reading it makes no directory."""
    from nxs import store

    return store.place() / CACHE_DIR


def _plain_serial(serial: str) -> str:
    return str(serial).replace(":", "").replace("-", "").strip().lower()


def _register_record(name: str, register: Register) -> dict:
    value = register.value
    if value.type == "unstructured":
        elements = bytes(value.elements).hex()
    elif value.type == "string":
        elements = str(value.elements)
    else:
        elements = list(value.elements)
    return {"name": name, "type": value.type, "value": elements, "mutable": register.mutable,
            "persistent": register.persistent}


def _from_record(record) -> CyphalNode:
    registers = []
    for entry in record.get("registers") or []:
        kind = str(entry["type"])
        raw = entry.get("value")
        if kind == "unstructured":
            elements = bytes.fromhex(str(raw or ""))
        elif kind == "string":
            elements = str(raw or "")
        elif kind == "bit":
            elements = tuple(bool(v) for v in raw or ())
        elif kind.startswith("real"):
            elements = tuple(float(v) for v in raw or ())
        else:
            elements = tuple(int(v) for v in raw or ())
        registers.append((str(entry["name"]),
                          Register(RegisterValue(kind, elements), bool(entry.get("mutable")),
                                   bool(entry.get("persistent")))))
    major, minor = (list(record.get("software") or []) + [0, 0])[:2]
    return CyphalNode(name=str(record["name"]), unique_id=bytes.fromhex(str(record["unique_id"])),
                      software=(int(major), int(minor)), transport=str(record.get("transport") or ""),
                      registers=tuple(registers))


__all__ = ["CACHE_DIR", "CyphalNode", "LISTEN_MS", "POD_NAME", "cache", "cache_path", "cached",
           "cached_of_type", "heard", "held", "read"]
