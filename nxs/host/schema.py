# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The keys of `host.yaml` and their checks, one function per section.

A missing key is refused with the file, the key and the allowed keys. A file written to a later MINOR of
the tool's MAJOR is read, each key the tool does not know ignored with one line. A file of the tool's own
MINOR or an earlier one with an unknown key is refused, and so is a file of another MAJOR."""

from __future__ import annotations

import dataclasses
import re
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from nxs.host import connectors, encoders
from nxs.host.package import HostPackageError
from nxs.version import RELEASE

#: The roles a host's programs run in: on the root `setup`, `up`, `recover` and `install`, in the tool
#: `boot` and `view`.
ROLES = ("setup", "boot", "up", "recover", "view", "install")
#: The suffixes of a connector's rows, each `<connector>_<suffix>` in the description.
ROWS = ("lanes", "rate", "vcs", "clock", "embedded", "pclk", "frame_gap", "formats", "isp_sizes", "data_type",
        "table_formats", "phases", "exposure_loops", "driver")

#: Each section's allowed keys, by the section's name: `host.yaml` for the file's top level, a dotted name
#: for a section inside another. `rows`, a connector's `boot`, `boot.templates` and `boot.shared` take free keys.
KEYS: Mapping[str, tuple[str, ...]] = {
    "host.yaml": ("host", "nxs", "product", "fallback", "claim", "release", "serial", "model", "connectors",
                  "discover", "buses", "rows", "boot", "system_package", "system", "frames", "nodes", "programs",
                  "encoders"),
    "claim": ("compatible", "file"),
    "release": ("file", "pattern", "stack"),
    "serial": ("file",),
    "model": ("file", "default"),
    "connector": ("bus", "rows", "boot"),
    "connector.rows": ROWS,
    "discover": ("pattern", "rows"),
    "boot": ("loader", "templates", "name", "base", "shared"),
    "system_package": ("repository", "file", "releases"),
    "system_package.release": ("python", "ros2", "name"),
    "system": ("files", "modes", "commands"),
    "frames": ("source", "data", "depth", "sink", "restart_ms", "encoding", "starts_port_together",
               "gate_settle_ms", "stand_in", "record", "pair", "head_image"),
    "frames.encoding": ("color", "mono"),
    "nodes": ("trigger",),
    "nodes.trigger": ("type",),
    "programs": ROLES,
}
#: The keys a section must name, by the section's name.
REQUIRED: Mapping[str, tuple[str, ...]] = {
    "host.yaml": ("host", "nxs", "programs"),
    "release": ("file", "pattern"),
    "serial": ("file",),
    "model": ("file", "default"),
    "connector": ("bus", "rows"),
    "discover": ("pattern", "rows"),
    "boot": ("templates", "name"),
    "system_package": ("repository", "file", "releases"),
    "system": ("files",),
    "frames": ("source",),
    "frames.encoding": ("color", "mono"),
    "nodes.trigger": ("type",),
}


@dataclasses.dataclass(frozen=True)
class HostSpec:
    """The sections of one `host.yaml`, checked."""

    host: Any
    nxs: Any
    product: Any
    fallback: Any
    claim: Any
    release: Any
    serial: Any
    model: Any
    connectors: Any
    discover: Any
    buses: Any
    rows: Any
    boot: Any
    system_package: Any
    system: Any
    frames: Any
    nodes: Any
    programs: Any
    encoders: Any


@dataclasses.dataclass(frozen=True)
class _File:
    """The file a check reads, and whether it is written to a later MINOR than the tool's."""

    path: Path
    written: str
    later: bool

    def refuse(self, text: str) -> HostPackageError:
        return HostPackageError(f"{self.path}: {text}")


def check(path: Path, raw: Mapping) -> HostSpec:
    """The sections of `raw`, the file at `path` as read, each checked."""
    if not isinstance(raw, Mapping):
        raise HostPackageError(f"{path}: not a mapping of the keys {', '.join(KEYS['host.yaml'])}")
    _required(_File(path, "", False), "host.yaml", raw)
    read = _written(path, raw["nxs"])
    if ("connectors" in raw) == ("discover" in raw):
        raise read.refuse("names its camera connectors in connectors or the pattern that finds them in "
                          "discover, one of the two")
    top = _section(read, "host.yaml", raw)
    _rows_formed(read, top)
    _modes_named(read, top.get("system"))
    return HostSpec(**{name: top.get(name) for name in KEYS["host.yaml"]} | {
        "fallback": top.get("fallback", False), "programs": tuple(top["programs"]),
        "encoders": _encoders_read(read, top.get("encoders"))})


def _encoders_read(read: _File, raw: Any) -> tuple[encoders.EncoderRow, ...]:
    """The encoder rows of the key `encoders` in their order, then the software rows
    (`nxs.host.encoders.rows`).
    A row that does not read is refused, naming the file."""
    try:
        return encoders.rows(raw)
    except ValueError as exc:
        raise read.refuse(str(exc)) from None


