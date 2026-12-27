# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs <node> run <program> [args]` as an action over a session's
holder. A node offers the programs of its block that its root's image
runs by a schedule (ROOT), and a root's name offers those of every block
of its image, each by the first block that states it, the owner's first.
A program stated once for each resource takes the resources it runs for
as its arguments, each by its name or its member (`blocks.member`), and
runs for each of them where none is named. The files the command handed
the session answer an image a step asks by its name and the CRC-32 of its
bytes (`Holder.run(files=)`). The tool's own programs (TOOL) run in the
tool's process: an NXS Pod's over its client, for a pod, a node a pod
carries, or no node at all, and the host's `view` and `install`."""

from __future__ import annotations

import argparse
import dataclasses
import zlib
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from nxs import generations, owner
from nxs.actions.address import Address, NoAddress, boxed, resolve, spoken
from nxs.actions.roots import DONE, FAILED, REBOOT, REFUSED, elsewhere, step_taken, worst
from nxs.actions.session import Session
from nxs.personality.description_pod import POD_TYPES
from nxs.finding import Finding
from nxs.records import graph as rg
from nxs.suite import schema

#: A program run: a ROOT program takes the session and its arguments, a TOOL program what its token reaches
#: (`Reached`), its arguments and the tool's flags (the transport's).
Runner = Callable[..., int]
#: Where a program runs: a schedule of its root's image, or the tool's own code.
ROOT, TOOL = "root", "tool"


@dataclasses.dataclass(frozen=True)
class Reached:
    """What a program of the tool's own runs on: the token as typed, the declared NXS Pod it reaches (the node
    or the one that carries it), None for the one the route flags address, and the root the token names."""

    name: str
    pod: Optional[str] = None
    root: Optional[str] = None


@dataclasses.dataclass(frozen=True)
class Program:
    """One program a node offers: its name, one line on what it does, the
    arguments it takes as `describe` prints them, its runner, and whether
    it runs a schedule of the root's image (ROOT) or the tool's code (TOOL)."""

    name: str
    brief: str
    usage: str
    run: Runner
    runs: str = TOOL


def run(session: Session, args: argparse.Namespace) -> int:
    """`nxs <node> run <program> [args]`: the program `args.program` of the
    node `args.node` (None for the NXS Pod the tool's flags address), with
    `args.program_args`. A program the node does not offer is refused with
    the ones it does."""
    token, argv = args.node, list(args.program_args or [])
    if (fact := _boxed(token)) is not None:
        session.say(f"{token}: {fact}")
        return REFUSED
    offered = _offered(token)
    found = offered.get(args.program)
    if found is None:
        session.say(Finding("", f"{token or 'the NXS Pod'}: no program {args.program} (its programs: "
                                f"{', '.join(sorted(offered)) or 'none'})", [f"nxs describe {token or ''}".rstrip()]))
        return REFUSED
    if found.runs == ROOT:
        return found.run(session, argv)

    return found.run(reached(token), argv, args)


def alone(args: argparse.Namespace) -> bool:
    """Whether `nxs <node> run <program>` runs no root's schedule: a program the node does not offer, or one
    of the tool's own."""
    found = _offered(args.node).get(args.program)

    return found is None or found.runs != ROOT


def offered(token: Optional[str]) -> Dict[str, Program]:
    """The programs `token` offers by hand, by name: its image's, then the tool's own."""
    return _offered(token)


def _boxed(token: Optional[str]) -> Optional[str]:
    """Why a run refuses `token` where it names a subsystem line of the current generation's declaration
    (`address.boxed`), None for any other token."""
    generation = generations.current() if token is not None else None

    return boxed(token, schema.load(str(generation.declaration_file())).graph) if generation is not None else None


def _offered(token: Optional[str]) -> Dict[str, Program]:
    generation = generations.current() if token is not None else None
    rig = schema.load(str(generation.declaration_file())) if generation is not None else None
    try:
        found = resolve(token, generation, rig.graph) if rig is not None else None
    except NoAddress:
        found = None

    return {**_scheduled(generation, found), **_tools(rig, found, token)}


def _scheduled(generation: Optional[generations.Generation], found: Optional[Address]) -> Dict[str, Program]:
    """The programs the image of the root `found` reaches runs by a schedule, of the node it names or, for the
    root's own name, of each block, each name by the first block that states it."""
    if found is None or found.root is None:
        return {}
    composed = generation.root(found.root)
    records = rg.read_image(composed.image, found.root)
    names = {block.block: block.name for block in records.blocks}
    stated: Dict[str, Tuple[str, List[Optional[str]]]] = {}
    for row in records.programs:
        block = names[row.block]
        if row.schedule is None or (found.node is not None and block != found.node):
            continue
        held = stated.setdefault(row.name, (block, []))
        if held[0] == block:
            held[1].append(records.resources[row.resource].name if row.resource is not None else None)

    return {name: _program(composed, found, name, block, [r for r in each if r is not None])
            for name, (block, each) in stated.items()}


