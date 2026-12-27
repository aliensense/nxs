# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs mcp`: the tool's actions as tools an AI agent can call, one tool per
action: `compose`, `up`, `down`, `describe`, `run` and `set`, with
`generate`, `install` and `personality` beside them. Every tool runs the `nxs` command
line as a subprocess, so the agent gets the same actions and refusals; needs
the `mcp` extra (`nxs mcp` names its install line), runs where the buses are."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Union

from nxs import term


INSTRUCTIONS = """\
nxs drives an Aliensense rig on this machine: its camera ports, its
NXS Hubs, its NXS Pods and its Cyphal devices. The rig is declared in one file
(suite.yaml), a graph of nodes: each node a type with the rows its
description offers, and the connections between their ports. A person
edits it, and generate seeds it. Read before you act: generate lists
what answers on the rig, describe tells you what the rig, a node, a port
or a type is and whether the declaration is lawful. compose realizes the
declaration, up and down start and stop its ports, run runs a program of
a node's block, and set writes a parameter a run takes. Hardware effects
are real: up writes registers and brings each link up, down parks the heads,
compose records a generation where anything changed and runs its
schedules. A refusal is a fact and its lawful alternatives; under a JSON
tool it is the document
{"refused": {"fact": "…", "alternatives": ["…"]}}. Use an alternative
instead of retrying the same value. A node type nothing installed
describes is refused naming the install of its node where the release
carries one: install installs the release's nodes and the host's kernel
package. A type no node of the release offers is refused with the
generation offer among its alternatives: the SDK's
nxs-generate-personality skill generates the sensor's personality from
its datasheet, personality judges the files it made, and install with
their name and files copies them into this host's store."""


class Refusal(Exception):
    """The action refused (non-zero exit); the message is the refusal."""


@dataclass(frozen=True)
class ToolSpec:
    """One tool: its action, how to describe it, and how it may act."""
    name: str
    fn: Callable[..., Any]
    purpose: str
    arguments: str
    effect: str
    refusal: str
    read_only: bool = False
    destructive: bool = False
    idempotent: bool = False


def _cli() -> List[str]:
    return [sys.executable, "-m", "nxs.cli"]