def _written(path: Path, nxs: Any) -> _File:
    """The file's contract release, refused where it is none or of another MAJOR."""
    match = re.fullmatch(r"(\d+)\.(\d+)", nxs) if isinstance(nxs, str) else None
    if match is None:
        raise HostPackageError(f"{path}: nxs {nxs!r} is no MAJOR.MINOR release; this nxs is {RELEASE}")
    major, minor = (int(part) for part in RELEASE.split("."))
    if int(match[1]) != major:
        raise HostPackageError(f"{path}: is written to nxs {nxs}, another MAJOR than this nxs {RELEASE}")
    return _File(path, nxs, int(match[2]) > minor)


def _section(read: _File, name: str, raw: Any) -> dict:
    """The section `name` as a mapping of its known keys, each it must name present and each value of its
    kind, a section inside it checked in turn."""
    if not isinstance(raw, Mapping):
        raise read.refuse(f"{name} is no mapping of the keys {', '.join(KEYS[name])}")
    found = dict(raw)
    _required(read, name, found)
    found = _known(read, name, found)
    for key, value in found.items():
        found[key] = _value(read, name, key, value)
    return found


def _value(read: _File, name: str, key: str, value: Any) -> Any:
    """One key's value of the section `name`: a section inside it checked, else held to its kind."""
    inner = SECTIONS.get(f"{name}.{key}")
    if inner is not None:
        return _section(read, inner, value)
    if f"{name}.{key}.*" in SECTIONS:
        each = _held(read, f"{name}.{key}", value, _named, "mapping by name")
        return {str(entry): _section(read, SECTIONS[f"{name}.{key}.*"], each[entry]) for entry in each}
    kind, what = VALUES.get(name, {}).get(key, (_any, ""))
    return _held(read, f"{name}.{key}" if name != "host.yaml" else key, value, kind, what)


def _rows_formed(read: _File, top: Mapping) -> None:
    """Refuse a connector's row whose value has none of a row's forms (`nxs.host.connectors`)."""
    stated = [connector.get("rows") for connector in (top.get("connectors") or {}).values()]
    for rows in (*stated, (top.get("discover") or {}).get("rows")):
        for suffix, value in (rows or {}).items():
            _held(read, f"connector.rows.{suffix}", value, *_row_form(suffix))


def _row_form(suffix: str) -> tuple[Callable[[Any], bool], str]:
    """Whether a value has a form the row `suffix` takes, and those forms in words. A row of
    `connectors.SIZED` takes a list of sizes alone, each a width and a height. Any other row takes a number
    or a list of numbers, and a row of `connectors.WORDS` a list of its words too."""
    if suffix in connectors.SIZED:
        return _sizes, "list of sizes, each a width and a height"
    words = connectors.WORDS.get(suffix, ())
    forms = "number or list of numbers or of the row's words" if words else "number or list of numbers"
    return (lambda value: _numbers_or_words(words, value)), forms


def _size(value: Any) -> bool:
    """Whether `value` is one size, a width and a height."""
    return isinstance(value, list) and len(value) == 2 and all(_number(side) for side in value)


def _sizes(value: Any) -> bool:
    """Whether `value` is a list of sizes."""
    return isinstance(value, list) and bool(value) and all(_size(one) for one in value)


def _numbers_or_words(words: Any, value: Any) -> bool:
    """Whether `value` is a number, a list of numbers or a list of `words`."""
    if not isinstance(value, list):
        return _number(value)
    numbers = all(_number(one) for one in value)
    worded = all(isinstance(one, str) and one in words for one in value)
    return bool(value) and (numbers or worded)


def _modes_named(read: _File, system: Mapping | None) -> None:
    """Refuse a mode of the system files for a path their `files` does not name."""
    for path in (system or {}).get("modes", {}):
        if path not in system["files"]:
            raise read.refuse(f"system.modes names {path}, which system.files does not name")


def _required(read: _File, name: str, found: Mapping) -> None:
    for key in REQUIRED.get(name, ()):
        if key not in found:
            raise read.refuse(f"{name} names no {key!r}; the keys of {name} are {', '.join(KEYS[name])}")


def _known(read: _File, name: str, found: Mapping) -> dict:
    """`found` without the keys the tool does not know: each named in one line where the file is written
    to a later MINOR, else refused."""
    unknown = [key for key in found if key not in KEYS[name]]
    for key in unknown:
        if not read.later:
            raise read.refuse(f"{name} names {key!r}, which nxs {RELEASE} does not know; "
                              f"the keys of {name} are {', '.join(KEYS[name])}")
        where = key if name == "host.yaml" else f"{name}.{key}"
        print(f"nxs: {read.path}: {where} is of nxs {read.written}, later than this nxs {RELEASE}; ignored",
              file=sys.stderr)
    return {key: value for key, value in found.items() if key not in unknown}


def _held(read: _File, where: str, value: Any, kind: Callable[[Any], bool], what: str) -> Any:
    """`value`, refused where `kind` does not hold for it."""
    if not kind(value):
        raise read.refuse(f"{where} {value!r} is no {what}")
    return value


def _any(value: Any) -> bool:
    return True


