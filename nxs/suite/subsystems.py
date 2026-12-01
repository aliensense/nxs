# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A subsystem: a node type whose package holds a body instead of a block.
Its package is a node package whose entry point names a module alone, and
`subsystem.yaml` sits beside that module. The body names inner nodes and
their connections as a declaration writes them, the ports the subsystem
shows outward, each mapped to one inner end, and the parameters it shows
outward, each mapped to one inner row. A subsystem owns nothing.

The declaration's loader replaces each subsystem line with its body before
anything else reads the graph (`expand`): an inner node is named
`<line>-<inner>`, an end that names an outward port names its inner end, the
body's connections join the document's and a parameter of the line sets the
inner row it maps to. The graph keeps each expanded line as a box (`Box`)."""

from __future__ import annotations

import dataclasses
import importlib.util
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import yaml

from nxs import packages
from nxs._generated_constants import NxsMap
from nxs.suite.schema_base import DeclarationError, _require_keys

#: The file beside a subsystem package's module.
FILE = "subsystem.yaml"
#: The keys of the file, and the keys of a body's node.
KEYS, NODE_KEYS = {"nxs", "type", "summary", "nodes", "connections", "ports", "parameters"}, {"type", "parameters"}
#: What joins a line's name and an inner node's.
SEPARATOR = "-"
#: The characters a node's name holds: a block's name in a graph image, less its NUL.
NAME_MAX = NxsMap.BLOCK_NAME_LEN - 1


@dataclasses.dataclass(frozen=True)
class Subsystem:
    """A subsystem as its file states it: its type, its summary, its inner
    nodes by name (each its `type` and its `parameters`), its connections
    as a declaration writes them, each outward port by the inner end it
    shows (`node.port`), and each outward parameter by the inner row it
    sets (`node.row`)."""

    type: str
    summary: str
    nodes: Mapping[str, Mapping[str, Any]]
    connections: Mapping[str, Tuple[str, ...]]
    ports: Mapping[str, str]
    parameters: Mapping[str, str]


@dataclasses.dataclass(frozen=True)
class Box:
    """A subsystem line of a declaration as its expansion left it: its name, its type, its inner nodes'
    expanded names and each outward port by the expanded inner end it shows."""

    name: str
    type: str
    nodes: Tuple[str, ...]
    ports: Mapping[str, str]


def installed() -> Dict[str, Subsystem]:
    """Every installed subsystem by its type: each entry point that names a module alone with `FILE`
    beside it (`read`). DeclarationError for a file its schema refuses."""
    found = {}
    for ep in packages.entry_points():
        path = _beside(ep)
        if path is not None:
            found[ep.name] = read(path, ep.name)

    return found


def find(node_type: str) -> Optional[Subsystem]:
    """The installed subsystem of the type `node_type`, None where no entry point names a module of that
    type with `FILE` beside it and for a type two packages offer, which its description refuses.
    DeclarationError for a file its schema refuses."""
    try:
        ep = packages.entry(node_type)
    except packages.Clash:
        return None
    path = _beside(ep) if ep is not None else None

    return read(path, node_type) if path is not None else None


def read(path: Path, node_type: str) -> Subsystem:
    """The subsystem of the type `node_type` its file `path` states. DeclarationError naming the field for a
    file that does not read, a key off the schema and a field of the wrong shape."""
    try:
        doc = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise DeclarationError(f"{path}: not a subsystem file ({exc})") from None
    _require_keys(doc, KEYS, str(path))
    if doc.get("type") != node_type:
        raise DeclarationError(f"{path}.type: {doc.get('type')!r} is not {node_type!r}, the type its entry "
                               f"point names", [f"type: {node_type}"])
    for key in ("nxs", "summary"):
        _text(doc.get(key), f"{path}.{key}")
    nodes = _nodes(doc.get("nodes"), f"{path}.nodes")

    return Subsystem(type=node_type, summary=doc["summary"], nodes=nodes,
                     connections=_connections(doc.get("connections") or {}, f"{path}.connections"),
                     ports=_inner(doc.get("ports") or {}, nodes, f"{path}.ports"),
                     parameters=_inner(doc.get("parameters") or {}, nodes, f"{path}.parameters"))


def _beside(ep: Any) -> Optional[Path]:
    """`FILE` beside the module an entry point names alone, None for one that names an object in it or a
    module with no such file."""
    if ep.attr:
        return None
    spec = importlib.util.find_spec(ep.module)
    origin = Path(spec.origin) if spec is not None and spec.origin else None
    path = origin.parent / FILE if origin is not None else None

    return path if path is not None and path.is_file() else None


def _text(value: Any, where: str) -> str:
    """`value` where it is a text that is not blank. DeclarationError naming `where` else."""
    if not isinstance(value, str) or not value.strip():
        raise DeclarationError(f"{where}: a text, got {value!r}")

    return value


def _nodes(raw: Any, where: str) -> Dict[str, Mapping[str, Any]]:
    """The body's nodes, each a mapping of a type and its parameters. DeclarationError for a body of none and
    a node of another shape."""
    if not isinstance(raw, dict) or not raw:
        raise DeclarationError(f"{where}: a subsystem names its inner nodes, got {raw!r}")
    for name, spec in raw.items():
        _require_keys(spec, NODE_KEYS, f"{where}.{name}")
        _text(spec.get("type"), f"{where}.{name}.type")
        if not isinstance(spec.get("parameters") or {}, dict):
            raise DeclarationError(f"{where}.{name}.parameters: a mapping of rows, got {spec['parameters']!r}")

    return {name: {"type": spec["type"], "parameters": dict(spec.get("parameters") or {})}
            for name, spec in raw.items()}


def _connections(raw: Any, where: str) -> Dict[str, Tuple[str, ...]]:
    """The body's connections, each source end to the ends it feeds. DeclarationError for another shape."""
    if not isinstance(raw, dict):
        raise DeclarationError(f"{where}: a mapping of a source to the ends it feeds, got {raw!r}")
    for source, targets in raw.items():
        if not isinstance(targets, list) or not all(isinstance(target, str) for target in targets):
            raise DeclarationError(f"{where}.{source}: a list of the ends it feeds, got {targets!r}")

    return {source: tuple(targets) for source, targets in raw.items()}


