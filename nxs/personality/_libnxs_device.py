# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The binding of libnxs-pod, the client of the NXS Device Interface, over
the library's C ABI (`nxs_device.h`): where the library is and its one load.
The pod block's description names it (`nxs.device_library`). The slices
that call it declare their signatures with it: the pod client
(`nxs.personality._libnxs_abi`), a door (`nxs.personality._libnxs_map`) and a Cyphal link
(`nxs.personality._libnxs_cyphal`). The library links libnxs, which is loaded first. It
is also the runner library of a graph's pod doors, which `load_runners`
loads into libnxs with the camera family's runner library beside it, the
runner of a graph's camera blocks (`nxs.camera._libnxs_camera`).

The library is found at `$NXS_LIBNXS_POD`, then by the description's name
beside libnxs, so one build's libraries run together, then at the
description's own path. A host where it is not there, or does not load,
runs no pod, no door and no graph's device block: `refusal` is the fact
and its next steps, which every action that reaches a device prints before
it opens a bus."""

from __future__ import annotations

import ctypes
import errno
import functools
import os
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple

from nxs import _libnxs as _base
from nxs import device_library, packages

ENV = "NXS_LIBNXS_POD"
#: The step that names the library by its path.
_NAMED = f"{ENV}=<path to libnxs-pod>"
#: The install of the family wheel that carries libnxs-pod, as the user installs it.
_POD_INSTALL = "nxs install personality (the personality family's wheel carries libnxs-pod)"
#: The camera family's entry point module: a host it is installed on runs its blocks with libnxs-camera.
CAMERA_FAMILY = "nxs.camera.family"
#: The personality family's entry point module: a host it is installed on reaches a device with libnxs-pod.
PERSONALITY_FAMILY = "nxs.personality.family"

_lib: Optional[ctypes.CDLL] = None
#: The signatures of the library's calls; the module that uses them registers itself.
_DECLARERS: list = []
#: Held while the library loads and while it loads into libnxs: each is recorded only once it returned.
_loading = threading.Lock()


def find(env: str, name: str) -> Path:
    """Where the runner library `name` is, or LibraryMissing: at `$env`
    alone where it names one, else beside libnxs, so one build's libraries
    run together, else in the package's `_lib` directory, where its
    family's wheel carries it."""
    named = os.environ.get(env)
    if named:
        # A named library is the only candidate, as libnxs's is.
        if Path(named).is_file():
            return Path(named)
        raise _base.LibraryMissing(f"{env} names {named}, which is not there")
    candidates = [_base.library_path().parent / name, Path(device_library.library_path(name))]
    for path in candidates:
        if path.is_file():
            return path
    raise _base.LibraryMissing(f"{name} not found (looked at {', '.join(map(str, candidates))})")


#: Where the library is, or LibraryMissing: also when libnxs, which it links,
#: is not installed for this platform.
library_path = functools.partial(find, ENV, device_library.RUNNER_LIBRARY)


def _camera():
    """The binding of the camera family's runner library, read where a refusal, the libraries or the
    runner load first asks for it. None where the camera family's package does not import, a host that
    runs no camera block."""
    try:
        from nxs.camera import _libnxs_camera
    except ImportError:
        return None

    return _libnxs_camera


def refusal() -> Optional[Tuple[str, Tuple[str, ...]]]:
    """Why no action reaches a device on this host: `(fact, next steps)`
    of the library that is not where the tool looks or does not load, None
    where each library the host needs loads. libnxs comes first, the
    executor the runner libraries link, then libnxs-pod, where the
    personality family is installed (`PERSONALITY_FAMILY`), then
    libnxs-camera, which runs a port's camera blocks, where the camera family
    is installed (`CAMERA_FAMILY`). A host with the personality family alone
    reaches a Click with libnxs and libnxs-pod, and the kernel with no
    shipped family runs its graphs on libnxs alone."""
    try:
        beside = _base.library_path().parent / device_library.RUNNER_LIBRARY
    except _base.LibraryMissing as exc:
        return str(exc), _base.steps()
    if PERSONALITY_FAMILY not in packages.families():
        return None
    try:
        path = library_path()
    except _base.LibraryMissing:
        return _absent(beside)
    try:
        _load()
    except OSError as exc:
        return f"libnxs-pod at {path} does not load ({exc})", (_POD_INSTALL, _NAMED)
    binding = _camera() if CAMERA_FAMILY in packages.families() else None
    return binding.camera_refusal() if binding is not None else None


