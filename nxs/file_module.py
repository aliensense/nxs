# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A module loaded from its file: a script or a tool that sits outside every
package, read by its path."""

import importlib.util
import sys
from pathlib import Path


def load_file(path: Path, name: str, register: bool = False):
    """The module of the Python file `path`, run under `name`. `register`
    enters it in `sys.modules` before it runs, so a dataclass of it finds
    its module."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    if register:
        sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
