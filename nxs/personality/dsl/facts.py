# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A click personality's facts file: the parameter table and the name its
class compiles with, read beside the class's own source and judged by the
schema and by the value laws the compiler applies. Where a personality is
installed is the package discovery's (`nxs.discovery`); the DSL reads the
file beside the class it compiles."""

from __future__ import annotations


def load_facts_file(path: str) -> dict:
    """A click personality's facts file read and validated against its schema;
    a malformed file fails here, naming the file."""
    from nxs import schemas
    from nxs.store import load_yaml

    with open(path, encoding="utf-8") as fh:
        doc = load_yaml(fh) or {}
    problems = schemas.findings(doc, schemas.CLICK_PERSONALITY, where=path)
    # A law the schema cannot say: parameter names are the wire's indices,
    # so a duplicate would compile as one parameter while tune offered two.
    seen = set()
    params = doc.get("params") if isinstance(doc, dict) else None
    for entry in params if isinstance(params, list) else []:
        name = entry.get("name") if isinstance(entry, dict) else None
        if name in seen:
            problems.append(f"{path}.params: duplicate parameter {name!r}")
        seen.add(name)
        if isinstance(entry, dict):
            problems.extend(f"{path}.params[{name}]: {p}" for p in _param_laws(entry))
    if problems:
        raise ValueError("; ".join(problems))
    return doc


def _param_laws(entry: dict) -> list:
    """The value laws the compiler applies to a parameter, judged on the
    facts file alone: an enum default is one of its values, a range is
    `[min, max]` with the default inside it, a label names each value and
    an id is a ParamId's name."""
    values = entry.get("values")
    default = entry.get("default")
    if not isinstance(values, list) or isinstance(default, bool) or not isinstance(default, int):
        return []                          # shape problems: the schema's
    problems = _label_laws(entry)
    if entry.get("type", "enum") == "range":
        if len(values) != 2 or not all(isinstance(v, int) for v in values):
            return problems
        lo, hi = values
        if lo > hi:
            return problems + [f"range [{lo}, {hi}] is reversed (min must not exceed max)"]
        if not lo <= default <= hi:
            return problems + [f"default {default} is outside its range [{lo}, {hi}]"]
        return problems
    if default not in values:
        return problems + [f"default {default} is not one of its values {values}"]
    return problems


def _label_laws(entry: dict) -> list:
    """An entry's labels count its values, an enum's or a range's `max -
    min + 1`, no two alike, and its id names a standard id."""
    from nxs._generated_constants import NxsMap

    problems = []
    pid = entry.get("id")
    if isinstance(pid, str) and pid not in NxsMap.ParamId._NAMES.values():
        problems.append(f"id {pid!r} is no ParamId")
    labels, values = entry.get("labels"), entry.get("values")
    if not isinstance(labels, list) or not all(isinstance(v, int) for v in values):
        return problems
    count = (values[1] - values[0] + 1 if entry.get("type", "enum") == "range"
             and len(values) == 2 else len(values))
    if len(labels) != count:
        problems.append(f"{len(labels)} labels for {count} values; a label names each value")
    twice = sorted({str(label) for label in labels if labels.count(label) > 1})
    if twice:
        problems.append(f"{', '.join(twice)} labels two values")
    return problems


def click_params(cls) -> list:
    """The PARAMS table for a click personality's class: the facts file beside
    the source of the class or of a class it derives from, else the one its
    module's loader handed it (`FACTS_PATH`)."""
    path, candidates = _facts_path(cls)
    if path is None:
        raise FileNotFoundError(
            f"no parameter descriptor for {cls.__name__} (looked beside "
            f"{', '.join(dict.fromkeys(candidates)) or 'nothing resolvable'})")
    return load_facts_file(path).get("params") or []


def personality_name(cls) -> str:
    """A click personality's name: `meta.personality` of the facts file that
    is the class's own, else the class name. A class that takes its facts
    from a class it derives from is named by its class name, never by that
    class's name: the firmware tags a calibration bucket by the image's
    header name, and a client names an image in RAM by this name alone."""
    import os

    own = next((c for c in _own_candidates(cls) if os.path.exists(c)), None)
    if own is None:
        return cls.__name__
    return str(load_facts_file(own)["meta"]["personality"])


def _facts_path(cls):
    """`(path, candidates)`: the facts file of a click personality's class,
    None when no candidate exists, and every path looked at: the class's
    own, then those of each class it derives from."""
    import os

    candidates = [c for klass in cls.__mro__ for c in _own_candidates(klass)]
    path = next((c for c in candidates if os.path.exists(c)), None)
    return path, candidates


def _own_candidates(klass) -> list:
    """The paths where one class's own facts file may lie: beside its source,
    then the one its module's loader handed it. A class's module carries
    `FACTS_PATH` where the package discovery loaded it from a file with no
    facts beside it (`discovery.source.class_in`)."""
    import os
    import sys

    candidates = []
    module = sys.modules.get(klass.__module__)
    src = getattr(module, "__file__", None)
    if not src:
        # A class whose module is not registered (a host-local
        # personality loaded by path) still knows its own source file.
        try:
            import inspect
            src = inspect.getsourcefile(klass)
        except (TypeError, OSError):
            src = None
    if src:
        candidates.append(os.path.splitext(src)[0] + ".yaml")
    handed = getattr(module, "FACTS_PATH", None)
    if handed:
        candidates.append(str(handed))
    return candidates
