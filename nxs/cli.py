#!/usr/bin/env python3
# PYTHON_ARGCOMPLETE_OK
"""`nxs`, the tool. Its actions are `compose`, `up`, `down`, `describe`,
`run` and `set`, each started through `nxs.actions.route`: at nxsd where
one runs, else in the tool's own process. `generate`, `install`, `mcp`,
`personality` and `ros2` stand beside them. A node is addressed by its
name in front of `run` and `set`: `nxs nxs-pod-cam0-a run firmware <image>`,
`nxs camera-cam0-a set exposure=4000us`."""

import argparse
import contextlib
import importlib
import importlib.util
import os
import signal
import sys
from typing import Iterator, List, Optional, TextIO

from nxs._generated_constants import CyphalDefaults, NxsDevices

from nxs import packages
from nxs.finding import REFUSAL_STATUS, Finding, refusal_of
from nxs.target_cli import _node_rewrite, first_word, retired
from nxs.route_defaults import default_can_mtu, default_local_node_id, default_transport

#: The tool's commands: the six actions, then the ones beside them.
ACTIONS = ("compose", "up", "down", "describe", "run", "set")
#: The name every host node answers to, whatever the declaration calls it.
HOST = "host"
#: The commands that run with no family loaded: `install` replaces the families and nodes another build left.
REPAIRS = ("install",)


def _package_version() -> str:
    """The installed wheel's version, `0.0.0+source` in a checkout."""
    from nxs import version

    return version.VERSION


def _tool_version() -> str:
    base = _package_version()
    from nxs.version import git_version

    git = git_version()
    return f'{base} ({git})' if git else base


class _VersionAction(argparse.Action):
    """`--version`, computed lazily: building the version string runs
    `git describe`, which must not happen at parser construction."""

    def __call__(self, parser, namespace, values, option_string=None):
        print(f"nxs {_tool_version()}")
        parser.exit()


def _add_route_flags(parser) -> None:
    """The flags that address one device with no declaration naming it: a
    hostless rig's module over Cyphal, a pod on a bare bus."""
    parser.add_argument('-t', '--transport', choices=['i2c', 'cyphal-serial', 'cyphal-can'],
                        default=default_transport(),
                        help='Transport ($NXS_TRANSPORT, else i2c on Linux / '
                             'cyphal-serial on macOS, Windows)')
    parser.add_argument('--local-node-id', type=int, default=default_local_node_id(),
                        help=f'Host Cyphal node-ID ($NXS_LOCAL_NODE_ID, else '
                             f'{CyphalDefaults.HOST_NODE_ID}). Vary it across back-to-back '
                             f'scripted runs: a repeated transfer-ID within 2 s is dropped by '
                             f'the device as a duplicate')
    parser.add_argument('-b', '--bus', default=os.environ.get('NXS_BUS'),
                        help='I2C bus device ($NXS_BUS, else the one i2c NXS Pod suite.yaml '
                             'declares, else the single NXS Pod answering on the camera buses)')
    parser.add_argument('-p', '--port', default=os.environ.get('NXS_PORT'),
                        help='Serial device for cyphal-serial, or SocketCAN interface (can0) '
                             'for cyphal-can ($NXS_PORT, else autodetect any USB-attached port)')
    parser.add_argument('--baud', type=int, default=460800,
                        help="Serial baud rate (default: 460800, the NXS Pod's lpuart1 DTS)")
    parser.add_argument('--mtu', type=int, choices=[8, 64], default=default_can_mtu(),
                        help='cyphal-can frame MTU: 64 for CAN FD (default), 8 for a bus on a '
                             'Classic profile ($NXS_CAN_MTU)')
    parser.add_argument('--remote-node-id', type=int, default=None,
                        help=f'Cyphal node-ID of the target NXS Pod (default: '
                             f'{CyphalDefaults.DEFAULT_NODE_ID}, the plug-and-play factory '
                             f'address; a commissioned node takes its own)')
    # `int(x, 0)` honours the base prefix (0x/0b/decimal); the default is the
    # address every NXS straps.
    parser.add_argument('-a', '--addr', type=lambda x: int(x, 0),
                        default=NxsDevices.RBDevice.NXS,
                        help=f'NXS device address (any base; default: '
                             f'0x{NxsDevices.RBDevice.NXS:02x})')