def _program(composed: Any, found: Address, name: str, block: str, resources: Sequence[str]) -> Program:
    """The program `name` of `block`, stated for `resources` (none for a program of the whole root)."""
    words = {resource: spoken(composed, resource) for resource in resources}
    usage = f"[{'|'.join(words.values())} ...]" if words else ""

    def run(session: Session, argv: Sequence[str]) -> int:
        try:
            wanted = _wanted(f"{block} {name}", words, found.resource, argv)
        except NoAddress as refused:
            session.say(Finding("", str(refused), refused.alternatives))
            return REFUSED

        return _asked(session, found.root, block, name, wanted)
    return Program(name, f"{block}'s {name}", usage, run, ROOT)


def _wanted(subject: str, words: Mapping[str, str], resource: Optional[str], argv: Sequence[str]) -> List[Optional[str]]:
    """The resources a run is asked for: each one `argv` names, by its name or as a line says it, else the one
    the token named, else every one the program is stated for; [None] for a program of the whole root.
    NoAddress for an argument that names none of them."""
    if not words:
        if argv:
            raise NoAddress(subject, (), f"it runs for the whole root and takes no argument, not {' '.join(argv)}")
        return [None]
    if not argv:
        return [resource] if resource in words else list(words)
    out: List[Optional[str]] = []
    for arg in argv:
        full = next((name for name, said in words.items() if arg in (name, said)), None)
        if full is None:
            said = list(words.values())
            listed = said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"
            raise NoAddress(subject, tuple(said), f"it runs for {listed}, not {arg}")
        out.append(full)

    return out


def _asked(session: Session, root: str, block: str, name: str, wanted: Sequence[Optional[str]]) -> int:
    """Run the program `name` of `block` on the root `root` for each of `wanted`: the worst status, a line for
    a run that did not end done."""
    if (refused := elsewhere(root, session.holder.read().get(root))) is not None:
        session.say(refused)
        return REFUSED
    files = _files(session)
    codes = []
    for resource in wanted:
        try:
            end = session.holder.run(root, block, name, {}, files=files, resource=resource)
        except LookupError as refused:
            session.say(str(refused))
            return REFUSED
        codes.append(_ended(f"{root}/{resource}" if resource else root, name, end, session))

    return worst(codes)


def _ended(subject: str, name: str, end: Any, session: Session) -> int:
    """The status of a program's run `end`, each root step it staged taken by the session first (`step_taken`),
    its line said where it did not end done. A run that needs a boot, by the root's verdict or by its own answer
    on a root that stays up, says its line once each step is done, else ends on the steps' status."""
    taken = worst([step_taken(session, step) for step in end.steps])
    if end.state == "REBOOT" or end.rc == -owner.REBOOT:
        if taken != DONE:
            return taken
        session.say(f"{subject}: reboot needed")
        return REBOOT
    if end.rc != 0:
        session.say(f"{subject}: {name} stopped: {end.report}")
        return worst([FAILED, taken])

    return taken


def _files(session: Session) -> Dict[Tuple[str, int], bytes]:
    """Each file of the session by its name and the CRC-32 of its bytes."""
    out = {}
    for name, handle in session.files.items():
        data = handle.read()
        out[(name, zlib.crc32(data) & 0xFFFFFFFF)] = data

    return out


def _tools(rig: Optional[schema.Rig], found: Optional[Address], token: Optional[str]) -> Dict[str, Program]:
    """The tool's own programs `token` offers: the NXS Pod's for no node, a pod or a node a pod carries, the
    host's for the host node, and the host's `view` for a root its host owns."""
    if token is None:
        return pod_programs()
    graph = rig.graph if rig is not None else None
    host = graph.host() if graph is not None else None
    if host is not None and token == host.name:
        return _host_programs()

    return _node_tools(graph, host, found)


def _node_tools(graph: Any, host: Any, found: Optional[Address]) -> Dict[str, Program]:
    """The tool's own programs of the node or root `found` names: the NXS Pod's for a pod or a node a pod
    carries, the host's `view` for a root its host owns."""
    if found is None or graph is None:
        return {}
    if found.node is None:
        return {"view": _view_program()} if host is not None and _owner(found) == host.name else {}
    carried = (found.node, *_above(graph, found.node))

    return pod_programs() if any(graph.nodes[name].type in POD_TYPES for name in carried) else {}


