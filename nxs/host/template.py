# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A host package's templates: `$name` holes filled from values, and named child templates rendered once per
row of values and joined into their parent's hole.

A hole is `$name` or `${name}`. A hole written `${name?}` keeps its line only where `name` has a value, and
drops the whole line where it has none. A hole that names a child takes the child's text rendered once per
row, each row's values laid over the parent's, the renderings joined one per line. A child's rows are a list,
or a function of the values the child joins into. A hole that stands at the start of its line indents every
joined line that is not empty to its own column. A child's text may hold another child's hole, so a channel
joins the port's modes into each of its rows."""

from __future__ import annotations

import re
from typing import Callable, Mapping, Sequence, Union

#: A hole, `$name`, `${name}` or `${name?}`; a `$` that names none of them is a slip.
_HOLE = re.compile(r"\$(?:(?P<name>[A-Za-z_]\w*)|\{(?P<braced>[A-Za-z_]\w*)(?P<optional>\?)?\}|)")
#: A hole that keeps its line only where its name has a value.
_OPTIONAL = re.compile(r"\$\{(?P<name>[A-Za-z_]\w*)\?\}")
#: A child's rows: the rows themselves, or a function of the values the child joins into that answers them.
Rows = Union[Sequence[Mapping[str, str]], Callable[[Mapping[str, str]], Sequence[Mapping[str, str]]]]


class TemplateError(Exception):
    """A template whose hole no value fills, or that does not parse."""


def render(text: str, values: Mapping[str, str], children: Mapping[str, tuple[str, Rows]] = {}) -> str:
    """`text` with each hole filled from `values`, and each child's rows rendered and joined into its hole.

    `children` gives each child by its hole's name: its template text and its rows."""
    return _filled(text, values, children, ())


def holes(text) -> set[str]:
    """The names of the holes in `text`."""
    return {_name(text, found) for found in _HOLE.finditer(text)}


def _filled(text: str, values: Mapping[str, str], children: Mapping[str, tuple[str, Rows]],
            within: tuple[str, ...]) -> str:
    """`text` rendered inside the children `within`, the innermost last."""

    def hole(found: re.Match) -> str:
        name = _name(text, found)
        if name in children:
            return _joined(name, _indent(text, found.start()), values, children, within)
        if name in values:
            return str(values[name])
        raise TemplateError(f"the hole ${name}{_of(within)} has no value")

    text = _kept(text, values)
    return _HOLE.sub(hole, text)


def _kept(text: str, values: Mapping[str, str]) -> str:
    """`text` without each line whose `${name?}` hole names no value."""
    lines = text.splitlines(keepends=True)
    return "".join(line for line in lines if all(found["name"] in values for found in _OPTIONAL.finditer(line)))


def _joined(name: str, indent: str, values: Mapping[str, str], children: Mapping[str, tuple[str, Rows]],
            within: tuple[str, ...]) -> str:
    """The child `name` rendered once per row and joined one per line, each line after the first that is not
    empty at `indent`."""
    if name in within:
        raise TemplateError(f"the child {name} holds its own hole")
    text, rows = children[name]
    rendered = (_filled(text, {**values, **row}, children, within + (name,)).rstrip("\n")
                for row in (rows(values) if callable(rows) else rows))
    return re.sub(r"\n(?=[^\n])", "\n" + indent, "\n".join(rendered))


def _name(text: str, found: re.Match) -> str:
    """The name the hole `found` names, refused where its `$` names none."""
    name = found.group("name") or found.group("braced")
    if name is None:
        raise TemplateError(f"line {text.count(chr(10), 0, found.start()) + 1}: a $ names no hole")

    return name


def _indent(text: str, at: int) -> str:
    """The white space before `at` on its line where nothing else stands there, else none."""
    before = text[text.rfind("\n", 0, at) + 1:at]
    return before if not before.strip() else ""


def _of(within: tuple[str, ...]) -> str:
    return f" of the child {within[-1]}" if within else ""
