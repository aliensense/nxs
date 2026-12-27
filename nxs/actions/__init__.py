# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The tool's six actions (ADR 0040) and the one way each starts.
`compose` records the declaration as a generation and activates it, `up`
and `down` bring a root up and park it, `describe` says what the rig, a
root, a node or a type is, `run` runs a program of a node's block, and
`set` sets a node's rows. Each is `(session, args) -> int` over the
session it runs in (`nxs.actions.session`), in the tool or under nxsd
alike. `route` starts one: an action that reads no root runs in the tool,
any other at nxsd where one answers on the socket (`nxs.requests`), else
in a holder this process takes for the one action. The package's modules
are named for what they handle, never for an action, so importing one
never rebinds an action's name."""

from __future__ import annotations

import argparse
import sys
from typing import Callable, List, Mapping, Optional

from nxs import generations, requests
from nxs.actions import generation, programs, readings, roots, values
from nxs.actions.session import Session, root_step
from nxs.finding import Finding
from nxs.holder import Holder, HolderBusy

#: The six actions, by the name a command and a request state.
ACTIONS: Mapping[str, requests.Action] = {"compose": generation.compose, "up": roots.up, "down": roots.down,
                                          "describe": readings.describe, "run": programs.run,
                                          "set": values.set_values}
#: The actions whose request may read no root, each with the test of its arguments that says so.
_ALONE: Mapping[str, Callable[[argparse.Namespace], bool]] = {
    "compose": lambda args: bool(args.dry_run), "describe": readings.alone, "run": programs.alone,
    "set": values.alone}
#: The actions that read the roots and change none, which take no holder of their own.
_READS = ("describe",)
#: The actions that refuse a declaration whose host node is another host's package.
_ACTING = ("up", "compose", "describe")
#: The actions that read the current generation's declaration: `run` and `set` where they name a node.
_CURRENT = ("up", "down", "run", "set")


def route(action: str, args: argparse.Namespace) -> int:
    """Start the action `action` with `args`: its exit status. `compose`
    and `describe` of the rig first refuse a camera host's per-user
    declaration with its move (`suite.stray_declaration`), and with `up`
    one whose host node is another host's package (`schema.acting_refusal`).
    An action that reads the current generation's declaration refuses one
    this release does not read, with status 2 (`current_refusal`). A
    compose with no declaration on a host that boots no camera bus takes
    the host's own boot step in the tool and records nothing
    (`generation.unbooted`). A compose records its generation in the tool
    first and hands on its number. A compose of a declaration the host
    does not keep as its own records none (`_aside`)."""
    alone = _asked_once(action, args)
    if (refused := _refused(action, args, alone)) is not None:
        return refused
    if alone():
        return ACTIONS[action](_session(None, args), args)
    if action == "compose" and args.rollback is None and args.out is None:
        return _recorded_compose(args)

    return _sent(action, args)


def _asked_once(action: str, args: argparse.Namespace) -> Callable[[], bool]:
    """Whether `action` with `args` reads no root (`_ALONE`), asked the first time a route reads it and held
    for that route: a describe's answer costs a load of the declaration."""
    answers: List[bool] = []

    def alone() -> bool:
        if not answers:
            answers.append(bool(_ALONE.get(action, lambda _args: False)(args)))

        return answers[0]

    return alone


def _refused(action: str, args: argparse.Namespace, alone: Callable[[], bool]) -> Optional[int]:
    """The status of the refusal `route` says before `action` starts (`_stray`, `_acting`, `current_refusal`),
    None where none refuses it. `alone` answers whether the action reads no root."""
    if (stray := _stray(action, args, alone)) is not None:
        from nxs import term

        term.refusal_text(stray)
        return roots.FAILED
    if (refused := _acting(action, args, alone)) is not None:
        _say(str(refused))
        return roots.FAILED
    if _reads_current(action, args) and (refused := current_refusal()) is not None:
        _say(refused)
        return roots.REFUSED

    return None


def _recorded_compose(args: argparse.Namespace) -> int:
    """A compose that records its generation in the tool first and hands on its number: aside for a declaration
    the host does not keep, the host's own boot step where it boots no camera bus."""
    if not generation.keeps(args):
        return _aside(args)
    if (booting := generation.unbooted(_session(None, args), args)) is not None:
        return booting
    recorded = generation.record(_say, args)
    if recorded is None:
        return roots.FAILED
    args = argparse.Namespace(**{**vars(args), "config": None, "generation": recorded.id})
    with generation.settling(recorded, getattr(args, "fdt", None)):
        return _sent("compose", args)


def _sent(action: str, args: argparse.Namespace) -> int:
    """`action` run at nxsd where one answers, else in a holder this process takes (`_held`)."""
    try:
        return requests.send(action, vars(args), {}, _said, lambda text: _ask(text, "no"), _root)
    except requests.NoResident:
        return _held(action, args)


def _acting(action: str, args: argparse.Namespace, alone: Callable[[], bool]):
    """The refusal of the declaration `args` names, else the platform's, for `action`, where its host node is
    another host's package: for `up`, `compose`, and `describe` of anything but a type or a drawing. None
    otherwise."""
    from nxs.suite import default_config_path, schema

    if action not in _ACTING or (action == "describe" and alone()):
        return None

    return schema.acting_refusal(getattr(args, "config", None) or default_config_path())