def _inner(raw: Any, nodes: Mapping[str, Any], where: str) -> Dict[str, str]:
    """Each outward name by the inner end it maps to, `<node>.<name>` of a node of the body. DeclarationError
    naming the outward name for any other."""
    if not isinstance(raw, dict):
        raise DeclarationError(f"{where}: a mapping of an outward name to an inner one, got {raw!r}")
    for outward, inner in raw.items():
        node, dot, name = inner.partition(".") if isinstance(inner, str) else ("", "", "")
        if not dot or not name or node not in nodes:
            raise DeclarationError(f"{where}.{outward}: {inner!r} names no end of an inner node",
                                   [f"{where}.{outward}: <one of {', '.join(nodes)}>.<name>"])

    return dict(raw)


def named(doc: Any) -> Dict[str, Subsystem]:
    """The installed subsystems of the types the declaration `doc` names, and of the types their bodies
    name (`find`), by type."""
    found: Dict[str, Subsystem] = {}
    for node_type in _types(doc):
        held = find(node_type)
        if held is not None:
            found[node_type] = held
            found.update((t, inner) for t in _types({"nodes": held.nodes}) if (inner := find(t)) is not None)

    return found


def expand(doc: Any, known: Mapping[str, Subsystem], where: str = "suite.yaml") -> Any:
    """The declaration `doc` with each subsystem line (a node of a type in `known`) replaced by its body, the
    document itself where it has none. DeclarationError, in one line, for a line that does not expand: a
    subsystem in a body, an expanded name past `NAME_MAX`, two nodes of one name, a port or a parameter
    the subsystem does not show."""
    lines = _lines(doc, known)
    if not lines:
        return doc
    nodes = _expanded_nodes(doc, lines, known, where)

    return {**doc, "nodes": nodes, "connections": _expanded_connections(doc, lines, where)}


def _expanded_nodes(doc: Any, lines: Mapping[str, Subsystem], known: Mapping[str, Subsystem],
                    where: str) -> Dict[str, Any]:
    """The nodes of `doc` with each subsystem line of `lines` replaced by its body's. DeclarationError for two
    nodes of one name."""
    nodes: Dict[str, Any] = {}
    origins: Dict[str, str] = {}
    for name, spec in doc["nodes"].items():
        found = _body(name, spec, lines[name], known, where) if name in lines else {name: (spec, f"the node {name}")}
        for joined, (inner, origin) in found.items():
            if joined in origins:
                raise DeclarationError(f"{where}.nodes.{name}: {origins[joined]} and {origin} are both named {joined}")
            origins[joined] = origin
            nodes[joined] = inner

    return nodes


def _expanded_connections(doc: Any, lines: Mapping[str, Subsystem], where: str) -> Dict[str, List[str]]:
    """The connections of `doc`, each end at a subsystem line moved to the inner end it shows, then each
    connection of every line's body."""
    connections: Dict[str, List[str]] = {}
    for key, targets in (doc.get("connections") or {}).items():
        at = f"{where}.connections.{key}"
        _join(connections, _end(key, lines, at), [_end(t, lines, at) for t in targets]
              if isinstance(targets, list) else targets)
    for name, held in lines.items():
        for key, targets in held.connections.items():
            _join(connections, _joined(name, key), [_joined(name, target) for target in targets])

    return connections


def boxes(doc: Any, known: Mapping[str, Subsystem]) -> Tuple[Box, ...]:
    """Each subsystem line of the declaration `doc` as a box, in the declaration's order."""
    return tuple(Box(name, held.type, tuple(_joined(name, inner) for inner in held.nodes),
                     {port: _joined(name, end) for port, end in held.ports.items()})
                 for name, held in _lines(doc, known).items())