def build_parser(repairs: bool = False):
    """The tool's parser. With `repairs` it holds the commands of `REPAIRS` alone and loads no family, so it
    imports no module a family or node distribution carries."""
    from nxs.version import RELEASE

    parser = argparse.ArgumentParser(
        prog='nxs',
        description='The NXS tool: compose, up, down, describe, run and set')
    parser.add_argument('--version', action=_VersionAction, nargs=0,
                        help="show program's version number and exit")
    _add_route_flags(parser)
    sub = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')
    from nxs.install import add_install_parser

    if repairs:
        add_install_parser(sub)
        return parser
    _add_action_parsers(sub, RELEASE)
    _add_beside_parsers(sub)
    add_install_parser(sub)

    from nxs.personality.cli import add_parser as add_personality_commands
    add_personality_commands(sub)

    from nxs import commands, packages
    packages.load_families()
    if importlib.util.find_spec("aliensense_nxs_ros2") is not None:
        importlib.import_module("aliensense_nxs_ros2")  # the `ros2` node registers `nxs ros2`
    for command in commands.registered():
        command.add_parser(sub)

    return parser


def _repairs(argv) -> bool:
    """Whether the command line `argv` runs with no family loaded: `--version` among its flags, or a command of
    `REPAIRS`."""
    at = first_word(argv)
    return "--version" in argv[1:at] or (at < len(argv) and argv[at] in REPAIRS)


def _add_action_parsers(sub, release: str) -> None:
    """The six actions' parsers."""
    _add_compose_parser(sub)

    p = sub.add_parser('up', help="Bring a port up on its graph image (every declared port's "
                                  "with none named)")
    p.add_argument('target', nargs='?', metavar='PORT[/LINK]')

    p = sub.add_parser('down', help="Park a port: every head in standby, the CSI output gated, the "
                                    "consumers nxsd runs ended (every declared port's with none named)")
    p.add_argument('target', nargs='?', metavar='PORT')

    p = sub.add_parser('describe', help='What the rig, a node, a port or a type is')
    p.add_argument('target', nargs='?', metavar='NODE|PORT|TYPE',
                   help='a node of the declaration, host, a camera port or a link '
                        '(cam0/A), or a node type; nothing for the whole rig')
    p.add_argument('--json', action='store_true', help=f'the document (nxs: "{release}")')
    p.add_argument('--graph', nargs='?', const=True, default=None, metavar='SUITE_YAML',
                   help='Draw a declaration as D2: every node with its ports and parameters, every '
                        'connection as a line; without one, the solved generation the host runs '
                        'with its images\' value connections')
    p.add_argument('--images', metavar='DIR', default=None,
                   help="With --graph: draw the value connections of the graph images in DIR too, "
                        "<root>.nxs for each root, as compose --dry-run --out DIR writes them")
    p.add_argument('--generations', action='store_true',
                   help='The generations compose recorded, the current one marked')

    p = sub.add_parser('run', help="Run a program of a node's block: nxs <node> run <program>")
    p.add_argument('--node', default=None, help=argparse.SUPPRESS)
    p.add_argument('program')
    p.add_argument('program_args', nargs=argparse.REMAINDER, metavar='ARGS')

    p = sub.add_parser('set', help="Set parameters a run takes: nxs <node> set <key>=<value> ...")
    p.add_argument('--node', default=None, help=argparse.SUPPRESS)
    p.add_argument('values', nargs='+', metavar='KEY=VALUE')


def _add_beside_parsers(sub) -> None:
    """The parsers of `generate` and `mcp`."""
    p_gen = sub.add_parser(
        'generate',
        help='Probe the rig and write hardware.yaml; seed suite.yaml when '
             'there is none (the rig\'s nixos-generate-config)')
    p_gen.add_argument('connector', nargs='?', default=None,
                       help='The camera connector the cable of a device that describes its outputs reaches, '
                            'where its output fits several')
    p_gen.add_argument('-c', '--config', default=None,
                       help='Declaration path (default: the platform declaration)')
    p_gen.add_argument('--dry-run', action='store_true',
                       help='Probe and report; write nothing (an NXS Pod running '
                            'nothing is not tried)')
    p_gen.add_argument('--json', action='store_true',
                       help='The probe as data: every port with the nodes that '
                            'answered on it, and what was written')
    p_gen.add_argument('--freeze', action='store_true',
                       help='Write the live tuning into the declaration: each '
                            'camera port\'s mode, rate and sync, and each '
                            'declared NXS Pod\'s click parameters (the device wins); with '
                            '--dry-run print it and write nothing')
    p_gen.add_argument('--draw', action='store_true',
                       help='Draw the declaration to its topics: the release key, the ros2 node, each camera '
                            'link\'s frames with a JPEG encoder and each Click\'s samples, the file as it was '
                            'kept under .before-draw; a file from before the graph is written again from the rig')

    p_mcp = sub.add_parser('mcp', help='Serve the actions to an AI agent over MCP (stdio)')
    p_mcp.add_argument('--doc-table', action='store_true',
                       help='print the Tools table of the MCP Tool Reference and exit')