def _run(argv: List[str], timeout: float) -> "tuple[int, str]":
    """Run `nxs argv…`; (exit code, output without colour). A JSON surface
    (`--json` in argv) is stdout alone: the action's progress lines on
    stderr stay diagnostics, and a refused action's document rides stdout
    too. A text action's output is stdout and stderr together."""
    try:
        proc = subprocess.run(_cli() + argv, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"nxs {' '.join(argv)}: no answer within {timeout:.0f} s"
    stdout = term.strip_ansi(proc.stdout or "").strip()
    stderr = term.strip_ansi(proc.stderr or "").strip()
    if "--json" in argv:
        return proc.returncode, stdout or stderr
    return proc.returncode, "\n".join(part for part in (stdout, stderr) if part)


def _call(argv: List[str], timeout: float = 60.0) -> str:
    rc, out = _run(argv, timeout)
    if rc != 0:
        raise Refusal(out or f"nxs {' '.join(argv)}: exit {rc}")
    return out


def _call_json(argv: List[str], timeout: float = 60.0) -> Dict[str, Any]:
    out = _call(argv, timeout)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        raise Refusal(f"nxs {' '.join(argv)}: not a JSON surface:\n{out}")


def compose(dry_run: bool = False, rollback: bool = False, generation: Optional[int] = None) -> str:
    """Realize the saved declaration: compile each owned port's graph image,
    record a generation where anything changed and activate it by running the
    schedules, then converge the NXS Pods on their own buses. A compose of no
    change records none, and the current generation stands. With `dry_run`,
    print the generation, each port's graph image and what a compose would
    erase or replace on an NXS Pod, and write nothing.
    With `rollback`, activate an earlier generation instead, the one before the current or
    `generation`; the declaration on disk stays as it is. Refused while the
    declaration is out of tune or a declared NXS Pod does not answer. A node
    the declaration names that this host lacks is refused naming its
    `nxs install` line, which the install tool runs. The output ends
    `<port>: reboot needed` where a port's boot table changed, and
    `host: reboot needed` where the host boots no camera bus, with or
    without a declaration, exit 3 each."""
    argv = ["compose"]
    if dry_run:
        argv.append("--dry-run")
    if rollback or generation is not None:
        argv.append("--rollback")
        if generation is not None:
            argv.append(str(int(generation)))
    return _call(argv, timeout=300.0)


def _port_tool(verb: str, timeout: float, doc: str) -> Callable[..., str]:
    """The tool that runs `nxs <verb>` on `target`, or on every declared port
    without one. `doc` is the description an agent reads."""
    def tool(target: Optional[str] = None) -> str:
        return _call([verb] + ([target] if target else []), timeout=timeout)
    tool.__doc__ = doc
    return tool


up = _port_tool("up", 180.0, """Bring a port up on its graph image: `target` is a port (`cam0`) or one
    link of it (`cam0/A`); without one every declared port. The port is up
    once two seconds of frames counted on every camera link arrive at its
    rate; a link that delivers less is refused naming the rates delivered.""")

down = _port_tool("down", 120.0, """Park a port (every declared port without one): every head in standby,
    the CSI output gated, the consumers nxsd runs ended. There is no one-link
    park.""")


def describe(target: Optional[str] = None, graph: bool = False,
             generations: bool = False) -> Union[dict, str]:
    """What the rig, a node, a port or a type is. Without a target the
    declaration against what answers, node by node. A port (`cam0`) is its
    NXS Hub's and each link's status; a camera node (or `cam0/A`) the
    modes and rates its laws offer and its parameters; an NXS Pod node its state,
    personality and parameters at their current values; `host` the host's
    stack and each port's booted capture table; any other node its type's
    rows at its place and the programs it runs; a type its description.
    `graph` returns the declaration drawn as D2 text, `generations` the
    generations compose recorded. A type nothing installed describes is
    refused, and its alternatives offer a personality of your own: the
    nxs-generate-personality skill generates one from the sensor's
    datasheet, `personality` judges it and `install` lands it."""
    if graph:
        return _call(["describe", "--graph"])
    argv = ["describe"] + ([target] if target else [])
    if generations:
        argv.append("--generations")
    return _call_json(argv + ["--json"])


def run(*, node: Optional[str] = None, program: str, args: Optional[List[str]] = None) -> str:
    """Run a program of a node's block, as `describe` of the node lists them:
    an NXS Pod's `upload <personality>`, `firmware <image>`, `identify`,
    `reboot`, `view --count N --json` (its samples), `calibrate …`,
    `save`, `discard`, `check`; the NXS Hub's `recover [<link>]` and the other
    programs its port's graph image names; the host's `view <port>[/<link>]`. Without
    `node` an NXS Pod program runs on the one NXS Pod the camera buses answer with,
    declared or not. `args` are the program's own arguments, one word
    each."""
    return _call([*([node] if node else []), "run", program, *[str(a) for a in (args or [])]],
                 timeout=300.0)


def set_values(node: str, values: Dict[str, str]) -> str:
    """Set parameters a run takes, under the laws: a camera's `exposure`,
    `fps`, `gain`, `mode` and the rows its door serves; the NXS Hub's (or
    its port's) `sync_source` (`fsync` or `free`) and `sync_fps`; an NXS Pod's
    personality and device parameters. An unlawful value is refused naming
    the lawful alternatives; a sync or mode whose rate the links do not
    deliver is refused and the previous one comes back. Nothing is written to the
    declaration."""
    if not values:
        raise Refusal("set: name at least one value, {\"<key>\": \"<value>\"}")
    return _call([node, "set", *[f"{k}={v}" for k, v in values.items()]], timeout=120.0)


def install(nodes: Optional[List[str]] = None, name: Optional[str] = None,
            files: Optional[Dict[str, str]] = None, from_path: Optional[str] = None,
            yes: bool = False) -> str:
    """Install the release's nodes beside the tool, and a personality of your
    own into the personality store, `nxs install`: every node, the assets
    under /opt/aliensense, the host's camera kernel package, the `ros2`
    node (ROS 2 and the camera node built in it) and the `gstreamer` node
    (`nxssrc` built against the host's GStreamer) without `nodes` or
    `files`; with `nodes` those nodes, each by its name (`imx900`, `ros2`,
    `gstreamer`) or its type, the families they require and a host node's
    kernel package. A path among `nodes` is a personality's directory,
    one file of its pair or a `.tar.gz`, checked and copied into the
    store, or a Click's or a camera head's `.nxs`, which lands alone in
    its type's directory there. A list without `ros2` installs no ROS 2, and one
    without `gstreamer` builds no `nxssrc`. `name` and `files` carry a personality as the
    `personality` tool takes them: written into a directory of that name,
    which `nxs install` checks and copies into the store, where a node of
    its type resolves. `from_path` names the release's assets tarball or the
    offline bundle directory, else the release page of the tool's version
    serves it. `yes` accepts the assets' license, which a person reads
    first. The root steps go through sudo, which takes no password where no
    terminal asks. A node the release does not carry is refused naming the
    release's nodes, and a finding in a file with its file and key."""
    if (name is None) != (files is None):
        raise Refusal('install: a personality takes its name and its files, '
                      '{"name": "<name>", "files": {"<name>.yaml": "<text>", ...}}')
    argv = ["install", *[str(n) for n in (nodes or [])]]
    if from_path:
        argv += ["--from", str(from_path)]
    if yes:
        argv.append("--yes")
    if name is None:
        return _call(argv, timeout=600.0)
    root = _staging_root()
    try:
        return _call([*argv, _write_personality(root, name, files)], timeout=600.0)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def personality(name: str, files: Dict[str, str]) -> str:
    """Judge a personality with no device. `name` is the personality's
    directory, as the nxs-generate-personality skill names it; `files` maps
    each of its file names (`<name>.py`, `<name>.yaml`, a camera's register
    tables) to the file's text. The files are written into a directory of
    that name, which `nxs personality check` judges and compiles. The
    `install` tool takes the same name and files into the store. A finding
    refuses with its file and key."""
    root = _staging_root()
    try:
        directory = _write_personality(root, name, files)
        return _call(["personality", "check", directory, "-o", os.path.join(root, f"{name}.nxs")])
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _write_personality(root: str, name: str, files: Dict[str, str]) -> str:
    """Write a personality's files into the directory `name` under `root`;
    returns the directory. A name that is a path, and no file, refuse."""
    _plain_name("personality", name)
    if not files:
        raise Refusal('personality: name at least one file, {"<name>.yaml": "<text>", ...}')
    for file_name in files:
        _plain_name("personality file", file_name)
    directory = os.path.join(root, name)
    os.mkdir(directory)
    for file_name, text in files.items():
        with open(os.path.join(directory, file_name), "w", encoding="utf-8") as fh:
            fh.write(text)
    return directory


def _plain_name(what: str, name: str) -> None:
    """A file or directory name the tool writes, never a path out of its
    staging directory."""
    if (not name or name in (".", "..") or name.startswith(".")
            or "/" in name or "\\" in name or "\0" in name):
        raise Refusal(f"{what}: {name!r} is a name, never a path (cam9, cam9.yaml)")


def _staging_root() -> str:
    """A fresh directory the personality's files are written into."""
    return tempfile.mkdtemp(prefix="nxs-personality-")


def generate(dry_run: bool = True, freeze: bool = False, draw: bool = False) -> Union[dict, str]:
    """Probe the rig and return what answered: the declaration and whether the
    run wrote it, each root with its nodes, each node with its type, its
    parameters and whether it was found, the held ports, each line of the
    report as a finding and the Cyphal devices heard. A node hardware.yaml
    names and nothing answers for is a finding. With
    `dry_run` (the default) nothing is written, an NXS Pod's store included,
    and no head is tried; without it hardware.yaml, the report of what
    answered, is written from the schedule, suite.yaml is seeded when there
    is none, a head its personality disowns is named by trial, and an NXS
    Pod on a bare bus running nothing is named by trying every personality
    on it. With `freeze` the live tuning
    goes into the declaration instead: each port's mode, rate and sync and
    each declared NXS Pod's parameters (text). With `draw` the declaration is
    drawn to its topics instead, as `nxs compose` asks for a declaration of an
    earlier release: the release key, the ros2 node, each camera link's frames
    with a JPEG encoder and each Click's samples, the file as it was kept
    beside it (text)."""
    if draw:
        return _call(["generate", "--draw"], timeout=180.0)
    if freeze:
        return _call(["generate", "--freeze"] + (["--dry-run"] if dry_run else []),
                     timeout=180.0)
    argv = ["generate", "--json"]
    if dry_run:
        argv.append("--dry-run")
    return _call_json(argv, timeout=300.0)


TOOLS: List[ToolSpec] = [
    ToolSpec("compose", compose, "realize the declaration: compile, record a generation where "
                                 "anything changed, activate it",
             "dry_run?, rollback?, generation?",
             "runs each owned port's schedules: the host's entries, the NXS Pods' firmware and images, "
             "the boot table. With dry_run, none: it prints each step",
             "the declaration is out of tune, a declared NXS Pod does not answer, or no generation is kept "
             "to roll back to. A node the host lacks is refused with its install line", destructive=True),
    ToolSpec("up", up, "bring a port or one link up", "target?",
             "writes the program, brings each link up on its own, counts two seconds of frames "
             "on every camera link",
             "the laws refuse the mode or rate, the NXS Hub does not answer, no link comes up, "
             "or the links do not deliver the rate", destructive=True),
    ToolSpec("down", down, "park a port", "target?",
             "every head in standby, the CSI output gated, the consumers nxsd runs ended",
             "a link named, or a port the kernel owns"),
    ToolSpec("describe", describe, "what the rig, a node, a port or a type is",
             "target?, graph?, generations?",
             "reads each block's status into its slice and an NXS Pod's parameters. It writes nothing",
             "no node, port or type of that name", read_only=True),
    ToolSpec("run", run, "run a program of a node's block", "node?, program, args?",
             "the program's own: an upload lands a personality, firmware replaces the NXS Pod's "
             "build, recover runs a link's recovery, view opens windows or reads samples",
             "the node offers no such program, or the program refuses its arguments",
             destructive=True),
    ToolSpec("set", set_values, "set parameters a run takes, under the laws", "node, values",
             "a row's commit on a camera door, a bare head's apply, the NXS Hub's frame sync or "
             "an NXS Pod's parameter. A sync or mode change brings the port up and counts two seconds "
             "of frames on every camera link",
             "an unlawful value, with the lawful alternatives. A sync or mode whose rate the links do not "
             "deliver, with the previous one restored"),
    ToolSpec("generate", generate, "the rig as it answers: its roots, the nodes found, the Cyphal devices heard",
             "dry_run?, freeze?, draw?",
             "goes through every camera port and bus. With dry_run false it writes hardware.yaml, "
             "the report of what answered, and seeds suite.yaml when there is none. With freeze it "
             "writes the live tuning into suite.yaml. With draw it draws suite.yaml to its topics",
             "no NXS Hub and no camera port, or hardware.yaml is not writable"),
    ToolSpec("install", install, "install the release's nodes, ros2 and gstreamer among them, the host's "
                                 "kernel package and a personality from its files",
             "nodes?, name?, files?, from_path?, yes?",
             "installs each node's wheel beside nxs and the assets under /opt/aliensense. With every node "
             "or a host node it installs the host's camera kernel package with apt. With every node or "
             "the ros2 node it installs ROS 2 where it is absent and builds the camera node in it. With "
             "every node or the gstreamer node it builds nxssrc against the host's GStreamer. With "
             "name and files it copies the personality into the personality store",
             "a node the release does not carry, assets of another release, the license without yes, a "
             "finding in a personality's file, or sudo refused", destructive=True, idempotent=True),
    ToolSpec("personality", personality, "judge a personality", "name, files",
             "none on the rig: it compiles the files with no device",
             "a finding in a file or a compile error", idempotent=True),
]


def doc_table() -> str:
    """The Tools table of the MCP Tool Reference, generated from TOOLS so the
    document cannot drift from the server."""
    lines = ["| Tool | Purpose | Arguments | Hardware effect | Refuses when |",
             "|---|---|---|---|---|"]
    for t in TOOLS:
        lines.append(f"| `{t.name}` | {t.purpose} | {t.arguments} | "
                     f"{t.effect} | {t.refusal} |")
    return "\n".join(lines)


def build_server():
    """An MCPServer carrying every tool (needs the `mcp` extra)."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    try:
        from importlib.metadata import version as _dist_version
        version = _dist_version("nxs")
    except Exception:  # a source checkout without the wheel's metadata
        version = "0"

    server = MCPServer(name="nxs", instructions=INSTRUCTIONS,
                       version=str(version))
    for spec in TOOLS:
        server.add_tool(
            _wrap(spec.fn), name=spec.name, description=spec.fn.__doc__,
            annotations=ToolAnnotations(
                title=spec.purpose, read_only_hint=spec.read_only,
                destructive_hint=spec.destructive,
                idempotent_hint=spec.idempotent, open_world_hint=False),
        )
    return server


def _wrap(fn):
    """A refusal becomes the tool error the agent reads."""
    import functools

    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:  # pragma: no cover - the extra is present here
        ToolError = RuntimeError

    @functools.wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Refusal as exc:
            raise ToolError(str(exc)) from None
    return call


def cmd_mcp(args) -> int:
    if getattr(args, "doc_table", False):
        print(doc_table())
        return 0
    from nxs.extras import require
    try:
        require("mcp", "mcp", "nxs mcp")
    except ImportError as exc:
        raise SystemExit(str(exc)) from None
    build_server().run(transport="stdio")
    return 0
