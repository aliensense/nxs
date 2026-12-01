# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A host package's system files, each a template with `$operator`, rendered for the operator and written
with the commands that follow them as one act. The package's `system` section states the act: `files` by
the installed path, the package's file for each, `modes` as four octal digits, and `commands` in order."""

from __future__ import annotations

from typing import TYPE_CHECKING

from nxs.host import template
from nxs.install.privileged import Act

if TYPE_CHECKING:
    from nxs.host.package import HostPackage

#: The one value a system file's template takes.
OPERATOR = "operator"


def act(package: HostPackage, operator: str) -> Act:
    """The act that writes `package`'s system files for `operator` and runs the commands after them. A
    package with no `system` section answers an act with no file and no command."""
    stated = package.spec.system or {}
    files = {target: _rendered(package, source, operator) for target, source in stated.get("files", {}).items()}
    return Act(name=f"{package.name}-system", files=files,
               modes={path: int(mode, 8) for path, mode in stated.get("modes", {}).items()},
               commands=tuple(tuple(argv) for argv in stated.get("commands", ())))


def _rendered(package: HostPackage, source: str, operator: str) -> bytes:
    """The package's file `source` rendered for `operator`, refused by its path where it holds another hole."""
    path = package.directory / source
    try:
        return template.render(path.read_text(), {OPERATOR: operator}).encode()
    except template.TemplateError as exc:
        raise template.TemplateError(f"{path}: {exc}") from None