def _stray(action: str, args: argparse.Namespace, alone: Callable[[], bool]) -> Optional[str]:
    """The refusal of a per-user declaration that a camera host does not read, with its move, for `compose`
    and for `describe` of anything but a type or a drawing, where the platform's declaration is the one read;
    None otherwise."""
    from nxs.suite import default_config_path, stray_declaration

    if action not in _ACTING[1:] or (action == "describe" and alone()):
        return None

    return stray_declaration(getattr(args, "config", None) or default_config_path())


def _reads_current(action: str, args: argparse.Namespace) -> bool:
    """Whether `action` with `args` reads the current generation's declaration: `up` and `down`, and a `run` or a
    `set` that names a node."""
    return action in _CURRENT and (action in ("up", "down") or getattr(args, "node", None) is not None)


def current_refusal() -> Optional[str]:
    """The line that refuses the current generation's declaration where this release reads no declaration of its
    release, as one from before NXS 1.3.0 that an update leaves current (`release_key.read`): its fact and its
    next command. None where none is current and where its release reads."""
    from nxs.suite import release_key, schema
    from nxs.suite.schema_base import DeclarationError

    current = generations.current()
    if current is None:
        return None
    where = str(current.declaration_file())
    try:
        doc = schema.read_declaration(where)
        release_key.read(doc if isinstance(doc, dict) else {}, where)
    except DeclarationError as refused:
        return str(refused)

    return None


def libraries_refusal() -> Optional[int]:
    """The exit status of an action that reaches a device on a host whose
    executor or runner library is not there or does not load
    (`_libnxs_device.refusal`), its fact and its next steps printed; None
    where each library the host needs loads. The action then opens no bus:
    a pod or an NXS Hub it cannot run would read as silent hardware."""
    from nxs import term
    from nxs.personality import _libnxs_device

    refused = _libnxs_device.refusal()
    if refused is None:
        return None
    term.refusal(refused[0], *refused[1])
    return 1


def _held(action: str, args: argparse.Namespace) -> int:
    """Run `action` in this process, in a holder it takes and loads with the current generation; with none
    for an action that reads the roots alone. A holder another process holds refuses with its line, and an
    nxsd that holds the roots and answers on no socket yet is starting (`_starting`)."""
    if action in _READS:
        return ACTIONS[action](_session(None, args), args)
    try:
        held = Holder.take(_say)
    except HolderBusy as busy:
        _say(_starting(busy))
        return roots.REFUSED
    try:
        current = generations.current()
        if current is not None and action != "compose":
            held.load(current)
        return ACTIONS[action](_session(held, args), args)
    finally:
        held.close()


def _starting(busy: HolderBusy) -> str:
    """The line of the holder `busy` names, met once no nxsd answered on the socket: an nxsd's, which binds its
    socket right after it takes the roots, is one that is starting, so the command runs again; any other
    holder's own line."""
    pid = _nxsd_pid(busy)

    return str(busy) if pid is None else f"nxsd (pid {pid}) is starting: run this again"


def _nxsd_pid(busy: HolderBusy) -> Optional[str]:
    """The pid of the nxsd that holds the roots, None for another holder."""
    command, _, pid = busy.holder.rpartition(" (pid ")

    return pid.rstrip(")") if command.split(" ", 1)[0] == "nxsd" and pid else None


def _in_the_way(busy: HolderBusy) -> str:
    """The line of the holder `busy` names to a compose that nxsd does not run (`_aside`). nxsd holds the roots for
    as long as it runs, so the ways past it stand under its line; a command ends by itself."""
    from nxs.suite import host_config_path

    if _nxsd_pid(busy) is None:
        return str(busy)

    return str(Finding("", str(busy), ["sudo systemctl stop nxsd, then this command again",
                                       f"its text in {host_config_path()}, then nxs compose"]))


def _aside(args: argparse.Namespace) -> int:
    """`compose -c FILE` of a declaration the host does not keep as its own (`generation.keeps`): realized in a
    holder this process takes, from a generation staged in a store of its own that goes with the run, so the
    machine's store records none and nxsd never runs the file. Beside nxsd, which holds the roots, the holder
    refuses with its line and the ways past it (`_in_the_way`)."""
    import tempfile
    from pathlib import Path

    try:
        held = Holder.take(_say)
    except HolderBusy as busy:
        _say(_in_the_way(busy))
        return roots.REFUSED
    try:
        with tempfile.TemporaryDirectory(prefix="nxs-compose-") as aside:
            recorded = generation.record_aside(_say, args, Path(aside))
            if recorded is None:
                return roots.FAILED
            try:
                return generation.realize(_session(held, args), recorded, args)
            finally:
                # The roots close before the store they were handed goes.
                held.close()
    finally:
        held.close()


def _session(held: Optional[Holder], args: argparse.Namespace) -> Session:
    """A session of the tool's own process over `held`."""
    return Session(held, _say, _ask, _root, {}, bool(getattr(args, "json", False)), False)


def _say(text: str) -> None:
    print(text, flush=True)


def _said(line: str, to: str) -> None:
    """A line nxsd said, on the stream it names."""
    print(line, file=sys.stderr if to == "err" else sys.stdout, flush=True)


def _ask(text: str, default: str) -> bool:
    """`text` asked at a terminal, `default` taken where none is or nothing is typed."""
    if sys.stdin is None or not sys.stdin.isatty():
        return default == "yes"
    answer = input(f"{text} [{'Y/n' if default == 'yes' else 'y/N'}] ").strip().lower()

    return answer in ("y", "yes") if answer else default == "yes"


def _root(step) -> str:
    """A root step taken in this process (`session.root_step`)."""
    return root_step(step, _say)


__all__ = ["ACTIONS", "current_refusal", "libraries_refusal", "route"]