def _add_compose_parser(sub) -> None:
    from nxs.actions.plan import ROLLBACK_PREVIOUS

    p = sub.add_parser('compose',
                       help='Realize the declaration: compile it into a generation and activate it')
    p.add_argument('-c', '--config', default=None,
                   help='Declaration path (default: /etc/aliensense/suite.yaml on a camera '
                        'host, else ~/.config/aliensense/suite.yaml)')
    p.add_argument('--dry-run', action='store_true',
                   help="Print the plan, the generation and each root's graph image, and what a compose would "
                        "erase or replace on an NXS Pod. It writes to no file, device or daemon")
    p.add_argument('--out', default=None, metavar='DIR',
                   help="With --dry-run, write each root's graph image as <root>.nxs, each image it names "
                        "as <name>-<crc8>.nxs and index.yaml into DIR")
    p.add_argument('--pod', dest='only_pod', default=None, metavar='NAME',
                   help='Converge one declared NXS Pod alone')
    p.add_argument('--fdt', default=None, metavar='PATH',
                   help="The base device tree the generated boot entry names, "
                        "where the tool cannot pick this module's own")
    p.add_argument('--rollback', nargs='?', const=ROLLBACK_PREVIOUS, default=None, type=int,
                   metavar='N', help='Activate generation N, else the one before the current')
    p.add_argument('--yes', action='store_true',
                   help="Install the nodes the declaration names that are not installed, from the "
                        "release, without the question")


def main():
    """The entry point. Under `--json` a refusal leaves as the `refusal`
    document, so a program reads the fact and the alternatives apart. A
    lock file of the state store the tool refuses to open ends the command
    in that refusal, whatever opened it. A family or node distribution the
    command cannot import ends it in one line (`packages.unimportable`). A
    reader that closed the output ends the command quietly
    (`_reader_closed`), and a broken pipe the output did not meet raises.
    A person who stops it with Ctrl-C ends it quietly too, with the status a
    shell reads for a process SIGINT ended: what the command held is let go
    on the way out, and each part says its own line there.
    The output is written out as the command ends, so a short command whose
    reader closed meets that end here and not at the interpreter's last
    flush."""
    with _watched_outputs() as outputs:
        refusal = None
        try:
            try:
                status = _answered()
            except SystemExit as exc:
                refusal = exc.code if isinstance(exc.code, str) else None
                _flush(outputs)
                raise
            except KeyboardInterrupt:
                status = 128 + signal.SIGINT
            _flush(outputs)
            return status
        except BrokenPipeError:
            if not (closed := [output for output in outputs if output.reader_closed()]):
                raise
            return _reader_closed(closed, refusal)


def _answered():
    """`_main` with each refusal a command ends in turned into its line and its status."""
    from nxs import term

    as_json = "--json" in sys.argv[1:]
    term.json_mode(as_json)
    try:
        return _main()
    except ImportError as exc:
        if not packages.name_unimportable(exc):
            raise
        return 1
    except Exception as exc:  # noqa: BLE001 (a refusal is `refusal_of`'s, as nxsd's request boundary takes it)
        if (refused := _refusal(exc)) is None:
            raise
        term.refusal(refused.fact, *refused.alternatives)
        return REFUSAL_STATUS
    except SystemExit as exc:
        if as_json and isinstance(exc.code, str):
            term.refusal_text(exc.code)
            return 1
        raise


def _refusal(raised: Exception) -> Optional[Finding]:
    """The refusal a command ends in where it raises `raised`: a declaration that does not read, else what
    `refusal_of` answers."""
    from nxs.suite.schema_base import DeclarationError

    if isinstance(raised, DeclarationError):
        return Finding("", raised.fact, raised.alternatives)

    return refusal_of(raised)


class _Output:
    """One of the tool's output streams while a command runs. It notes a write or a flush its pipe refused,
    so a broken pipe is known for the output's own whatever the stream still holds: under
    `PYTHONUNBUFFERED` a refused line stays in no buffer. Every other attribute is the stream's."""

    def __init__(self, stream: TextIO):
        self._stream = stream
        self._refused = False

    def write(self, text: str) -> int:
        try:
            return self._stream.write(text)
        except BrokenPipeError:
            self._refused = True
            raise

    def flush(self) -> None:
        try:
            self._stream.flush()
        except BrokenPipeError:
            self._refused = True
            raise

    def reader_closed(self) -> bool:
        """Whether the stream's reader closed: its pipe refused a write, or refuses the lines the stream
        still holds. Another pipe's break, such as a child's input, leaves both untrue."""
        try:
            self.flush()
        except BrokenPipeError:
            return True

        return self._refused

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


@contextlib.contextmanager
def _watched_outputs() -> Iterator[List[_Output]]:
    """The tool's output streams, stdout and stderr, each an `_Output` while the command runs."""
    real = sys.stdout, sys.stderr
    watched = [None if stream is None else _Output(stream) for stream in real]
    sys.stdout, sys.stderr = watched
    try:
        yield [output for output in watched if output is not None]
    finally:
        sys.stdout, sys.stderr = real


