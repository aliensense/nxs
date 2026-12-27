# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The one writer of a declaration's document (`suite.yaml`): its nodes, its connections and a
node's rows, each changed in the document, a served value as a row writes it, and the document saved.

A document is the mapping the declaration reads as (`suite.schema.read_declaration`), or `{}` for a
new one. `save` lays it over the file it replaces, so the file's comments, its order and the spelling
of each value the document keeps survive, and a value the document changes is written in the form
of the shipped profiles. A document that declares no node, its release key alone among them, is an
empty file.

The words of every YAML file the tool writes are judged here too (`plain`, `TextDumper`): a word either
YAML reader of the tool would read as no text is quoted. A build with no ruamel installed writes its
manifest through `TextDumper`, so ruamel is imported only where a document is written."""

from __future__ import annotations

import io
import os
import re
from decimal import Decimal
from typing import Any, Mapping, MutableMapping, MutableSequence, Optional, Sequence, Tuple

import yaml
from yaml import safe_load

from nxs.description import display, present
from nxs.records.parameters import Parameter

#: The words ruamel's YAML 1.2 resolver reads as a number and PyYAML's YAML 1.1 one may read as text: an
#: unsigned exponent, a run of digits led by 0, a 0o octal. A word it tries starts with a sign, a digit
#: or a point (`test_yaml_text` holds `plain` equal to the two readers).
_NUMBER_1_2 = re.compile(r"""[-+]?(?:0o[0-7_]+|[0-9_]+|[0-9][0-9_]*\.[0-9_]*(?:[eE][-+]?[0-9]+)?
                                  |[0-9][0-9_]*[eE][-+]?[0-9]+|\.[0-9_]+(?:[eE][-+][0-9]+)?)""", re.X)
#: PyYAML's YAML 1.1 resolver, held once: `plain` asks it of every word a writer dumps.
_RESOLVER = yaml.resolver.Resolver()


def plain(word: str) -> bool:
    """Whether `word` written with no quotes reads back as text by both YAML readers the tool uses:
    PyYAML's (YAML 1.1: every file the tool reads back, the declaration's loader) and ruamel's (YAML
    1.2: the declaration's rewrites). `2031344750465015005e0056` is text to the first and a number to
    the second, so is `089123456789012345678901`."""
    text = _RESOLVER.resolve(yaml.ScalarNode, word, (True, False)) == "tag:yaml.org,2002:str"
    return text and not (word[:1] in "-+0123456789." and _NUMBER_1_2.fullmatch(word))


class TextDumper(yaml.SafeDumper):
    """The dumper of every YAML file that holds an identity written in hex: a word either reader would
    read as no text is quoted (`plain`), every other word written as PyYAML writes it."""

    def represent_str(self, data):
        node = super().represent_str(data)
        if not plain(data):
            node.style = "'"
        return node


TextDumper.add_representer(str, TextDumper.represent_str)


def add_node(doc, name: str, type: str, parameters: Mapping[str, Any]) -> None:
    """Declare the node `name` of `type` with its `parameters` in `doc`: a node `doc` declares already
    takes `type`, and `parameters` laid over the ones it declares."""
    nodes = _section(doc, "nodes")
    held = (nodes.get(name) or {}).get("parameters") or {}
    nodes[name] = {"type": type}
    if held or parameters:
        nodes[name]["parameters"] = {**held, **parameters}


def connect(doc, source: str, targets: Sequence[str]) -> None:
    """Connect the end `source` to each end of `targets` in `doc`."""
    if not targets:
        return
    connections = _section(doc, "connections")
    joined = list(connections.get(source) or ())
    joined += [target for target in dict.fromkeys(targets) if target not in joined]
    connections[source] = joined


def set_rows(doc, node: str, rows: Mapping[str, Any]) -> None:
    """Set `node`'s parameters to `rows` in `doc`."""
    entry = _declared(doc, node)
    held = entry.get("parameters") or {}
    kept = {key: rows[key] for key in held if key in rows}
    kept.update(rows)
    entry.pop("parameters", None)
    if kept:
        entry["parameters"] = kept


