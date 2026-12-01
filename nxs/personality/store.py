# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The personality store's install, which `nxs install <directory>` runs through the personality family's
directory installer: a personality located on disk, read, checked and copied flat into the store as
`<store>/<name>/`, with the law family that sits beside a cam personality. A click personality is `<name>.py`
beside `<name>.yaml`; a cam personality is `<name>.yaml`, `<name>.py` and its `blobs/`. A cam personality's
install is refused where another store directory holds its sensor (`holder`) or its name hides a shipped
personality (`hiding`)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from nxs import discovery
from nxs.discovery import CAM, CLICK, load_source


@dataclass
class Personality:
    name: str
    kind: str
    yaml_path: str
    py_path: Optional[str]
    root: Optional[str]      # the directory form's directory, if any
    doc: dict
    tmp_root: Optional[str] = None   # a tarball's extraction directory, removed by the command


class PersonalityError(Exception):
    """A personality the tool cannot read as one; the message names why."""


def _refusing(command):
    """A `nxs personality` command refuses with one line on stderr, never a
    traceback."""
    def run(*args):
        try:
            return command(*args)
        except PersonalityError as e:
            print(f"nxs personality: {e}", file=sys.stderr)
            return 1
    run.__name__ = command.__name__
    run.__doc__ = command.__doc__
    return run


# ── locating and reading ─────────────────────────────────────────────

def locate(path: str) -> Personality:
    """The personality at `path`: a directory, one file of a pair, or a
    tarball holding one directory."""
    if not os.path.exists(path):
        raise PersonalityError(f"{path}: no such file or directory")
    if os.path.isfile(path) and (path.endswith(".tar.gz") or path.endswith(".tgz")):
        return _locate_tarball(path)
    if os.path.isdir(path):
        yaml_path = _yaml_in(path)
        return _read(yaml_path, root=path)
    stem, ext = os.path.splitext(path)
    if ext not in (".py", ".yaml"):
        raise PersonalityError(f"{path}: a personality is a directory, a .py or .yaml of "
                         f"a pair, or a .tar.gz")
    return _read(stem + ".yaml", root=None)


def _yaml_in(directory: str) -> str:
    base = os.path.basename(os.path.normpath(directory))
    named = os.path.join(directory, f"{base}.yaml")
    if os.path.exists(named):
        return named
    found = sorted(f for f in os.listdir(directory) if f.endswith(".yaml")
                   and f != "nxs-hub.yaml")
    if len(found) != 1:
        raise PersonalityError(f"{directory}: expected {base}.yaml (one facts file); "
                               f"found {found or 'none'}")
    return os.path.join(directory, found[0])


def _locate_tarball(path: str) -> Personality:
    """The personality inside a tarball, extracted into a directory the command
    that asked removes again (`Personality.tmp_root`); a refusal removes it here."""
    tmp = tempfile.mkdtemp(prefix="nxs-personality-")
    try:
        with tarfile.open(path) as tar:
            members = tar.getmembers()
            for member in members:
                # Regular files and directories inside the archive's own tree only:
                # a link or a device entry could write outside the extraction dir.
                if member.name.startswith("/") or ".." in member.name.split("/"):
                    raise PersonalityError(f"{path}: refuses to extract {member.name}")
                if not (member.isfile() or member.isdir()):
                    raise PersonalityError(f"{path}: refuses to extract {member.name} "
                                     f"(not a regular file or directory)")
            try:
                tar.extractall(tmp, members=members, filter="data")
            except TypeError:              # a Python without tar filters
                tar.extractall(tmp, members=members)
        dirs = [d for d in sorted(os.listdir(tmp)) if os.path.isdir(os.path.join(tmp, d))]
        if len(dirs) != 1:
            raise PersonalityError(f"{path}: expected one personality directory at the top, "
                             f"found {dirs or 'none'}")
        personality = locate(os.path.join(tmp, dirs[0]))
    except PersonalityError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except (tarfile.TarError, OSError, EOFError) as e:
        # A corrupt or truncated archive is a refusal, not a traceback.
        shutil.rmtree(tmp, ignore_errors=True)
        raise PersonalityError(f"{path}: not a readable tar.gz: {e}") from None
    personality.tmp_root = tmp
    return personality


def discard(personality: Personality) -> None:
    """Remove a tarball's extraction directory once the command is done."""
    if personality.tmp_root:
        shutil.rmtree(personality.tmp_root, ignore_errors=True)
        personality.tmp_root = None


