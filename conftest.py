# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The tests' path to the dev install: before any test imports `nxs`, the checkout's `sdk/` holds the Python
wheels' and the node wheels' distribution metadata (`scripts/wheels dev`), so the shipped families load by
their entry points and the tests read the tree's node entries from it (`nxs.tests.conftest.tree_entries`). One
process writes it, never an xdist worker beside another. A tree with no `scripts/` (the public tree) relies
on its own install."""

import importlib
import os
import sys
from pathlib import Path

#: The checkout's `scripts/`, which holds the `wheels` package, beside `sdk/`.
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"

if (SCRIPTS / "wheels" / "dev.py").is_file() and "PYTEST_XDIST_WORKER" not in os.environ:
    sys.path.insert(0, str(SCRIPTS))
    try:
        importlib.import_module("wheels.dev").write(Path(__file__).resolve().parent)
    finally:
        sys.path.remove(str(SCRIPTS))