def _flush(outputs: List[_Output]) -> None:
    """Write out what the tool's output streams hold."""
    for output in outputs:
        output.flush()


def _reader_closed(closed: List[_Output], refusal: Optional[str]) -> int:
    """The end of a command whose reader closed the output streams `closed`,
    as `nxs describe | head -5` or `nxs compose 2>&1 | head -1` does: the
    lines still buffered go to the null device, so the interpreter's last
    flush raises nothing, and the status is the one a shell reads for a
    process SIGPIPE ended. The `refusal` a command ended in is still said
    on stderr, where its reader is there."""
    for output in closed:
        _to_null(output)
    if refusal is not None and sys.stderr is not None:
        try:
            print(refusal, file=sys.stderr, flush=True)
        except BrokenPipeError:
            _to_null(sys.stderr)

    return 128 + signal.SIGPIPE


def _to_null(stream: TextIO) -> None:
    """Point the descriptor `stream` writes to at the null device."""
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, stream.fileno())
    os.close(null)


def _main():
    argv = _node_rewrite(sys.argv)
    if (gone := retired(argv)) is not None:
        # A command line of release 1.2.0 names the command that does its work and runs nothing.
        from nxs import term
        term.refusal_line(*gone)
        return 2
    parser = build_parser(_repairs(argv))
    _autocomplete(parser)
    args = parser.parse_args(argv[1:])
    if os.environ.get("SUDO_USER") and os.geteuid() == 0:
        # The tool asks for root per step; a whole run under sudo would put
        # the state and the config where the operator's shell never looks.
        sys.exit("nxs: do not run under sudo; it asks when it needs root")
    from nxs import generations

    if (said := generations.at_start()) is not None:
        print(said, file=sys.stderr)
    # The first command of the boot a compose stopped for runs the generation that waited for it.
    generations.settle_at_start(lambda line: print(line, file=sys.stderr))
    if args.command in REPAIRS:
        return _beside(args)

    from nxs import actions

    if _reaches(args) and (refused := actions.libraries_refusal()) is not None:
        # A host without its libraries runs no device: the fact, before any bus.
        return refused
    return _dispatch(args, actions)


def _autocomplete(parser) -> None:
    try:
        import argcomplete
        argcomplete.autocomplete(parser)
    except ImportError:
        pass


def _reaches(args) -> bool:
    """Whether the command reaches a device: a compose that is no dry run, and a run or a set of any node
    but the host."""
    if args.command in ('run', 'set'):
        return not _the_host(args.node)
    return args.command in ('up', 'down', 'generate') or (
        args.command == 'compose' and not getattr(args, 'dry_run', False))


def _the_host(token) -> bool:
    """Whether `token` names the host node: `host`, or the host node of the current generation's declaration."""
    if token == HOST:
        return True
    from nxs import generations
    from nxs.suite import schema

    current = generations.current()
    if token is None or current is None:
        return False
    try:
        host = schema.load(str(current.declaration_file())).graph.host()
    except schema.DeclarationError:
        # The action refuses that declaration with its line (`actions.current_refusal`).
        return False

    return host is not None and token == host.name


#: The commands beside the actions, each `(module, function)`, imported when it runs. `generate` is the
#: command line's own run (`_generate`).
_BESIDE = {
    'mcp': ('nxs.mcp_server', 'cmd_mcp'),
    'install': ('nxs.install', 'cmd_install'),
    'personality': ('nxs.personality.cli', 'run_host_command'),
}


def _dispatch(args, actions) -> int:
    """The command's run: an action, `generate`, a command beside them, else a command a package
    registered, handed the pod actions' opener of a device its flags address (`args.open_target`)."""
    if args.command in ACTIONS:
        return actions.route(args.command, args)
    if args.command == 'generate':
        return _generate(args)
    if args.command in _BESIDE:
        return _beside(args)
    from nxs import commands
    from nxs.personality.flagged_pod import open_transport

    registered = {command.name: command for command in commands.registered()}
    args.open_target = open_transport

    return registered[args.command].run(args)


def _generate(args) -> int:
    """`nxs generate`, handed what runs beside the run: nxsd's bring-ups and the roots that run
    (`nxs.actions.resident`)."""
    from nxs import generate
    from nxs.actions import resident
    from nxs.generate_resident import Beside

    return generate.cmd_generate(args, Beside(resident.settled, resident.running))



def _beside(args) -> int:
    """The run of a command of `_BESIDE`, its module imported as it runs."""
    module, name = _BESIDE[args.command]
    return getattr(importlib.import_module(module), name)(args)


if __name__ == '__main__':
    sys.exit(main())