#: A click personality is a Python module name; a cam personality is an NXS Hub chip
#: name, which is also the directory name the loader expects.
_POD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CAMERA_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def _read(yaml_path: str, root: Optional[str]) -> Personality:
    if not os.path.exists(yaml_path):
        raise PersonalityError(f"{yaml_path}: missing (a personality is a .py beside its .yaml)")
    try:
        with open(yaml_path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    except yaml.YAMLError as e:
        raise PersonalityError(f"{yaml_path}: not valid YAML: {e}") from None
    except OSError as e:
        raise PersonalityError(f"{yaml_path}: {e.strerror}") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict):
        raise PersonalityError(f"{yaml_path}: expected a mapping with a meta: block")
    name = os.path.splitext(os.path.basename(yaml_path))[0]
    kind = kind_of(doc, yaml_path)
    pattern = _POD_NAME if kind == CLICK else _CAMERA_NAME
    if not pattern.fullmatch(name):
        raise PersonalityError(f"{yaml_path}: {name!r} is not a {kind} personality name "
                         f"({pattern.pattern})")
    py_path = os.path.splitext(yaml_path)[0] + ".py"
    return Personality(name=name, kind=kind, yaml_path=yaml_path,
                 py_path=py_path if os.path.exists(py_path) else None,
                 root=root, doc=doc)


def kind_of(doc: dict, where: str) -> str:
    """`meta.kind`, or the kind the facts' shape implies (`discovery.kind_of`)."""
    try:
        return discovery.kind_of(doc, where)
    except ValueError as e:
        raise PersonalityError(str(e)) from None


# ── check ────────────────────────────────────────────────────────────

def findings(personality: Personality) -> List[str]:
    """What is wrong with a personality, empty when it is sound."""
    if personality.kind == CLICK:
        problems = _pod_findings(personality)
    else:
        problems = _camera_findings(personality)
    if not problems:
        from nxs.personality.probe import signature_findings

        problems = signature_findings(personality)
    return problems


def _pod_findings(personality: Personality) -> List[str]:
    from nxs.personality.dsl.facts import load_facts_file

    try:
        doc = load_facts_file(personality.yaml_path)
    except ValueError as e:
        return [str(e)]
    problems = _named_findings(personality, doc)
    if personality.py_path is None:
        problems.append(f"{personality.name}.py: missing beside {personality.yaml_path}")
        return problems
    cls, refused = _personality_class(personality)
    if refused is not None:
        return problems + [refused]

    return problems + _model_findings(personality, cls) + _compile_findings(personality, cls)


def _named_findings(personality: Personality, doc: dict) -> List[str]:
    """The finding of a facts file whose `meta.personality` names another personality than its file."""
    declared = (doc.get("meta") or {}).get("personality")
    if declared != personality.name:
        return [f"{personality.yaml_path}: meta.personality is {declared!r}, "
                f"the file is {personality.name}"]
    return []


def _personality_class(personality: Personality):
    """`(class, None)` for the one ClickPersonality subclass the personality's module defines, else
    `(None, finding)`: the module does not import, or defines another count of them."""
    from nxs.personality.dsl.base import ClickPersonality

    try:
        mod = load_source(f"nxs_local_drivers.{personality.name}", personality.py_path)
    except Exception as e:
        return None, f"{personality.py_path}: import failed: {e}"
    classes = [obj for obj in vars(mod).values()
               if isinstance(obj, type) and issubclass(obj, ClickPersonality)
               and obj.__module__ == mod.__name__]
    if len(classes) != 1:
        return None, (f"{personality.py_path}: expected one ClickPersonality "
                      f"subclass, found {len(classes)}")
    return classes[0], None


def _compile_findings(personality: Personality, cls) -> List[str]:
    """The finding of each bus the class compiles for (its `BUSES`, else its default) that does not compile."""
    buses = tuple(getattr(cls, "BUSES", None) or ())
    configs = [{"bus": b} for b in buses] if len(buses) > 1 else [{}]

    return [found for config in configs if (found := _compile_finding(personality, cls, config)) is not None]


def _compile_finding(personality: Personality, cls, config: dict) -> Optional[str]:
    """The finding of `config` where the class does not compile with it, None where it does."""
    from nxs.personality.dsl.errors import CompileError

    try:
        cls().compile(dict(config))
    except CompileError as e:
        return (f"{personality.py_path}: {config or 'default'} does not "
                f"compile: {e}")
    except Exception as e:             # noqa: BLE001
        # A user personality can raise anything while it is traced; that is a
        # finding against the personality, never a traceback out of the command.
        return (f"{personality.py_path}: {config or 'default'} does not "
                f"compile: {type(e).__name__}: {e}")
    return None


