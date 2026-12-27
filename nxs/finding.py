# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A finding: the sentence a person reads, with its parts apart for a program.
The text is the place it names and the fact on one line, then one `  - `
line per lawful alternative; `where`, `fact` and `alternatives` carry the
same three things as data, beside the text itself. `InfeasibleConfig` is the
refusal a law raises, in the same shape, `LockRefused` the refusal of a
lock file of the store, and `I2CHandlerError` an I2C transfer a bus refused.
`refusal_of` is the refusal an exception ends a command in, for the tool's
entry point and nxsd's request boundary alike."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from nxs.records.fields import ContractError, RecordError


class Finding(str):
    """One finding. It is its own text, so whatever joins, prints or matches
    findings reads the sentence; the JSON surfaces carry `to_dict()`."""

    _where: str
    _fact: str
    _alternatives: Tuple[str, ...]

    def __new__(cls, where: str, fact: str, alternatives: Iterable[str] = ()) -> "Finding":
        alternatives = tuple(str(a) for a in alternatives)
        head = f"{where}: {fact}" if where else str(fact)
        self = super().__new__(cls, "\n".join([head, *(f"  - {a}" for a in alternatives)]))
        self._where = str(where)
        self._fact = str(fact)
        self._alternatives = alternatives
        return self

    @classmethod
    def of(cls, where: str, problem: Any) -> "Finding":
        """A finding from what a law raised: a refusal that carries its
        alternatives keeps them apart, any other problem is its sentence."""
        fact = getattr(problem, "reason", None) or getattr(problem, "fact", None)
        if fact is not None:
            return cls(where, fact, getattr(problem, "alternatives", ()))
        return cls.parse(where, str(problem))

    @classmethod
    def parse(cls, where: str, text: str) -> "Finding":
        """A finding from a refusal's text: its first line is the fact, its
        `  - ` lines the alternatives."""
        fact, alternatives = parse_refusal(text)
        return cls(where, fact, alternatives)

    @property
    def where(self) -> str:
        return self._where

    @property
    def fact(self) -> str:
        return self._fact

    @property
    def alternatives(self) -> Tuple[str, ...]:
        return self._alternatives

    def to_dict(self) -> Dict[str, Any]:
        return {"where": self._where, "fact": self._fact,
                "alternatives": list(self._alternatives), "text": str(self)}


def parse_refusal(text: str) -> Tuple[str, List[str]]:
    """(fact, alternatives) of a refusal's text."""
    lines = str(text).split("\n")
    alternatives = [line[4:] for line in lines[1:] if line.startswith("  - ")]
    fact = "\n".join([lines[0], *(line for line in lines[1:] if not line.startswith("  - "))])
    return fact, alternatives


def as_data(findings: Iterable[Any]) -> List[Dict[str, Any]]:
    """Findings as the JSON surfaces carry them; a bare sentence is a
    finding that names no place."""
    return [f.to_dict() if isinstance(f, Finding) else Finding.parse("", str(f)).to_dict()
            for f in findings]


class InfeasibleConfig(ContractError):
    """A requested configuration cannot work on this hardware: the fact on
    one line, then one line per lawful alternative."""

    def __init__(self, reason: str, alternatives: Optional[list[str]] = None, output: Optional[str] = None,
                 link: Optional[str] = None):
        self._reason = reason
        self._alternatives = list(alternatives or [])
        self._output = output
        self._link = link
        super().__init__("\n".join([reason, *(f"  - {alt}" for alt in self._alternatives)]))

    @property
    def link(self) -> Optional[str]:
        """The link the refusal is about, by name; None for none."""
        return self._link

    @property
    def output(self) -> Optional[str]:
        """The output the refusal names, None for none."""
        return self._output

    @property
    def reason(self) -> str:
        return self._reason

    @property
    def alternatives(self) -> list[str]:
        return list(self._alternatives)


class I2CHandlerError(RuntimeError):
    """An I2C transfer the bus refused, as the camera engine's handler raises it."""


class LockRefused(Exception):
    """A lock file of the store `open_lock` refuses, with the errno `libnxs`
    answers (`StoreDir::open_shared`). It reads as the tool's refusals do:
    the fact, the lock file and what is wrong with it, and the one command
    that repairs it, which removes what stands at the refused name. It is
    no `OSError`, so no handler of a file's or a bus's errors takes it for
    one of theirs: a handler that means it names it."""

    def __init__(self, code: int, lock: str, what: str, culprit: Optional[str] = None):
        super().__init__(f"{lock}: {what}")
        self._errno = code
        self._fact = f"{lock}: {what}"
        self._repair = f"rm {culprit or lock}"

    def __str__(self) -> str:
        return self._fact

    @property
    def errno(self) -> int:
        """The errno `libnxs` answers for the same file."""
        return self._errno

    @property
    def fact(self) -> str:
        return self._fact

    @property
    def alternatives(self) -> Tuple[str, ...]:
        return (self._repair,)

    @property
    def text(self) -> str:
        """The refusal as the tool prints it: the fact, then its command."""
        return f"{self._fact}\n  - {self._repair}"


#: The status of a command an exception ends in as a refusal (`refusal_of`).
REFUSAL_STATUS = 1


def refusal_of(raised: BaseException) -> Optional[Finding]:
    """The refusal a command ends in where it raises `raised`, in the tool's own process and under nxsd alike:
    a lock file the store refuses, with its repair, and a stored image a reader refuses. None for any other
    exception."""
    if isinstance(raised, LockRefused):
        return Finding("", raised.fact, raised.alternatives)
    if isinstance(raised, RecordError):
        return Finding.of("", raised)

    return None
