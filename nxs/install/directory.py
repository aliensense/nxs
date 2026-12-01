# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs install <directory>`: the family whose directory installer claims the directory installs it. A family
registers its installer in the kernel's registry (`nxs.directories`) as its module imports."""

from __future__ import annotations

import sys
from pathlib import Path

from nxs import directories


def install(path: Path, say) -> int:
    """Install the directory `path` through the installer that claims it, and answer its exit status."""
    found = directories.claiming(path)
    if found is None:
        print(f"nxs install: no family installed here installs the directory {path}\n  - nxs install",
              file=sys.stderr)
        return 1
    return found.install(path, say)