def _model_findings(personality: Personality, cls) -> List[str]:
    """The model asset a personality names (`MODEL`), which the installed
    assets carry with the bytes its SHA-256 names: a personality whose model
    is absent does not run (SW-34)."""
    from nxs.personality.dsl.fields import Model

    model = getattr(cls, "MODEL", None)
    if not isinstance(model, Model):
        return []
    carried = discovery.installed_model(str(model.name))
    if carried is None:
        return [f"{personality.py_path}: names the model {model.name}, which the installed assets "
                f"do not carry (nxs install)"]
    if carried["sha256"] != model.sha256:
        return [f"{personality.py_path}: names the model {model.name} {model.sha256[:12]}, and the "
                f"installed assets carry {model.name} {carried['sha256'][:12]}, another model "
                f"(nxs install)"]
    return []


def _camera_findings(personality: Personality) -> List[str]:
    from nxs import schemas

    problems = schemas.findings(personality.doc, schemas.CAM_PERSONALITY,
                                where=personality.yaml_path)
    meta = personality.doc.get("meta") or {}
    if meta.get("role") != "SEN":
        problems.append(f"{personality.yaml_path}: a cam personality is a sensor "
                        f"(meta.role: SEN), got {meta.get('role')!r}")
    if personality.py_path is None:
        problems.append(f"{personality.name}.py: missing beside {personality.yaml_path} "
                        f"(the behaviour the NXS Pod runs)")
    else:
        # The behaviour compiles inside the NXS Hub's context at upload; here the
        # file is checked to be a Python module before it is installed.
        try:
            compile(open(personality.py_path, encoding="utf-8").read(), personality.py_path, "exec")
        except (SyntaxError, OSError, ValueError) as e:
            problems.append(f"{personality.py_path}: does not compile: {e}")
    here = os.path.dirname(personality.yaml_path)
    for mode, table in sorted(_mode_tables(personality.doc).items()):
        if not os.path.exists(os.path.join(here, table)):
            problems.append(f"{table}: the table of mode {mode}, missing beside "
                            f"{personality.yaml_path}")
    blob_dir = os.path.join(here, "blobs")
    for name in sorted(_referenced_blobs(personality.doc)):
        blob_path = os.path.join(blob_dir, f"{name}.blob.yaml")
        if not os.path.exists(blob_path):
            problems.append(f"blobs/{name}.blob.yaml: referenced by a mode, missing")
            continue
        try:
            with open(blob_path, encoding="utf-8") as fh:
                blob = yaml.safe_load(fh)
        except (yaml.YAMLError, OSError) as e:
            problems.append(f"blobs/{name}.blob.yaml: {e}")
            continue
        problems.extend(schemas.findings(blob, schemas.BLOB,
                                         where=f"blobs/{name}.blob.yaml"))
    if not problems and personality.py_path is not None:
        problems.extend(_behaviour_findings(personality))
    return problems


def _behaviour_findings(personality: Personality) -> List[str]:
    """The refusal of a behaviour class that loads alone, traced as the pod
    runs it (a probe that writes). A module that imports only inside its NXS
    Hub's context is judged at upload."""
    from nxs.camera.dsl import CamPersonality
    from nxs.personality.dsl.errors import CompileError
    from nxs.discovery import source as personality_source

    try:
        cls = personality_source.class_in(personality.py_path, personality.name)
    except personality_source.ResolveError:
        return []
    if cls is None or not issubclass(cls, CamPersonality):
        return []
    try:
        cls().compile({})
    except CompileError as e:
        return [f"{personality.py_path}: {e}"]
    except Exception as e:             # noqa: BLE001
        # A traced class can raise anything; that is a finding, never a traceback.
        return [f"{personality.py_path}: does not compile: {type(e).__name__}: {e}"]
    return []


def _mode_tables(doc: dict) -> Dict[str, str]:
    """The table file each offered mode names."""
    return {str(name): str(mode["table"])
            for name, mode in (doc.get("modes") or {}).items()
            if isinstance(mode, dict) and mode.get("table")}


def _bench(personality: Personality) -> str:
    """The bring-up of a cam personality: a camera node of its type, the
    compose and the port's verified rate."""
    meta = personality.doc.get("meta") or {}
    return (f"a camera node of type {meta.get('compatible') or personality.name}, then nxs compose "
            f"and nxs describe <port>")


def _referenced_blobs(doc: dict) -> set:
    """The blob names a camera facts file's modes name: `blobs`, `final_blob`,
    `final_blob_primary`, and both `<solo_blob>_linkA` / `_linkB` halves."""
    names = set()
    for mode in (doc.get("modes") or {}).values():
        if not isinstance(mode, dict):
            continue
        names.update(str(b) for b in (mode.get("blobs") or []))
        for key in ("final_blob", "final_blob_primary"):
            if mode.get(key):
                names.add(str(mode[key]))
        if mode.get("solo_blob"):
            names.update(f"{mode['solo_blob']}_link{link}" for link in "AB")
    return names


