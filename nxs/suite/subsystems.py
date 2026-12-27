# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A subsystem: a node type whose package holds a drawing instead of a block.
Its package is a node package whose entry point names a module alone, and
its image `<type>.nxs` sits beside that module: a SCHEDULE image with an
empty program, its IDENTITY naming the type and its DRAWING record the
drawing (`build`). The drawing names inner nodes and their connections as a
declaration writes them, the ports the subsystem shows outward, each mapped
to one inner end, and the parameters it shows outward, each mapped to one
inner row. An author writes it as `subsystem.yaml` beside the module, which
the wheel build turns into the image; a package that holds the source alone,
a checkout's, is built in memory as the wheel build does. Every subsystem
is read from its image by one path (`_held`). A subsystem owns nothing.

The declaration's loader replaces each subsystem line with its body before
anything else reads the graph (`expand`): an inner node is named
`<line>-<inner>`, an end that names an outward port names its inner end, the
body's connections join the document's and a parameter of the line sets the
inner row it maps to. The graph keeps each expanded line as a box (`Box`)."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import yaml
from nxs.store import load_yaml

from nxs import packages
from nxs._generated_constants import NxsMap
from nxs.image import NAME_CHARS_MAX, ExecutionModel, TrailerRecord
from nxs.image_model import SUBSYSTEM, CompiledDriver, CompileError, kind
from nxs.image_program import dump, load
from nxs.records.fields import RecordError
from nxs.records.identity import IdentityHead, encode_identity_head, own_identity
from nxs.suite.schema_base import DeclarationError, _require_keys

#: The source an author writes beside a subsystem package's module.
FILE = "subsystem.yaml"
#: The keys of the drawing, the keys the source adds to it, and the keys of a body's node.
DRAWING_KEYS = ("summary", "nodes", "connections", "ports", "parameters")
KEYS, NODE_KEYS = {"nxs", "type", *DRAWING_KEYS}, {"type", "parameters"}
#: What joins a line's name and an inner node's.
SEPARATOR = "-"
#: The characters a node's name holds: a block's name in a graph image, less its NUL.
NAME_MAX = NxsMap.BLOCK_NAME_LEN - 1