def _types(doc: Any) -> List[str]:
    """The type of each node of `doc` that writes one, in its order."""
    nodes = doc.get("nodes") if isinstance(doc, dict) else None

    return [spec["type"] for spec in (nodes.values() if isinstance(nodes, dict) else ())
            if isinstance(spec, dict) and isinstance(spec.get("type"), str)]


def _lines(doc: Any, known: Mapping[str, Subsystem]) -> Dict[str, Subsystem]:
    """Each subsystem line of `doc` by its name, its subsystem."""
    nodes = doc.get("nodes") if isinstance(doc, dict) else None

    return {name: known[spec["type"]] for name, spec in (nodes.items() if isinstance(nodes, dict) else ())
            if isinstance(spec, dict) and spec.get("type") in known}


def _joined(line: str, inner: str) -> str:
    """The expanded name of the inner node or end `inner` of the line `line`."""
    return f"{line}{SEPARATOR}{inner}"


def _body(name: str, spec: Mapping[str, Any], held: Subsystem, known: Mapping[str, Subsystem],
          where: str) -> Dict[str, Tuple[Dict[str, Any], str]]:
    """The inner nodes of the line `name` by their expanded names, each with its origin's words: the body's
    parameters, then each the line sets (`_set`)."""
    at = f"{where}.nodes.{name}"
    _require_keys(spec, NODE_KEYS, at)
    nested = next(((inner, node["type"]) for inner, node in held.nodes.items() if node["type"] in known), None)
    if nested is not None:
        raise DeclarationError(f"{at}: {_a(held.type)} holds {nested[0]}, {_a(nested[1])}, and a subsystem's body "
                               f"holds plain nodes")
    found = {}
    for inner, node in held.nodes.items():
        joined = _joined(name, inner)
        if len(joined) > NAME_MAX:
            raise DeclarationError(f"{at}: its {inner} expands to {joined}, {len(joined)} characters, and a node's "
                                   f"name holds {NAME_MAX}")
        found[joined] = ({"type": node["type"], "parameters": dict(node["parameters"])},
                         f"the line {name}'s {inner}")
    for key, value in _parameters(spec, at).items():
        _set(found, name, held, key, value, at)

    return found


def _parameters(spec: Mapping[str, Any], at: str) -> Mapping[str, Any]:
    """The parameters the line `spec` writes. DeclarationError for a value that is no mapping."""
    written = spec.get("parameters") or {}
    if not isinstance(written, dict):
        raise DeclarationError(f"{at}.parameters: a mapping of the parameters the subsystem shows, got {written!r}")

    return written


def _set(found: Mapping[str, Tuple[Dict[str, Any], str]], name: str, held: Subsystem, key: str, value: Any,
         at: str) -> None:
    """The inner row the outward parameter `key` maps to, set to `value`. DeclarationError, naming the
    parameters the subsystem shows, for a key off its list."""
    if key not in held.parameters:
        raise DeclarationError(f"{at}.parameters.{key}: {_a(held.type)} {_shows('parameters', held.parameters)}")
    inner, _dot, row = held.parameters[key].partition(".")
    found[_joined(name, inner)][0]["parameters"][row] = value


def _end(text: Any, lines: Mapping[str, Subsystem], at: str) -> Any:
    """The end `text` with an outward port of a line as the expanded inner end it shows; any other as
    written. DeclarationError, naming the line's type and the ports it shows, for a port off its list and
    for an end that names a node of a line's body by its expanded name."""
    node, _dot, port = text.partition(".") if isinstance(text, str) else ("", "", "")
    held = lines.get(node)
    if held is None:
        for line, around in lines.items():
            if any(node == _joined(line, inner) for inner in around.nodes):
                raise DeclarationError(f"{at}: {text}: {node} is inside {line}, and {_a(around.type)} "
                                       f"{_shows('ports', around.ports)}")

        return text
    if port not in held.ports:
        raise DeclarationError(f"{at}: {text}: {_a(held.type)} {_shows('ports', held.ports)}")

    return _joined(node, held.ports[port])


def _join(connections: Dict[str, Any], key: str, targets: Any) -> None:
    """`targets` under the source `key`: beside the ends another line wrote under it, which an outward port
    that feeds an inner line and the document's both write."""
    if key in connections and isinstance(targets, list) and isinstance(connections[key], list):
        connections[key] += [target for target in targets if target not in connections[key]]
        return
    connections[key] = targets


def _a(node_type: str) -> str:
    """`node_type` with its article."""
    return f"{'an' if node_type[:1].lower() in 'aeiou' else 'a'} {node_type}"


def _shows(what: str, names: Iterable[str]) -> str:
    """What a subsystem shows of `what`: `names` joined by commas, `and` before the last, or no `what` at all."""
    listed = list(names)
    if not listed:
        return f"shows no {what}"

    return f"shows the {what} {listed[0] if len(listed) == 1 else ', '.join(listed[:-1]) + ' and ' + listed[-1]}"


__all__ = ["FILE", "Box", "NAME_MAX", "SEPARATOR", "Subsystem", "boxes", "expand", "find", "installed", "named",
           "read"]