def describe(personality: Personality) -> str:
    meta = personality.doc.get("meta") or {}
    if personality.kind == CLICK:
        params = [p.get("name") for p in personality.doc.get("params") or []
                  if isinstance(p, dict)]
        return (f"personality {personality.name}: click · parameters "
                f"{', '.join(str(p) for p in params) or 'none'}")
    modes = list((personality.doc.get("modes") or {}).keys())
    return (f"personality {personality.name}: cam · {meta.get('compatible')} · "
            f"{len(modes)} mode(s)")


# ── install ──────────────────────────────────────────────────────────

@_refusing
def install(path: str) -> int:
    """`nxs install <directory>`: check the personality at `path` and copy it
    into the store, with the law family that sits beside a cam personality.
    0 when installed, 1 with the findings or the refusal said."""
    personality = locate(path)
    try:
        return _install(personality)
    finally:
        discard(personality)


def holder(name: str, compatible: Optional[str]) -> Optional[Path]:
    """The store directory on the search path (`discovery.cam_roots`) that describes `compatible` for a
    personality other than `name`: on a host a compatible names one personality, so a second would never
    run. None where none does, or the search path does not read."""
    from nxs.discovery import source

    found = _searched() if compatible else None
    return next((d for d in found or () if d.name != name and source.in_store(d)
                 and source._sensor(d) == compatible), None)


def hiding(store: str, name: str, compatible: Optional[str]) -> Optional[str]:
    """The fact a store directory `name` describing `compatible` would state, the refusal of an install
    that makes it: the shipped personality of that name it hides, the first directory of the name outside
    the store, else the sealed image of the name, where it describes another compatible. None where it
    hides nothing, or the search path does not read."""
    from nxs.discovery import source

    found = _searched() if compatible else None
    if found is None:
        return None
    shipped = next((d for d in found if d.name == name and not source.in_store(d)), None)
    try:
        hidden = source.cam_facts(shipped) if shipped is not None else _sealed_named(name)
    except Exception:        # noqa: BLE001 (another release's store, facts that do not parse)
        return None
    if hidden is None or hidden.compatible == compatible:
        return None
    return (f"{Path(store) / name} describes {compatible} and hides the shipped {hidden.name} "
            f"for {hidden.compatible} by name")


def _searched() -> Optional[List[Path]]:
    """Every cam personality directory on the search path (`discovery.cam_roots`), root by root in name
    order, one an earlier root hides by name among them: `<name>/<name>.yaml` whose `meta.role` is a
    sensor's. None where the search path does not read."""
    from nxs.discovery.source import SENSOR_ROLE

    def role(path: Path) -> Optional[str]:
        try:
            doc = yaml.safe_load(path.read_text())
        except (OSError, yaml.YAMLError):
            return None
        meta = doc.get("meta") if isinstance(doc, dict) else None
        return meta.get("role") if isinstance(meta, dict) else None

    try:
        roots = discovery.cam_roots()
    except discovery.PackageError:
        return None
    return [child for root in roots if root.is_dir() for child in sorted(root.iterdir())
            if role(child / f"{child.name}.yaml") == SENSOR_ROLE]


def _sealed_named(name: str):
    """The facts of the sealed image named `name`, None for none or a store of another release."""
    from nxs.discovery import source

    if discovery.store_refusal() is not None:
        return None
    return next((f for f in source.sealed_facts() if f.name == name), None)


