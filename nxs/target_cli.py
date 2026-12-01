"""The node grammar a command line rewrites: `nxs <node> run|set` to the
action with the node it addresses, and the command lines of release 1.2.0
this release answers with the command that does their work."""

import re

#: The tool's commands: the first word after the flags that is no node.
COMMANDS = frozenset({"compose", "up", "down", "describe", "run", "set", "generate", "install", "mcp",
                      "personality", "ros2"})
#: The flags before the command that take a value of their own.
_VALUED = frozenset({"-t", "--transport", "--local-node-id", "-b", "--bus", "-p", "--port",
                     "--baud", "--mtu", "--remote-node-id", "-a", "--addr"})
#: Release 1.2.0's flag before the command that named the NXS Pod in front of its word (`--unit imu-front`).
_UNIT = "--unit"


def first_word(argv) -> int:
    """The index in `argv` of the first word after the flags, `len(argv)` where none follows them."""
    at = 1
    while at < len(argv) and argv[at].startswith("-"):
        at += 2 if argv[at] in _VALUED else 1
    return at


def _missing_value(flag):
    """Refuses `flag` with no value as argparse refuses a flag missing its own: the usage, then the error."""
    from nxs.cli import build_parser

    build_parser().error(f"argument {flag}: expected one argument")


def _pod_first(argv):
    """`nxs --unit <pod> …` and `nxs --unit=<pod> …` to `nxs <pod> …`: release
    1.2.0's flag named the NXS Pod in front of the word, so the line then reads
    as that pod-first line does. A `--unit` with no value is refused."""
    at, pod, kept = 1, None, []
    while at < len(argv) and argv[at].startswith("-"):
        flag, valued, value = argv[at].partition("=")
        if flag == _UNIT:
            pod, at = _unit_pod(argv, at, valued, value)
            continue
        step = 2 if argv[at] in _VALUED else 1
        kept += argv[at:at + step]
        at += step
    return argv if pod is None else [argv[0], *kept, pod, *argv[at:]]


def _unit_pod(argv, at: int, valued: str, value: str):
    """`(pod, index after it)` of the `--unit` at `argv[at]`, its value after `=` where `valued`, else the
    next word. A `--unit` with no value is refused."""
    pod = value if valued else (argv[at + 1] if at + 1 < len(argv) else "")
    if not pod or (not valued and pod.startswith("-")):
        _missing_value(_UNIT)
    return pod, at + (1 if valued else 2)


def _node_rewrite(argv):
    """`nxs <node> run|set …` to `nxs run|set --node <node> …`, after
    `--unit <pod>` is read as the pod in front of the word: the node decides
    what runs, the action what happens. Every other command line stands as it
    is."""
    argv = _pod_first(argv)
    at = first_word(argv)
    if at + 1 >= len(argv) or argv[at] in COMMANDS or argv[at + 1] not in ("run", "set"):
        return argv
    return [*argv[:at], argv[at + 1], "--node", argv[at], *argv[at + 2:]]


_POD = "<nxs-pod>"
#: Each command line of release 1.2.0 that this release has not, by its words, with the one command that
#: does its work. `cam`'s words were the camera port's (`nxs cam0 A on`).
RETIRED = {
    ("assets",): "nxs install",
    ("assets", "install"): "nxs install",
    ("tune",): "nxs generate --freeze",
    ("host", "info"): "nxs describe host",
    ("host", "modes"): "nxs describe host",
    ("switch",): "nxs compose",
    ("probe",): "nxs describe",
    ("status",): "nxs describe",
    ("upload",): f"nxs {_POD} run upload <name>",
    ("caps",): f"nxs describe {_POD}",
    ("recover",): f"nxs {_POD} run bootloader",
    ("reboot",): f"nxs {_POD} run reboot",
    ("confirm-fw",): f"nxs {_POD} run confirm",
    ("identify",): f"nxs {_POD} run identify",
    ("push-fw",): f"nxs {_POD} run firmware <image>",
    ("get",): f"nxs describe {_POD}",
    ("map",): f"nxs {_POD} run check",
    ("map", "check"): f"nxs {_POD} run check",
    ("stream",): f"nxs {_POD} run view",
    ("store",): "nxs compose",
    **{("store", word): "nxs compose" for word in ("ls", "save", "rm", "clear", "cycle")},
    ("timesync",): "nxs compose",
    ("cam",): "nxs describe <port>",
    ("cam", "on"): "nxs up <port>",
    ("cam", "off"): "nxs down <port>",
    ("cam", "stream"): "nxs host run view <port>",
    ("cam", "capture"): "nxs up <port>",
    ("cam", "status"): "nxs describe <port>",
    ("cam", "caps"): "nxs describe <port>/<link>",
    ("cam", "get"): "nxs describe <port>/<link>",
    ("cam", "set"): "nxs <camera node> set <parameter>=<value>",
    ("calibrate",): f"nxs {_POD} run calibrate",
    **{("calibrate", word): f"nxs {_POD} run calibrate {word}"
       for word in ("gyro", "accel", "mag", "encoder-zero", "show", "reset")},
    ("commission",): f"nxs {_POD} run commission",
    ("on",): "nxs up",
    ("off",): "nxs down",
}
#: `upload -o <file>` compiled alone, with no NXS Pod.
_UPLOAD_ALONE = "nxs personality check <path> -o <file>"
#: The words release 1.2.0 took after an NXS Pod's name (`nxs imu-front status`, `--unit imu-front`), where
#: they differ from the bare word's.
_POD_WORDS = {"probe": f"nxs describe {_POD}", "status": f"nxs describe {_POD}", "ros2": f"nxs ros2 --pod {_POD}"}
_POD_VERBS = frozenset({"upload", "caps", "recover", "reboot", "confirm-fw", "identify", "push-fw", "get",
                        "map", "stream", "store", "timesync", "calibrate", "commission", *_POD_WORDS})