def _owner(found: Address) -> Optional[str]:
    """The owner node of the root `found` names, by the generation's tree."""
    generation = generations.current()
    tree = generation.root(found.root).tree if generation is not None else {}

    return next((name for name, (above, _port) in tree.items() if above is None), None)


def _above(graph: Any, node: str) -> Tuple[str, ...]:
    """The nodes the current generation's tree holds above `node`, nearest first."""
    generation = generations.current()
    for name in generation.roots() if generation is not None else ():
        tree = generation.root(name).tree
        if node in tree:
            out, above = [], tree[node][0]
            while above is not None:
                out.append(above)
                above = tree[above][0]
            return tuple(n for n in out if n in graph.nodes)

    return ()


def reached(token: Optional[str]) -> Reached:
    """What `token` reaches: the declared NXS Pod that is its node or carries it, and its root."""
    generation = generations.current() if token is not None else None
    if generation is None:
        return Reached(token or "")
    graph = schema.load(str(generation.declaration_file())).graph
    try:
        found = resolve(token, generation, graph)
    except NoAddress:
        return Reached(token)
    carried = (found.node, *_above(graph, found.node)) if found.node is not None else ()

    return Reached(token, next((name for name in carried if graph.nodes[name].type in POD_TYPES), None), found.root)


def _parse(node: Reached, program: str, build: Callable[[argparse.ArgumentParser], None],
           argv: Sequence[str]) -> argparse.Namespace:
    """`argv` under the program's own parser, `nxs <node> run <program>`."""
    parser = argparse.ArgumentParser(prog=" ".join(w for w in ("nxs", node.name, "run", program) if w))
    build(parser)
    return parser.parse_args(list(argv))


def _merged(args: argparse.Namespace, own: argparse.Namespace) -> argparse.Namespace:
    """The tool's flags with the program's arguments over them."""
    merged = argparse.Namespace(**vars(args))
    for key, value in vars(own).items():
        setattr(merged, key, value)
    return merged


# ── the pod's programs ───────────────────────────────────────────────

def _pod_program(name: str, brief: str, usage: str, build, handler, *,
                 mutating: Union[bool, Callable[[argparse.Namespace], bool]] = True,
                 needs_device: bool = True, alone=None, refusal=None, strapped=None,
                 after: Optional[Callable[[Reached, argparse.Namespace], None]] = None) -> Program:
    """A program the pod runs over its own client (`flagged_pod.with_pod`).
    `mutating` says whether a run changes the pod, or how its arguments
    say so (a program with a read form). `refusal` names the device that
    refuses the program in the pod's place (`map_cli.nxs_camera_refusal`).
    `strapped` runs it where a silent declared pod straps (`strapped.run`), and `after` says what follows
    a run that passed."""
    from nxs.personality.flagged_pod import with_pod

    def run(node: Reached, argv: Sequence[str], args: argparse.Namespace) -> int:
        merged = _merged(args, _parse(node, name, build, argv))
        changes = mutating(merged) if callable(mutating) else mutating
        status = with_pod(merged, node.pod, name, handler, mutating=changes,
                          needs_device=needs_device, alone=alone, refusal=refusal, strapped=strapped)
        if status == DONE and after is not None:
            after(node, merged)

        return status
    return Program(name, brief, usage, run)


def _flashed_back(node: Reached, args: argparse.Namespace) -> None:
    """Say that the pushed image `args.firmware` stays until the port of the NXS Pod of `node` flashes the build its
    generation holds: at its next bring-up, or at a join of the link, which nxsd starts for a camera that restarted.
    Nothing where the image is that build, and for an NXS Pod no root reaches."""
    from nxs.describe import document
    from nxs.personality.declared_firmware import image_identity, runs_build

    if node.root is None or node.pod is None:
        return
    held = document.recorded(generations.current()).get("firmware", {}).get(node.pod)
    if held is not None and not runs_build(image_identity(args.firmware), held):
        print(f"  {node.pod}: the next bring-up of {node.root}, or a join of its link, flashes {held} again, the build "
              f"of its declaration")


def _commissions(args: argparse.Namespace) -> bool:
    """Whether a `commission` run writes: `--show` and a run naming nothing
    to change read."""
    return not args.show and (args.node_id is not None or bool(args.subject) or args.save
                              or args.can_bitrate is not None or args.can_term is not None)


