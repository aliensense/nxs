# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The refusal of `nxs install` and of a node's `install` program: a step
that does not complete, said as its fact and the alternatives the person
may take. It reads nothing of the tree, so a node's program refuses as the
install refuses without reading the install."""

from __future__ import annotations


class InstallError(Exception):
    """A step of the install that does not complete: the fact, then the alternatives."""

    def __init__(self, fact, *alternatives):
        super().__init__(fact)
        self._alternatives = alternatives

    @property
    def alternatives(self) -> tuple:
        return self._alternatives


__all__ = ["InstallError"]