def token(row: Parameter, raw: int) -> Any:
    """The value `set_rows` writes for `row` served at `raw`: the name where the row names its values,
    else the number in the row's display form, an integer where it is whole."""
    shown = display(row, int(raw))
    if present(row).labels is not None:
        return shown
    number = Decimal(shown)
    return int(number) if number == number.to_integral_value() else float(number)


def drop(doc, node: str) -> None:
    """Drop `node` and each connection with an end at it from `doc`."""
    _declared(doc, node)
    del doc["nodes"][node]
    connections = doc.get("connections") or {}
    for source in list(connections):
        targets = [] if _owner(source) == node else [t for t in connections[source] if _owner(t) != node]
        if targets:
            connections[source] = targets
        else:
            del connections[source]
    if "connections" in doc and not connections:
        del doc["connections"]


def save(doc, path: str, notes: Optional[Mapping[str, str]] = None) -> None:
    """Write `doc` to `path`, each of the `notes` a comment on the type line of the node it names."""
    yaml = _yaml()
    out = io.StringIO()
    if doc.get("nodes"):
        yaml.dump(_noted(_lay(_read(yaml, path), doc), notes or {}), out)
    landed(path, out.getvalue())


def landed(path: str, text: str, like: Optional[Tuple[int, int, int]] = None) -> None:
    """`text` at `path` whole: the one write of a file a person may have changed, a declaration first. The
    text goes into a new file beside `path`, made for this user alone and through no symlink (`_beside`). It
    reaches the disk and takes `path`'s place under the write's lock. The name is replaced and never
    followed: a symlink at `path` gives way to the file, and what it names is not written. The file takes
    the mode, the owner and the group of `like`, those of the plain file `path` names where none is given:
    of the mode the rights to read, write and run always, the owner and the group where root writes. Where
    no plain file answers the look, as where a symlink leads nowhere or to `/dev/null`, it takes what this
    user's mask gives a new one. A symlink in the directory's own path is followed. What a killed write of
    this user's left beside `path` is removed first (`_stale`). OSError where a step fails: `path` is as it
    was, and no file stays beside it.

    The functions of `LANDING` name nothing of this module but each other: their source is also the program
    the root helper runs under sudo (`nxs.install.privileged`)."""
    import os
    import stat

    directory, name = os.path.split(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    if like is None:
        try:
            was = os.stat(path)
            if stat.S_ISREG(was.st_mode):
                like = (was.st_mode, was.st_uid, was.st_gid)
        except OSError:
            pass
    _stale(directory, f".{name}.")
    held, beside = _beside(directory, f".{name}.")
    try:
        with os.fdopen(held, "w", encoding="utf-8") as file:
            if like is None:
                mask = os.umask(0)
                os.umask(mask)
                like = (0o666 & ~mask, -1, -1)
            elif os.geteuid() == 0:
                os.fchown(held, like[1], like[2])
            os.fchmod(held, like[0] & 0o777)
            file.write(text)
            file.flush()
            os.fsync(held)
            os.replace(beside, path)
    except BaseException:
        try:
            os.unlink(beside)
        except FileNotFoundError:
            pass
        raise


def _beside(directory: str, prefix: str):
    """A new file in `directory` for one write, open and locked: its descriptor and its name. From the lock
    on the file is the write's own, and the clean-up of another write leaves it (`_stale`). A file the
    clean-up took before the lock is made again. A filesystem that gives no lock gives the file without
    one, and no clean-up removes a file there."""
    import fcntl
    import os
    import tempfile

    while True:
        held, beside = tempfile.mkstemp(prefix=prefix, suffix=".nxs-part", dir=directory)
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
        except OSError:
            return held, beside
        if os.fstat(held).st_nlink:
            return held, beside
        os.close(held)


def _stale(directory: str, prefix: str) -> None:
    """Remove what a killed write left in `directory`: each plain file of this user's that `landed` made for
    a name of `prefix` and no running write holds. A running write holds a lock on its file, so one whose
    lock is free was left. A name of that form is opened through no symlink and with no wait, and what is
    then no plain file of this user's stays."""
    import fcntl
    import os
    import stat

    for name in os.listdir(directory):
        if not (name.startswith(prefix) and name.endswith(".nxs-part")):
            continue
        try:
            held = os.open(os.path.join(directory, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            seen = os.fstat(held)
            if stat.S_ISREG(seen.st_mode) and seen.st_uid == os.geteuid():
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.unlink(os.path.join(directory, name))
        except OSError:
            pass
        finally:
            os.close(held)


#: The one write and the functions it is made of, in the order a program states them (`landed` last).
LANDING = (_stale, _beside, landed)


def _noted(laid, notes: Mapping[str, str]):
    """`laid`, a laid document, with each of the `notes` a comment on the type line of its node."""
    from ruamel.yaml.comments import CommentedMap

    for node, note in notes.items():
        entry = laid["nodes"][node]
        if not isinstance(entry, CommentedMap):
            entry = laid["nodes"][node] = CommentedMap(entry)
        entry.yaml_add_eol_comment(note, "type")
    return laid


def render(doc) -> str:
    """`doc` as this writer writes it into a new file."""
    out = io.StringIO()
    _yaml().dump(_fresh(doc), out)

    return out.getvalue()


def _section(doc, key: str):
    """`doc`'s mapping at `key`, made where the document holds none."""
    if doc.get(key) is None:
        doc[key] = {}
    return doc[key]


def _declared(doc, node: str):
    """`node`'s entry in `doc`; KeyError where the document declares no such node."""
    entry = (doc.get("nodes") or {}).get(node)
    if entry is None:
        raise KeyError(f"node {node} is not declared")
    return entry


def _owner(end: str) -> str:
    """The node an end belongs to: the name before its first dot."""
    return str(end).split(".", 1)[0]


def _yaml():
    """A round-trip YAML in the shipped profiles' form: block mappings two spaces in, a list's items
    under their key."""
    from ruamel.yaml import YAML

    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=2, offset=0)
    return yaml


def _read(yaml, path: str):
    """The file at `path` as round-trip data; None where no file stands or it is empty."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return yaml.load(f)


def _lay(old, new):
    """`new` written over `old`: `old` itself, its comments kept, where it holds the same data."""
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    if isinstance(new, Mapping) and isinstance(old, CommentedMap):
        return _lay_mapping(old, new)
    if isinstance(new, (list, tuple)) and isinstance(old, CommentedSeq):
        return _lay_sequence(old, new)
    return old if _same(old, new) else _fresh(new)


def _fresh(value):
    """`value` as a new part of the file: each word either reader would take for another type quoted (`plain`)."""
    from ruamel.yaml.scalarstring import SingleQuotedScalarString

    if isinstance(value, Mapping):
        return {_fresh(key): _fresh(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_fresh(item) for item in value]
    if type(value) is str and not plain(value):
        return SingleQuotedScalarString(value)
    return value


def _lay_mapping(old: MutableMapping, new: Mapping) -> MutableMapping:
    """Each key of `old` that `new` leaves out goes, but one `old` holds empty, which reads as absent. A key
    new to the file takes its place in `new`'s order."""
    for key in [key for key in old if key not in new and old[key] is not None]:
        del old[key]
    for place, (key, value) in enumerate(new.items()):
        if key in old:
            old[key] = _lay(old[key], value)
        else:
            old.insert(place, key, _lay(None, value))
    return old


def _lay_sequence(old: MutableSequence, new) -> MutableSequence:
    """`old` with `new`'s items, its style kept."""
    if list(old) != list(new):
        old[:] = [_lay(None, item) for item in new]
    return old


def _same(old, new) -> bool:
    """Whether `old` already spells `new` as the reader reads it: equal, and a truth value only for a
    truth value. A plain word reads as the reader resolves it (`yes` a truth value, `1:20` a number)."""
    read = safe_load(old) if type(old) is str else old
    return read == new and isinstance(read, bool) == isinstance(new, bool)


__all__ = ["LANDING", "add_node", "connect", "drop", "landed", "render", "save", "set_rows"]
