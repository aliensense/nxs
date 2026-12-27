# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The tests' path to the dev install: before any test imports `nxs`, the checkout's `sdk/` holds the Python
wheels' and the node wheels' distribution metadata (`scripts/wheels dev`), so the shipped families load by
their entry points and the tests read the tree's node entries from it (`nxs.tests.conftest.tree_entries`). One
process writes it, never an xdist worker beside another. A tree with no `scripts/` (the public tree) relies
on its own install.

An editable install of another checkout answers an import this tree has no module for. It leaves the import
path of a test run, so a module that is gone here is not found there. A Python a test starts reads this `sdk/`
first, by its PYTHONPATH: without it, it imports that checkout's `nxs` and loads that checkout's library.

On macOS the directories of the tests, and of a program a test starts, stand under `/tmp`: a socket's address
holds 104 bytes there, and the path of the temporary folder macOS gives a user takes half of them."""

import importlib
import os
import sys
import tempfile
from pathlib import Path

import pytest

#: The checkout's `sdk/`.
SDK = Path(__file__).resolve().parent
#: The checkout's `scripts/`, which holds the `wheels` package, beside `sdk/`.
SCRIPTS = SDK.parent / "scripts"


def _of_another_checkout(finder) -> bool:
    """Whether `finder` is an editable install's, whose `nxs` is another directory's than this `sdk/`."""
    if not getattr(finder, "__module__", "").startswith("__editable__"):
        return False
    spec = finder.find_spec("nxs")
    return spec is not None and not Path(spec.origin).resolve().is_relative_to(SDK)


sys.meta_path[:] = [finder for finder in sys.meta_path if not _of_another_checkout(finder)]
if sys.platform == "darwin":
    os.environ["TMPDIR"], tempfile.tempdir = "/tmp", None
os.environ["PYTHONPATH"] = os.pathsep.join([str(SDK), *filter(None, [os.environ.get("PYTHONPATH")])])

if (SCRIPTS / "wheels" / "dev.py").is_file() and "PYTEST_XDIST_WORKER" not in os.environ:
    sys.path.insert(0, str(SCRIPTS))
    try:
        importlib.import_module("wheels.dev").write(SDK)
    finally:
        sys.path.remove(str(SCRIPTS))


@pytest.fixture(autouse=True)
def _the_tools_own_functions():
    """The tool's own functions back after every test, in place of each that a fake machine stood in for: the next
    test in the process reads the tool's. A process that entered no machine has imported no fake one."""
    yield
    if (hosts := sys.modules.get("nxs.tests.hosts")) is not None:
        hosts.given_back()