@dataclasses.dataclass(frozen=True)
class Subsystem:
    """A subsystem as its drawing states it: its type, its summary, its inner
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
    """Every installed subsystem by its type: each entry point that names a module alone with the type's image
    or its source beside it (`find`). DeclarationError for an image or a source its schema refuses."""
    found = {}
    for ep in packages.entry_points():
        held = _held(ep)
        if held is not None:
            found[ep.name] = held

    return found


def find(node_type: str) -> Optional[Subsystem]:
    """The installed subsystem of the type `node_type`, read from its image `<type>.nxs` beside the module its
    entry point names alone, else from the image built in memory from `FILE` there. None where no entry
    point names such a module, where the image there is no subsystem's, and for a type two packages offer,
    which its description refuses. DeclarationError for an image or a source its schema refuses."""
    try:
        ep = packages.entry(node_type)
    except packages.Clash:
        return None

    return _held(ep) if ep is not None else None


def image_file(node_type: str) -> str:
    """The file name of the image of the subsystem of the type `node_type`."""
    return f"{node_type}{packages.IMAGE_SUFFIX}"


def build(path: Path, node_type: str) -> bytes:
    """The image of the subsystem of the type `node_type` its source `path` states (`read`): a SCHEDULE image
    with an empty program named by the type's model, its IDENTITY naming the type and its DRAWING record
    the drawing as compact ASCII JSON, its keys in the order of `DRAWING_KEYS` and each map in the source's
    order. DeclarationError naming `path` for a source its schema refuses, a value JSON does not keep as
    written and a type the image cannot name."""
    text = _json(_drawing(read(path, node_type)), path)
    named = IdentityHead(compatible=node_type)
    if len(named.name) > NAME_CHARS_MAX:
        raise DeclarationError(f"{path}.type: {node_type} names the model {named.name}, {len(named.name)} "
                               f"characters, and an image's name field holds {NAME_CHARS_MAX}")
    try:
        return dump(CompiledDriver(bytecode=b"", sample_size=0, name=named.name, model=ExecutionModel.SCHEDULE,
                                   trailer=[(TrailerRecord.IDENTITY, encode_identity_head(named, str(path))),
                                            (TrailerRecord.DRAWING, text.encode("ascii"))]))
    except (CompileError, RecordError) as exc:
        raise DeclarationError(f"{path}: {exc}") from None


def read(path: Path, node_type: str) -> Subsystem:
    """The subsystem of the type `node_type` its source `path` states: the build's one reader of `FILE`.
    DeclarationError naming the field for a file that does not read, a key off the schema and a field of
    the wrong shape."""
    try:
        doc = load_yaml(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise DeclarationError(f"{path}: not a subsystem file ({exc})") from None
    _require_keys(doc, KEYS, str(path))
    if doc.get("type") != node_type:
        raise DeclarationError(f"{path}.type: {doc.get('type')!r} is not {node_type!r}, the type its entry "
                               f"point names", [f"type: {node_type}"])
    _text(doc.get("nxs"), f"{path}.nxs")

    return _stated(doc, node_type, str(path))


def _stated(doc: Mapping[str, Any], node_type: str, where: str) -> Subsystem:
    """The subsystem of the type `node_type` the drawing `doc` states, its fields named under `where`.
    DeclarationError naming the field for a field of the wrong shape."""
    _text(doc.get("summary"), f"{where}.summary")
    nodes = _nodes(doc.get("nodes"), f"{where}.nodes")

    return Subsystem(type=node_type, summary=doc["summary"], nodes=nodes,
                     connections=_connections(doc.get("connections") or {}, f"{where}.connections"),
                     ports=_inner(doc.get("ports") or {}, nodes, f"{where}.ports"),
                     parameters=_inner(doc.get("parameters") or {}, nodes, f"{where}.parameters"))


def _drawing(held: Subsystem) -> Dict[str, Any]:
    """The drawing of `held` as its image's DRAWING record holds it, in the order of `DRAWING_KEYS`, each map in
    the order `held` holds it and the connections in the form JSON keeps (`_kept`)."""
    return {"summary": held.summary,
            "nodes": {name: {"type": node["type"], "parameters": dict(node["parameters"])}
                      for name, node in held.nodes.items()},
            "connections": _kept(held.connections), "ports": dict(held.ports), "parameters": dict(held.parameters)}


def _kept(connections: Mapping[str, Tuple[str, ...]]) -> Dict[str, List[str]]:
    """`connections` as JSON keeps them: the ends each source feeds as a list, which the reader holds as a
    tuple."""
    return {source: list(targets) for source, targets in connections.items()}


def _json(drawing: Mapping[str, Any], path: Path) -> str:
    """`drawing` as compact ASCII JSON, its keys in their order. DeclarationError naming `path` for a value JSON
    does not keep as written: one it cannot hold, a key that is no text, a number that is no number."""
    try:
        text = json.dumps(drawing, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise DeclarationError(f"{path}: the drawing holds a value JSON does not keep as written ({exc})") from None
    if json.loads(text) != drawing:
        raise DeclarationError(f"{path}: the drawing holds a value JSON does not keep as written")

    return text


def _loaded(data: bytes, where: str) -> CompiledDriver:
    """The image `data`. DeclarationError naming `where` for bytes that are no image."""
    try:
        return load(bytes(data))
    except ValueError as exc:
        raise DeclarationError(f"{where}: not a subsystem's image ({exc})") from None


def _drawn(image: CompiledDriver, node_type: str, where: str) -> Subsystem:
    """The subsystem of the type `node_type` the subsystem image `image` draws. DeclarationError naming `where`
    for an IDENTITY of another type and a drawing that does not read or that its schema refuses."""
    try:
        compatible = own_identity(image.trailer).compatible
    except RecordError as exc:
        raise DeclarationError(f"{where}: {exc}") from None
    if compatible != node_type:
        raise DeclarationError(f"{where}: its IDENTITY names {compatible!r}, not {node_type!r}, the type its "
                               f"entry point names")
    payload = next(bytes(p) for t, p in image.trailer if int(t) == TrailerRecord.DRAWING)
    try:
        doc = json.loads(payload.decode("ascii"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise DeclarationError(f"{where}: its drawing does not read ({exc})") from None
    _require_keys(doc, set(DRAWING_KEYS), where)

    return _stated(doc, node_type, where)


def _held(ep: Any) -> Optional[Subsystem]:
    """The subsystem the entry point `ep` names, read from its image (`_image`); None for an entry point with no
    image or source beside its module and for an image of another kind."""
    found = _image(ep)
    if found is None:
        return None
    held = _loaded(*found)

    return _drawn(held, ep.name, found[1]) if kind(held) == SUBSYSTEM else None


def _image(ep: Any) -> Optional[Tuple[bytes, str]]:
    """The image of the subsystem the entry point `ep` names and the file it comes from: `<type>.nxs` beside the
    module it names alone, else the image its source there builds (`build`), as a wheel build does. None for
    an entry point that names an object and a module with neither beside it."""
    directory = _directory(ep)
    image, source = (directory / image_file(ep.name), directory / FILE) if directory is not None else (None, None)
    if image is not None and image.is_file():
        return image.read_bytes(), str(image)

    return (build(source, ep.name), str(source)) if source is not None and source.is_file() else None


def _directory(ep: Any) -> Optional[Path]:
    """The directory of the module an entry point names alone, None for one that names an object in it."""
    if ep.attr:
        return None
    spec = importlib.util.find_spec(ep.module)

    return Path(spec.origin).parent if spec is not None and spec.origin else None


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
            if isinstance(spec, dict) and isinstance(spec.get("type"), str) and spec["type"] in known}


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


__all__ = ["DRAWING_KEYS", "FILE", "Box", "NAME_MAX", "SEPARATOR", "Subsystem", "boxes", "build", "expand", "find",
           "image_file", "installed", "named", "read"]