def _absent(beside: Path) -> Tuple[str, Tuple[str, ...]]:
    """The fact and the next steps of a runner library that is not where the
    tool looks: a variable that names a missing file is the variable's to
    mend, and a library absent beside libnxs is the personality family's
    wheel's, which carries it."""
    env = os.environ.get(ENV)
    if env:
        return (f"libnxs-pod is not at {env}, the path {ENV} names",
                (f"unset {ENV}: the tool takes the library beside libnxs", _NAMED))
    return f"libnxs-pod is not at {beside}, beside libnxs", (_POD_INSTALL, _NAMED)


def libraries() -> Dict[str, Optional[str]]:
    """The libraries the tool runs on this host, each at its path, None for
    one that is not installed: libnxs, the executor, libnxs-pod, the runner
    library of the NXS Device Interface's blocks, and libnxs-camera, the
    runner library of the camera blocks."""
    binding = _camera()
    camera = binding.camera_library_path if binding is not None else None
    found: Dict[str, Optional[str]] = {}
    for name, where in (("libnxs", _base.library_path), ("libnxs-pod", library_path), ("libnxs-camera", camera)):
        try:
            found[name] = str(where()) if where is not None else None
        except _base.LibraryMissing:
            found[name] = None
    return found


def _load() -> ctypes.CDLL:
    global _lib
    with _loading:
        if _lib is None:
            # libnxs first: the library resolves its calls into the copy the
            # tool runs.
            _base._load()
            lib = ctypes.CDLL(str(library_path()))
            for declare in _DECLARERS:
                declare(lib)
            _lib = lib
        return _lib


#: Whether the library's load into libnxs was tried, and why it failed.
_runners: list = [False, None]


def load_runners() -> Optional[str]:
    """Load the library into libnxs as the runner library of a graph's pod
    doors, and the camera family's beside it as the runner library of its
    camera blocks (`nxs_runners_load`), once a process, before the first run
    of a graph image. None once both are loaded, else why one is not, with
    the next step. A host without them still runs a graph of the executor's
    own blocks, and libnxs refuses a graph that names a pod or a camera
    block by the block and the kind."""
    with _loading:
        if not _runners[0]:
            reason = _load_runners()
            _runners[:] = [True, reason]
        return _runners[1]


def _load_runners() -> Optional[str]:
    try:
        path = library_path()
    except _base.LibraryMissing:
        # The fact and the steps of every action's refusal (`refusal`), in one line.
        fact, steps = _absent(_base.library_path().parent / device_library.RUNNER_LIBRARY)
        return f"{fact}; {', or '.join(steps)}"
    reason = _load_runner(path, (_POD_INSTALL, _NAMED))
    if reason is not None:
        return reason
    binding = _camera()
    if binding is None:
        return None
    try:
        camera = binding.camera_library_path()
    except _base.LibraryMissing as exc:
        return f"{exc}; {', or '.join((binding.CAMERA_INSTALL, binding.CAMERA_NAMED))}"
    return _load_runner(camera, (binding.CAMERA_INSTALL, binding.CAMERA_NAMED))


def _load_runner(path: Path, steps: Tuple[str, str]) -> Optional[str]:
    """Load one runner library into libnxs: None, else why it did not
    load, with the next `steps`: its family's install and the variable
    that names it."""
    lib = _base._load()
    lib.nxs_runners_load.restype = ctypes.c_int
    lib.nxs_runners_load.argtypes = [ctypes.c_char_p]
    rc = lib.nxs_runners_load(str(path).encode())
    if rc == -errno.EEXIST:
        # Two builds meet: a library loaded first serves a runner name this one serves.
        # The camera install takes the personality family's wheel with it, both from one release.
        return (f"{path}: a runner library loaded before it serves one of its runner names, as a libnxs-pod "
                f"of an earlier build serves door; nxs install camera, which installs the personality "
                f"family's wheel with it, so libnxs-pod and libnxs-camera come from one build")
    if rc != 0:
        # A library there that does not load is of another build: the steps `refusal` names for it.
        return (f"{path}: {load_fact(str(path), rc)} loading it into libnxs; "
                f"{', or '.join(steps)}")
    return None


def load_fact(library: str, rc: int) -> str:
    """What libnxs's refusal `rc` of a library load says of `library`. A
    path answers `ENOENT` for no file and `ENOEXEC` for one that does not
    load. A bare name answers `ENOENT` for both, since the dynamic linker
    searches for it, so the fact names both."""
    if rc == -errno.ENOENT and "/" not in library:
        return "the dynamic linker finds no library of the name, or one that does not load"
    return os.strerror(-rc)