def _word(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _words(value: Any) -> bool:
    return isinstance(value, list) and all(_word(word) for word in value)


def _listed(value: Any) -> bool:
    return _words(value) and bool(value)


def _number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _count(value: Any) -> bool:
    return _number(value) and value >= 1


def _flag(value: Any) -> bool:
    return isinstance(value, bool)


def _named(value: Any) -> bool:
    return isinstance(value, Mapping) and bool(value) and all(isinstance(name, str) for name in value)


def _numbers(value: Any) -> bool:
    return isinstance(value, Mapping) and all(_word(name) and _number(n) for name, n in value.items())


def _files(value: Any) -> bool:
    return _named(value) and all(_word(path) for path in value.values())


def _targets(value: Any) -> bool:
    return _files(value) and all(path.startswith("/") for path in value)


def _modes(value: Any) -> bool:
    return _named(value) and all(isinstance(mode, str) and re.fullmatch(r"[0-7]{4}", mode) for mode in value.values())


def _argvs(value: Any) -> bool:
    return isinstance(value, list) and all(_words(argv) and argv for argv in value)


def _group(value: Any) -> bool:
    try:
        return isinstance(value, str) and re.compile(value).groups > 0
    except re.error:
        return False


def _record(value: Any) -> bool:
    """A capture record's own lines: each key a word, each value a word or a number, and the key `record`
    (whether the record names its own path) true or false."""
    return isinstance(value, Mapping) and all(_word(key) and (_flag(line) if key == "record" else _scalar(line))
                                              for key, line in value.items())


def _scalar(value: Any) -> bool:
    return _word(value) or _number(value)


def _repository(value: Any) -> bool:
    return _word(value) and value.count("/") == 1


def _roles(value: Any) -> bool:
    return _words(value) and all(role in ROLES for role in value)


_WORD, _NUMBER, _FLAG = (_word, "name"), (_number, "number"), (_flag, "true or false")
#: Each section's values, by the section's name: the check of each key's value and what a value is.
VALUES: Mapping[str, Mapping[str, tuple[Callable[[Any], bool], str]]] = {
    "host.yaml": {"host": (_word, "node type's name"), "product": _WORD, "fallback": _FLAG,
                  "buses": (_words, "list of bus patterns"),
                  "rows": (_numbers, "mapping of the host's rows to numbers"),
                  "programs": (_roles, f"list of roles ({', '.join(ROLES)})")},
    "claim": {"compatible": (_words, "list of compatible entries"), "file": (_word, "path")},
    "release": {"file": (_word, "path"), "pattern": (_group, "pattern with a group the release is read from"),
                "stack": _WORD},
    "serial": {"file": (_word, "path")},
    "model": {"file": (_word, "path"), "default": _WORD},
    "connector": {"bus": (_word, "bus alias"), "boot": (lambda v: isinstance(v, Mapping), "mapping of holes")},
    "connector.rows": {"exposure_loops": (_count, "count of 1 or more")},
    "discover": {"pattern": (_word, "pattern")},
    "boot": {"loader": _WORD, "templates": (_files, "mapping of templates to their files"), "name": _WORD,
             "base": (_word, "path"), "shared": (_files, "mapping of overlays to their templates")},
    "system_package": {"repository": (_repository, "owner/repository"), "file": (_word, "file name")},
    "system_package.release": {"python": _WORD, "ros2": _WORD, "name": _WORD},
    "system": {"files": (_targets, "mapping of absolute installed paths to the package's files"),
               "modes": (_modes, "mapping of installed paths to four octal digits"),
               "commands": (_argvs, "list of commands, each a list of words")},
    "frames": {"source": (_word, "frame source"), "data": (lambda v: v is None or _word(v), "path or null"),
               "depth": _NUMBER, "sink": _WORD, "restart_ms": _NUMBER, "starts_port_together": _FLAG,
               "gate_settle_ms": _NUMBER, "stand_in": _FLAG, "head_image": _FLAG,
               "record": (_record, "mapping of a capture record's keys to words or numbers, `record` true or false"),
               "pair": (_record, "mapping of a capture record's keys to words or numbers")},
    "frames.encoding": {part: (_listed, "list of encodings in the camera's order") for part in ("color", "mono")},
    "nodes.trigger": {"type": (_word, "node type")},
}
#: The sections inside a section, by `<section>.<key>`, and by `<section>.<key>.*` the section each entry
#: of a mapping by name is.
SECTIONS: Mapping[str, str] = {
    "host.yaml.claim": "claim", "host.yaml.release": "release", "host.yaml.serial": "serial",
    "host.yaml.model": "model",
    "host.yaml.connectors.*": "connector", "host.yaml.discover": "discover", "host.yaml.boot": "boot",
    "host.yaml.system_package": "system_package", "host.yaml.system": "system", "host.yaml.frames": "frames",
    "host.yaml.nodes": "nodes", "connector.rows": "connector.rows", "discover.rows": "connector.rows",
    "system_package.releases.*": "system_package.release", "frames.encoding": "frames.encoding",
    "nodes.trigger": "nodes.trigger",
}