def _install(personality: Personality) -> int:
    problems = findings(personality)
    if problems:
        print(describe(personality))
        for problem in problems:
            print(f"  {problem}")
        return 1
    store = discovery.PERSONALITY_DIR
    escalate = _escalates(store)
    _refuse_clash(store, personality)
    nxt = (f"nxs <nxs-pod> run upload {personality.name}" if personality.kind == CLICK
           else _bench(personality))
    # The law family a cam personality names rides along from beside it.
    family = _family_beside(personality)
    if family is not None:
        _place(store, family.name, escalate, lambda stage: shutil.copytree(
            family, stage, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")))
    dest = _place(store, personality.name, escalate, lambda stage: _copy_files(personality, stage))
    beside = f" with the {family.name} law family" if family is not None else ""
    print(f"installed {personality.name} ({personality.kind}){beside} into {dest}; next: {nxt}")
    return 0


def _escalates(store: str) -> bool:
    """Whether the install fills `store` through sudo. The store is system-wide and root-owned; a store the
    user cannot write is filled through sudo, staged in a temporary directory. PersonalityError where root
    cannot write it either."""
    escalate = not _store_writable(store) and os.geteuid() != 0
    if not escalate and not _store_writable(store):
        raise PersonalityError(f"{store} is not writable")
    return escalate


def _refuse_clash(store: str, personality: Personality) -> None:
    """PersonalityError where another store directory describes the personality's compatible, or the
    install would hide a shipped personality of its name (`hiding`)."""
    compatible = (personality.doc.get("meta") or {}).get("compatible")
    held = holder(personality.name, compatible)
    if held is not None:
        raise PersonalityError(f"{held} describes {compatible}, and {personality.name} describes it too: "
                               f"remove {held}, or give {personality.name} a compatible of its own "
                               f"(meta.compatible in {personality.name}.yaml)")
    hides = hiding(store, personality.name, compatible)
    if hides is not None:
        raise PersonalityError(f"{hides}: rename it before you install it")


def _place(store: str, name: str, escalate: bool, fill) -> str:
    """Stage `name` with `fill(stage)` and swap it into the store whole, so a
    reinstall never merges into what was there; returns its path."""
    dest = os.path.join(store, name)
    stage = tempfile.mkdtemp(prefix=f".{name}.", dir=None if escalate else store)
    try:
        fill(stage)
        if escalate:
            _place_as_root(stage, store, dest)
        else:
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            os.replace(stage, dest)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return dest


def _family_beside(personality: Personality) -> Optional[Path]:
    """The law family directory a cam personality's facts name, where it sits
    beside the personality's own directory in its tree; None otherwise."""
    from nxs.discovery import is_family

    chip = str((personality.doc.get("meta") or {}).get("chip") or "")
    if personality.kind != CAM or not chip:
        return None
    family = Path(personality.yaml_path).resolve().parent.parent / chip
    return family if is_family(family) else None


def _store_writable(store: str) -> bool:
    """Whether this user can write the store, creating it when absent."""
    if not os.path.isdir(store):
        try:
            os.makedirs(store)
        except OSError:
            return False
    return os.access(store, os.W_OK)


def _place_as_root(stage: str, store: str, dest: str) -> None:
    """Put a staged personality into a root-owned store through sudo (a terminal is
    asked for the password, elsewhere sudo refuses); the copy lands root-owned."""
    from nxs.install.privileged import as_root

    # The copy and the ownership change land on a sibling first, so a
    # failure in either leaves the installed personality as it was.
    staged = f"{dest}.incoming"
    steps = (["mkdir", "-p", store],
             ["rm", "-rf", staged],
             ["cp", "-r", stage, staged],
             ["chown", "-R", "root:root", staged],
             ["chmod", "-R", "u=rwX,go=rX", staged],
             ["rm", "-rf", dest],
             ["mv", staged, dest])
    for argv in steps:
        try:
            proc = subprocess.run(as_root(argv), capture_output=True, text=True)
        except OSError as e:
            subprocess.run(as_root(["rm", "-rf", staged]), capture_output=True)
            raise PersonalityError(f"cannot write {store}: {e}") from None
        if proc.returncode != 0:
            why = (proc.stderr or "").strip() or "sudo refused"
            subprocess.run(as_root(["rm", "-rf", staged]), capture_output=True)
            raise PersonalityError(f"cannot write {store}: {why}")


def _copy_files(personality: Personality, dest: str) -> None:
    os.makedirs(dest, exist_ok=True)
    if personality.root:
        for entry in os.listdir(personality.root):
            if entry in ("__pycache__", "nxs-hub.yaml") or entry.endswith(".pyc"):
                continue
            src = os.path.join(personality.root, entry)
            target = os.path.join(dest, entry)
            if os.path.isdir(src):
                shutil.copytree(src, target, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(src, target)
    else:
        shutil.copy2(personality.yaml_path, dest)
        shutil.copy2(personality.py_path, dest)
        if personality.kind == CAM:
            # The pair's tables and blobs beside it: `<name>_*.yaml` by the
            # naming convention, and the blobs directory when there is one.
            here = os.path.dirname(personality.yaml_path)
            for entry in sorted(os.listdir(here)):
                src = os.path.join(here, entry)
                if (entry.startswith(f"{personality.name}_") and os.path.isfile(src)
                        and entry.endswith((".yaml", ".yml", ".csv"))):
                    shutil.copy2(src, dest)
                elif entry == "blobs" and os.path.isdir(src):
                    shutil.copytree(src, os.path.join(dest, entry), dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
