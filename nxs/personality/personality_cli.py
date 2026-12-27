# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A personality on a pod and on the host. A pod's `upload` program, `nxs
<pod> run upload <name>`, resolves its argument as the package discovery
orders it (`nxs.discovery.source`), compiles what needs compiling, and
lands a click personality in the VM or a cam personality in the pod's
CAMERA socket. On the host, `nxs personality check|records`
(`nxs.personality.cli`) judge and print personalities, and `nxs install
<directory>` installs one; `nxs describe <pod>` names what each store socket
of a pod holds."""

from __future__ import annotations

import errno
import hashlib
import os
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.personality.client import STALE_PEEKS, DeviceRefused, SupportsSocketPeek, peek_socket, save_removing_first
from nxs.discovery import IMAGE_SUFFIX, MODELS_DIR
from nxs.discovery.source import (FORM_CAM, FORM_IMAGE, CompileFailed, ResolveError, Source, class_in,
                                  compile_source, resolve)
from nxs.image import MODEL_NAMES, ExecutionModel, parse_trailer, peek_format, trailer_bytes
from nxs.image_program import load

#: The store socket that holds a pod's camera personality.
CAMERA = NxsMap.StoreSocket.CAMERA

#: The namespace the release's compile loads an NXS Hub pack under, apart from the packs the tool runs.
PACKS = "nxs_release_packs"
#: An NXS Hub pack's two blocks, each a module that compiles its own program (`compiled`).
BLOCK_MODULES = ("deserializer", "source")

#: Who runs an image a pod's store never takes: a schedule runs on the node
#: that owns its bus, and a pod stores a loop and entries alone.
RUNS_ELSEWHERE = {ExecutionModel.SCHEDULE: "the owner of its bus runs it (nxs compose)"}


# ── compile ──────────────────────────────────────────────────────────

def parse_config(pairs) -> Dict[str, Any]:
    """`KEY=VALUE` flags to a config dict (integers where they parse)."""
    config: Dict[str, Any] = {}
    for kv in pairs or []:
        if "=" not in kv:
            raise CompileFailed(f"Invalid config: {kv} (expected key=value)", stderr=False)
        k, v = kv.split("=", 1)
        try:
            config[k] = int(v)
        except ValueError:
            config[k] = v
    return config


def config_keys(cls, compiled) -> set:
    """The configuration keys a compile takes: the personality's parameters
    but the gate row, the sampling's on and off, and `sample_rate`, `bus`
    and, for a loop triggered from its configuration, `trigger`."""
    allowed = {p.name for p in compiled.params if p.kind != "gate"}
    allowed.update(("sample_rate", "bus"))
    for attr_name in dir(cls):
        fn = getattr(cls, attr_name)
        if (callable(fn) and getattr(fn, "_measure_loop", False)
                and getattr(fn, "_trigger", "") == "from_config"):
            allowed.add("trigger")
            break
    return allowed


def _compile(source: Source, config: Dict[str, Any]):
    """`compile_source` under the flags' configuration, a key the
    personality does not take refused by name, and a mount rotation its
    vectors do not take (`turned`)."""
    from nxs.personality.dsl.fields import CompileError, turned

    compiled, img = compile_source(source, config)
    allowed = config_keys(source.driver_cls, compiled)
    unknown = set(config) - allowed
    if unknown:
        raise CompileFailed(f"Unknown config keys: {', '.join(sorted(unknown))}\n"
                            f"Valid: {', '.join(sorted(allowed))}", stderr=False)
    try:
        turned(compiled)
    except CompileError as refused:
        raise CompileFailed(str(refused)) from None
    return compiled, img


def admitted_image(token: str, params=None) -> Tuple[Optional[Any], bytes]:
    """`(compiled, image)` as an upload of `token` sends it: the personality
    compiled with `params` (`KEY=VALUE`), or a precompiled image (`compiled`
    None), each admitted where it became an image (`nxs.image.admit`), and
    of a model an NXS Pod runs. CompileFailed names the refusal."""
    try:
        source = resolve(token)
    except ResolveError as e:
        raise CompileFailed(str(e)) from None
    if source.form == FORM_IMAGE:
        compiled, img, model, name = None, source.image, source.image_model, source.name
    else:
        compiled, img = _compile(source, parse_config(params))
        model, name = compiled.model, compiled.name
    if model in RUNS_ELSEWHERE:
        raise CompileFailed(f"{name} is a {MODEL_NAMES[model]}; {RUNS_ELSEWHERE[model]}, an NXS Pod never does")
    return compiled, img


def check_image(path: str, output: Optional[str]) -> int:
    """`nxs personality check <image>`: the precompiled image an upload admits, else the fact."""
    if output:
        print(f"error: {path} is already compiled; -o compiles a personality from its .py", file=sys.stderr)
        return 1
    try:
        _compiled, img = admitted_image(path)
    except CompileFailed as e:
        print(f"nxs personality: {e}", file=sys.stderr)
        return 1
    image = load(img)
    print(f"personality {image.name}: {MODEL_NAMES[image.model]} image · {len(img)} B")
    print(f"  ok — bench proof: nxs <nxs-pod> run upload {path}")
    return 0


def write_image(compiled, img: bytes, output: str) -> None:
    """The compiled `img` written to `output`, with the compile's report."""
    _report(compiled, img)
    with open(output, "wb") as fh:
        fh.write(img)
    print(f"Wrote {output}: {len(img)}B image")


def _report(compiled, img: bytes) -> None:
    print(f"Compiled {compiled.name}: {len(compiled.bytecode)}B bytecode, "
          f"{len(compiled.params)} parameters → {len(img)}B "
          f"{MODEL_NAMES[compiled.model]} image")
    if compiled.model == ExecutionModel.ENTRIES:
        from nxs.personality.dsl.compiled import compile_report
        print(compile_report(compiled))


# ── upload ───────────────────────────────────────────────────────────

_SOURCE_SUFFIXES = (".py", ".yaml", ".yml")


def cmd_upload(t, args) -> int:
    """`upload <name|file>`: compile and land a personality of either kind."""
    from nxs.suite.nodes import note_named_change

    note_named_change(args, t)
    token = getattr(args, "target", None) or args.personality
    # A compiled image has its parameters baked in: the flags that compile are
    # refused before the file is even read.
    if _params_on_an_image(token, args):
        print("error: --param applies only when compiling a personality from "
              "its .py; a compiled .nxs has its parameters baked in", file=sys.stderr)
        return 1
    try:
        source = resolve(token)
    except ResolveError as e:
        print(e.line(), file=sys.stderr if e.stderr else sys.stdout)
        return 1
    if source.form == FORM_IMAGE:
        return _upload_image(t, args, source)
    try:
        config = parse_config(getattr(args, "config", None))
        compiled, img = _compile(source, config)
    except CompileFailed as e:
        print(str(e), file=sys.stderr if e.stderr else sys.stdout)
        return 1
    _report(compiled, img)
    return _land(t, args, source, img, compiled.model, compiled.name, compiled)


def _params_on_an_image(token: str, args) -> bool:
    """Whether `--param` names values for a file that is no personality source."""
    return bool(os.path.isfile(token) and not token.lower().endswith(_SOURCE_SUFFIXES)
                and getattr(args, "config", None))


def _upload_image(t, args, source: Source) -> int:
    """Land a compiled image as it is; refused for a model an NXS Pod never runs."""
    if source.image_model in RUNS_ELSEWHERE:
        print(f"error: {source.path} is a {MODEL_NAMES[source.image_model]} image; "
              f"{RUNS_ELSEWHERE[source.image_model]}, an NXS Pod never does", file=sys.stderr)
        return 1
    print(f"Uploading {source.path}: {len(source.image)}B "
          f"{MODEL_NAMES[source.image_model]} image")
    return _land(t, args, source, source.image, source.image_model,
                 source.name, None)


def _land(t, args, source: Source, img: bytes, model: int, name: str, compiled) -> int:
    """Upload the image: a click personality runs, a cam personality lands in
    the CAMERA socket (refused on a transport that cannot save one), and the
    link's cache learns the facts file. A native head's personality is
    refused: the head serves its camera map in its own logic."""
    from nxs.camera import laws
    from nxs.personality.pod_cli import _upload_and_run
    from nxs.camera import trailer as cam_trailer

    if model in RUNS_ELSEWHERE:
        print(f"error: {name} is a {MODEL_NAMES[model]}; "
              f"{RUNS_ELSEWHERE[model]}, an NXS Pod never does", file=sys.stderr)
        return 1
    # The image passed its admission where it became one: a compile's, or the file's read
    # (`image_source`), so no byte of an image past its cap is sent.
    if model != ExecutionModel.ENTRIES:
        return _upload_and_run(t, img)
    try:
        trailer = compiled.trailer if compiled is not None else load(img).trailer
    except ValueError:
        trailer = []                # an image this tool cannot read: the pod judges it
    if cam_trailer.law_family(trailer) == laws.NATIVE:
        print(f"error: {name} is a native head's personality; the head programs its own "
              f"sensor and serves its camera map in its own logic, so an NXS Pod never runs it",
              file=sys.stderr)
        return 1
    if not _can_save(t):
        print("error: a cam personality runs from its store socket, and this transport "
              "cannot save one", file=sys.stderr)
        return 1
    occupied = _camera_occupied(t)
    if occupied is None:
        return 1
    t.upload_image(img)
    try:
        _save(t, occupied, name)
    except DeviceRefused as e:
        print(f"Save refused: {e}", file=sys.stderr)
        return 1
    print(f"Uploaded cam personality {name} to its camera socket; the camera "
          f"commands run it from there under the bus token.")
    _remember(args, source, img, compiled, CAMERA, name)
    return 0


def _save(t, occupied: bool, name: str) -> None:
    """Save the staged image into the CAMERA socket, `occupied` where the
    socket holds an image.

    The store writes a replacement beside the image it replaces. Where it
    refuses that with ENOSPC, the old image goes first
    (`save_removing_first`, the schedule's store rule too). DeviceRefused
    for any other refusal."""
    try:
        t.save()
        return
    except DeviceRefused as exc:
        if exc.code != errno.ENOSPC or not occupied:
            raise
    save_removing_first(t, CAMERA, lambda line: print(f"{name}: {line}", file=sys.stderr))


def _can_save(t) -> bool:
    return isinstance(t, SupportsSocketPeek) and hasattr(t, "save")


def _camera_occupied(t) -> Optional[bool]:
    """Whether the CAMERA socket holds an image, one the pod refuses to
    describe among them; None, with the line said, while a session holds
    the store."""
    try:
        info, busy = peek_socket(t, CAMERA)
    except DeviceRefused as exc:
        if exc.code not in STALE_PEEKS:
            raise
        return True
    if busy:
        print("store busy: a calibration procedure or firmware push holds "
              "the session", file=sys.stderr)
        return None
    return info is not None


def _remember(args, source: Source, img: bytes, compiled, socket: int, name: str) -> None:
    """Record the personality behind the addressed link in the state
    directory, when the command line names one."""
    from nxs.camera import pod_source
    from nxs.camera import trailer as cam_trailer
    from nxs.personality import records

    where = pod_place(args)
    if where is None:
        return
    root, node, _link = where
    trailer = trailer_bytes(compiled.trailer if compiled is not None
                            else load(img).trailer)
    try:
        facts = (source.facts if source.facts is not None
                 else cam_trailer.facts_from_trailer(trailer))
        params = records.param_map(parse_trailer(trailer))
    except (records.RecordError, ValueError):
        return                      # an image without the records: nothing to cache
    pod_source.cache_facts(root, node, facts, socket=socket,
                           crc=records.trailer_crc(trailer), params=params,
                           name=name, image_crc=zlib.crc32(img) & 0xFFFFFFFF,
                           nxs_hub=source.nxs_hub)


def pod_place(args):
    """The place of the NXS Pod the command names by its node (`args.pod`): the root of the current
    generation whose tree holds it, its node and the link it rides (`pod_source.place`); None for a pod
    the tool's flags address, or one no root holds."""
    from nxs.camera import pod_source

    node = getattr(args, "pod", None)
    return pod_source.place(node) if node else None


def write_manifest(directory: str, version: str, build: Optional[str] = None,
                   wheels: Optional[str] = None) -> Dict[str, Any]:
    """`manifest.yaml` in a personalities directory: the release's version
    and build; per `.nxs` file beside it its name, how its program runs, the
    sensor it drives, the image format, and the file's CRC-32; each module
    of the law families beside the images with its CRC-32; each node wheel
    in `wheels`, the assets' wheelhouse, with its distribution, the types
    its entry points name and its SHA-256; each model asset under `models/`
    with the SHA-256 a module personality names it by. Returns the manifest
    written."""
    import yaml

    from nxs.suite.write import TextDumper

    entries = [_image_entry(directory, entry) for entry in sorted(os.listdir(directory))
               if entry.endswith(IMAGE_SUFFIX)]
    laws = _law_entries(directory)
    manifest: Dict[str, Any] = {"version": str(version)}
    if build:
        manifest["build"] = str(build)
    if entries or wheels is None:
        manifest["personalities"] = entries
    if laws:
        manifest["laws"] = laws
    if wheels is not None:
        manifest["wheels"] = [_wheel_entry(path) for path in sorted(Path(wheels).glob("*.whl"))]
    models = _model_entries(directory)
    if models:
        manifest["models"] = models
    with open(os.path.join(directory, "manifest.yaml"), "w", encoding="utf-8") as fh:
        fh.write(yaml.dump(manifest, Dumper=TextDumper, sort_keys=False))
    return manifest


def _image_entry(directory: str, entry: str) -> Dict[str, Any]:
    """The manifest's record of the `.nxs` file `entry`: its name, model,
    format, seal and CRC-32, and for a cam personality the sensor and its
    mode count where its trailer carries the facts."""
    from nxs.camera import trailer as cam_trailer
    from nxs.personality import records

    with open(os.path.join(directory, entry), "rb") as fh:
        img = fh.read()
    major, minor, model, flags = peek_format(img)
    compiled = load(img)
    record: Dict[str, Any] = {
        "name": compiled.name, "file": entry,
        "model": MODEL_NAMES.get(model, str(model)),
        "format": f"{major}.{minor}", "sealed": bool(compiled.sealed),
        "crc32": f"0x{zlib.crc32(img) & 0xFFFFFFFF:08x}"}
    if model == ExecutionModel.ENTRIES:
        try:
            facts = cam_trailer.facts_from_trailer(trailer_bytes(compiled.trailer))
        except (records.RecordError, ValueError):
            pass
        else:
            record["sensor"] = facts.compatible
            record["modes"] = len(cam_trailer.mode_values(facts))
    return record


def _law_entries(directory: str) -> List[Dict[str, str]]:
    """Each module of the law families in `directory` with its CRC-32."""
    from nxs.discovery import is_family

    laws = []
    for family in sorted(p for p in Path(directory).iterdir() if is_family(p)):
        for module in sorted(family.glob("*.py")):
            laws.append({"family": family.name, "file": f"{family.name}/{module.name}",
                         "crc32": f"0x{zlib.crc32(module.read_bytes()) & 0xFFFFFFFF:08x}"})
    return laws


def _model_entries(directory: str) -> List[Dict[str, str]]:
    """Each model asset under `models/` with the SHA-256 a module personality names it by."""
    return [{"name": path.stem, "file": f"{MODELS_DIR}/{path.name}",
             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in sorted((Path(directory) / MODELS_DIR).glob("*")) if path.is_file()]


def _wheel_entry(path: Path) -> Dict[str, Any]:
    """A node wheel as the assets' manifest lists it: its file, its
    distribution, the types its entry points name, and its SHA-256."""
    import zipfile

    from nxs import packages

    with zipfile.ZipFile(path) as wheel:
        dist = packages.wheel_distribution(wheel)
        name = dist.metadata["Name"]
        types = sorted(ep.name for ep in dist.entry_points if ep.group == packages.GROUP)
    return {"file": path.name, "name": name, "types": types,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def compile_images(cam_root: str, nxs_hub_root: str, out_dir: str) -> List[str]:
    """Compile every cam personality under `cam_root` that ships a behaviour
    class, and every NXS Hub pack's programs under `nxs_hub_root`, into
    `<out_dir>/<name>.nxs`; returns the names built."""
    os.makedirs(out_dir, exist_ok=True)
    built = []
    for name, image in [*_cam_images(Path(cam_root)), *_pack_images(Path(nxs_hub_root))]:
        with open(os.path.join(out_dir, f"{name}{IMAGE_SUFFIX}"), "wb") as fh:
            fh.write(image)
        built.append(name)
    return built


def _cam_images(root: Path) -> List[Tuple[str, bytes]]:
    """`(name, image)` of each cam personality under `root` with a behaviour class beside its facts, in
    name order: a directory whose `<name>.yaml` names a sensor's role, one that does not parse passed
    over. A physics module beside the facts (a head the host programs) defines no class and compiles
    to no image."""
    from nxs.discovery import source

    found = []
    for directory in sorted(root.iterdir()) if root.is_dir() else []:
        if source._role(directory) != source.SENSOR_ROLE:
            continue
        facts = source.cam_facts(directory)
        path = source.behaviour(facts)
        driver_cls = class_in(str(path), directory.name) if path is not None else None
        if driver_cls is not None:
            personality = Source(FORM_CAM, "registry", directory.name, path=str(path), driver_cls=driver_cls,
                                 facts=facts)
            found.append((directory.name, compile_source(personality, {})[1]))
    return found


def _pack_images(root: Path) -> List[Tuple[str, bytes]]:
    """`(name, image)` of each program the NXS Hub packs at `root` (a pack, or a directory of packs)
    compile: each block's own (`deserializer.compiled`, `source.compiled`), by its program's name in
    lower case, the name a personality resolves by (`discovery.source.resolve`). A pack is the package
    of its two blocks, loaded from `root` whatever the interpreter's own packs are."""
    import importlib

    from nxs import discovery

    children = sorted(root.iterdir()) if root.is_dir() else []
    packs = [root] if (root / "deserializer.py").is_file() else \
        [child for child in children if (child / "deserializer.py").is_file()]
    found = []
    for pack in packs:
        package = discovery.load_module(f"{PACKS}.{pack.name}", pack)
        for block in BLOCK_MODULES:
            image = importlib.import_module(f"{package.__name__}.{block}").compiled()
            found.append((load(image).name.lower(), image))
    return found