#: The words release 1.2.0 took after a camera port, its links between: the command that does each one's
#: work at the port (`{port}`), at each link named (`{at}`) or at the one link named (`{one}`).
_PORT_WORDS = {"on": "nxs up {one}", "off": "nxs down {port}", "stream": "nxs host run view {at}",
               "capture": "nxs up {port}", "status": "nxs describe {one}", "caps": "nxs describe {one}",
               "get": "nxs describe {one}", "set": "nxs <camera node> set <parameter>=<value>"}
#: The word release 1.2.0 read after a camera port that had none (`nxs cam0 A`).
_PORT_ALONE = "status"
#: A camera port's name: the host's camera connector.
_PORT = re.compile(r"cam\d+")


def _said(words):
    """The fact of a command line of release 1.2.0, by the words its user typed."""
    return f"nxs {' '.join(words)}: a command of release 1.2.0"


def retired(argv):
    """`(fact, next command)` for a command line of release 1.2.0 that this release has not, None for any
    other. It reads the line the node grammar rewrote, so a live `nxs <node> run|set` line is never one."""
    words = argv[first_word(argv):]
    if not words or words[0] in COMMANDS:
        return None
    if (said := _line(words)) is not None:
        return said
    if words[1:2] == ["describe"] and ":" not in words[0] and not _PORT.fullmatch(words[0]):
        # Release 1.2.0 never ran a node before `describe`: the fact is where the node goes.
        return f"nxs {words[0]} describe: the node follows describe", f"nxs describe {words[0]}"
    # One node in front of a retired line answers with that line, as release 1.2.0's `--unit <node>` did.
    return _line(words[1:])


def _line(words):
    """`(fact, next command)` for `words` that begin a command line of release 1.2.0, None for any other."""
    if not words or words[0] in COMMANDS:
        return None
    if (said := _retired_words(words)) is not None:
        return said
    return _addressed(words)


def _retired_words(words):
    """`(fact, next command)` for `words` that begin with a retired command's own words, None for others."""
    if tuple(words[:2]) in RETIRED:
        return _said(words[:2]), RETIRED[tuple(words[:2])]
    if (words[0],) in RETIRED:
        alone = words[0] == "upload" and ("-o" in words or "--output" in words)
        return _said(words[:1]), _UPLOAD_ALONE if alone else RETIRED[(words[0],)]
    return None


def _addressed(words):
    """`(fact, next command)` for `words` that name a camera port, its links after it, or an NXS Pod in front
    of a word of release 1.2.0; None for any other."""
    port, links, rest = _port_links(words)
    if rest:
        verb, typed = rest[0], len(words) - len(rest) + 1
    elif _PORT.fullmatch(port):
        verb, typed = _PORT_ALONE, len(words)
    else:
        return None
    if _PORT.fullmatch(port) and verb in _PORT_WORDS:
        return _port_line(words[:typed], port, links, verb)
    if verb in _POD_VERBS:
        return _said(words[:typed]), _POD_WORDS.get(verb) or RETIRED[(verb,)]
    return None


def _port_links(words):
    """`(port, links, rest)` of `words`: the first word up to a colon, the links named after its colon or as
    the words after it, and the words after those."""
    port, _, colon = words[0].partition(":")
    links = [colon.upper()] if colon else []
    rest = words[1:]
    while not colon and rest and rest[0].upper() in ("A", "B"):
        links.append(rest.pop(0).upper())
    return port, links, rest


def _port_line(typed, port: str, links, verb: str):
    """`(fact, next command)` of the words `typed` that state `verb` at the camera port `port`'s `links`."""
    at_links = " ".join(f"{port}/{link}" for link in links) or port
    one = f"{port}/{links[0]}" if len(links) == 1 else port
    return _said(typed), _PORT_WORDS[verb].format(port=port, at=at_links, one=one)