def _no_args(_parser: argparse.ArgumentParser) -> None:
    return None


def _upload_args(p: argparse.ArgumentParser) -> None:
    p.add_argument('personality', help='A personality name (iam20680), a .py or a compiled .nxs')
    p.add_argument('--param', '--config', '-c', nargs='*', metavar='KEY=VALUE', dest='config',
                   help='Personality parameters (sample_rate=250 accel_fs=8)')


def _firmware_args(p: argparse.ArgumentParser) -> None:
    p.add_argument('firmware', help='Path to a signed firmware image')
    p.add_argument('--allow-downgrade', action='store_true',
                   help='Install an image older than the one the NXS Pod runs without asking')


def _check_args(p: argparse.ArgumentParser) -> None:
    p.add_argument('--json', action='store_true', help='the checks as data')
    p.set_defaults(map_cmd='check')


def _calibrate_args(p: argparse.ArgumentParser) -> None:
    from nxs.personality.calibrate import add_calibrate_parser

    add_calibrate_parser(_Inline(p))


def _commission_args(p: argparse.ArgumentParser) -> None:
    from nxs.personality.pod_cli import add_commission_parser

    add_commission_parser(_Inline(p))


def _view_args(p: argparse.ArgumentParser) -> None:
    from nxs.personality.stream_cli import add_stream_parser

    add_stream_parser(_Inline(p))


class _Inline:
    """A subparsers stand-in whose one `add_parser` hands back the program's
    own parser, so an action's parser builder adds its arguments there."""

    def __init__(self, parser: argparse.ArgumentParser) -> None:
        self._parser = parser

    def add_parser(self, _name: str, **_kwargs) -> argparse.ArgumentParser:
        return self._parser


def pod_programs() -> Dict[str, Program]:
    """Every pod's programs: the contract's `upload` and `firmware`, then the
    pod package's own."""
    from nxs.actions import strapped
    from nxs.personality import calibrate, map_cli, pod_cli, stream_cli

    return {program.name: program for program in (
        _pod_program("upload", "compile a personality and land it: a click personality runs, "
                               "a cam personality lands in its camera socket",
                     "<personality> [--param KEY=VALUE ...]", _upload_args,
                     pod_cli.cmd_upload, needs_device=False,
                     refusal=map_cli.nxs_camera_refusal("upload", "it serves its own description")),
        _pod_program("firmware", "replace the NXS Pod's firmware with a signed image through its "
                                 "update path", "<image> [--allow-downgrade]", _firmware_args,
                     pod_cli.cmd_push_fw, needs_device=False,
                     refusal=map_cli.nxs_camera_refusal("firmware",
                                                        "its bitstream updates out of band"),
                     strapped=strapped.run, after=_flashed_back),
        _pod_program("identify", "light the status LED for 10 s", "", _no_args,
                     pod_cli.cmd_identify, mutating=False),
        _pod_program("reboot", "cold-reset the NXS Pod; a staged update swaps in", "", _no_args,
                     pod_cli.cmd_reboot, needs_device=False),
        _pod_program("confirm", "keep the running firmware past the next reset", "", _no_args,
                     pod_cli.cmd_confirm_fw, needs_device=False),
        _pod_program("bootloader", "reboot into the bootloader's serial recovery and hold there",
                     "", _no_args, pod_cli.cmd_recover, needs_device=False),
        _pod_program("view", "print the NXS Pod's samples in SI", "[--count N] [--hz HZ] [--json] ...",
                     _view_args, stream_cli.cmd_stream, mutating=False),
        _pod_program("calibrate", "solve the NXS Pod's calibration and apply it, unsaved",
                     "gyro|accel|mag|encoder-zero|show|reset ...", _calibrate_args,
                     calibrate.cmd_calibrate),
        _pod_program("save", "keep the calibration in effect as the record every bring-up applies",
                     "", _no_args, calibrate.cmd_save),
        _pod_program("discard", "apply the saved calibration again in place of an unsaved one",
                     "", _no_args, calibrate.cmd_discard),
        _pod_program("commission", "the NXS Pod's Cyphal node-ID, subject-IDs and CAN bus, kept "
                                   "across resets", "[--node-id N] [--subject NAME=ID] ...",
                     _commission_args, pod_cli.cmd_commission, mutating=_commissions),
        _pod_program("check", "prove a door against the description it serves", "[--json]",
                     _check_args, map_cli.cmd_map, alone=map_cli.map_answers_alone),
    )}


# ── the host's programs ──────────────────────────────────────────────

def _view_program() -> Program:
    """The host's `view`: a window per camera link of the ports named."""
    def build(p: argparse.ArgumentParser) -> None:
        p.add_argument('targets', nargs='*', metavar='PORT[/LINK]',
                       help='the ports or links to view (default: every declared port)')

    def run(node: Reached, argv: Sequence[str], args: argparse.Namespace) -> int:
        del args
        own = _parse(node, "view", build, argv)
        return _views(list(own.targets) or ([node.root] if node.root else []))
    return Program("view", "open a window per camera link on the display", "[PORT[/LINK] ...]", run)


def _views(targets: Sequence[str]) -> int:
    """A window per camera link of each `<root>[/<link>]` of `targets` (each root the host owns for none), a
    link named twice once, its command line the host block's `view`'s (`nxs.host.view`). Each window is a child
    of the tool, all of them open at once (`view.show`), and the view answers as they ended (`_windows_ended`). A host
    package that states no sink chain refuses, naming the key and the source's own command. A host that opens
    no window refuses before any opens (`view.check`)."""
    from nxs.host import view
    from nxs.host.package import HostPackageError

    generation, host, block = _host_block()
    if block is None:
        print(Finding("", "the current generation holds no host node", ["nxs compose"]))
        return REFUSED
    windows: Dict[str, List[str]] = {}
    for target in targets or _owned_roots(generation, host):
        try:
            for name, command in _target_views(generation, host, block, target):
                windows.setdefault(name, command)
        except HostPackageError as exc:
            root, _, link = target.partition("/")
            print(Finding(target, str(exc), [view.own_command(root, link or "<link>")]))
            return REFUSED
    try:
        view.check()
    except view.NoViewer as exc:
        print(Finding("", str(exc), exc.steps))
        return REFUSED

    return _windows_ended(view.show(windows))


def _host_block() -> Tuple[Optional[generations.Generation], Any, Any]:
    """The current generation, its host node and that node's block, each None where the one before it is."""
    from nxs import blocks

    generation = generations.current()
    host = schema.load(str(generation.declaration_file())).graph.host() if generation is not None else None

    return generation, host, blocks.find(host.type) if host is not None else None


def _windows_ended(statuses: Mapping[str, int]) -> int:
    """The view's answer from each window's exit status by its name: 0 where each ended 0, else 1 with a line
    naming each window that did not and its status."""
    failed = {name: status for name, status in statuses.items() if status != 0}
    for name, status in failed.items():
        print(Finding(name, f"its window ended with status {status}"))

    return FAILED if failed else DONE


def _owned_roots(generation: generations.Generation, host: Any) -> List[str]:
    """The roots of `generation` whose owner is the host node."""
    return [name for name in generation.roots() if _owner(Address(name, None, name, None)) == host.name]


def _target_views(generation: generations.Generation, host: Any, block: Any,
                  target: str) -> List[Tuple[str, List[str]]]:
    """The windows of `target`, `<root>[/<link>]`, each its name `<root>/<link>` and the command line the host
    block's `view` answers for it: its link alone, else each link of its root."""
    from nxs.host.solved import HostSolved
    from nxs.owner import Run

    root, _, link = target.partition("/")
    composed = generation.root(root)
    family = getattr(block, "family", None)
    view = generations.View.of(generation, host.name, family) if family is not None else None
    programs = block.programs(composed, view=view)
    links = [link] if link else HostSolved.of(composed, root, block.describe().laws, view).links.values()

    return [(f"{root}/{each}", programs["view"](Run(each, 0))) for each in links]


def _install_program() -> Program:
    """The host's `install`: its camera kernel package for its OS release
    (`nxs.install.install_kernel_package`)."""
    def build(p: argparse.ArgumentParser) -> None:
        p.add_argument('--from', dest='source', default=None, metavar='PATH',
                       help="the release's offline bundle directory, which holds the package "
                            "(default: the package's release page)")

    def run(node: Reached, argv: Sequence[str], args: argparse.Namespace) -> int:
        from nxs import install

        own = _parse(node, "install", build, argv)
        return install.attempt(lambda: install.install_kernel_package(own.source))
    return Program("install", "install the camera kernel package for the host's OS release", "[--from PATH]",
                   run)


def _host_programs() -> Dict[str, Program]:
    """The host's programs by hand: its `view`, and its `install` where the
    package that claims this machine runs one."""
    from nxs import install

    return {"view": _view_program(), **({"install": _install_program()} if install.runs_kernel_package()
                                       else {})}


__all__ = ["ROOT", "TOOL", "Program", "alone", "offered", "pod_programs", "run"]
