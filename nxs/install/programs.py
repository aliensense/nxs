# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Each installed block's `install` program, run by `nxs install`.

A program (`nxs.owner.Program`) runs for no resource at the value 0, with the action's say and its `--from`
directory, and answers 0, the reboot code or a negative errno. Each block that states a callable `install` runs:
the owner block that claims this machine (`blocks.claiming`) first, a host's system package and system files
among them (`nxs.host.block.HostBlock.install`), then the `ros2` and `gstreamer` nodes', then every other by
type name, the order the guides print their lines in. A named install leaves the `ros2` and `gstreamer` nodes'
programs out (`leave`) and runs a node it names after this step. The step runs in a child of the tool's interpreter
(`run_installs`), since the tool imported the families before the install laid this release's wheels over them."""

from __future__ import annotations

import errno
import functools
import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any, Callable, Iterable, List, Optional, Sequence, Tuple

from nxs import blocks, packages
from nxs.install.privileged import Lacking, Refused, RootRefused
from nxs.install.refusal import InstallError

if TYPE_CHECKING:
    from nxs.owner import Run

#: The nodes whose programs run after the claiming owner's, in this order, before every other block's.
LEADING = ("ros2", "gstreamer")
#: The program of the child `run_installs` starts: the step run there (`main`), its answer its last line.
CHILD = "import sys\nfrom nxs.install import programs\nsys.exit(programs.main(sys.argv[1:]))"


def run_installs(say, source: Optional[str] = None, leave: Sequence[str] = ()) -> list[str]:
    """Run each installed block's `install` program but those of the types `leave` names (`run_programs`) in a
    child of the tool's interpreter, which reads the modules the wheels just landed. Each line the child prints
    is said with `say` as it comes. The bundle directory `source` names is its first argument, empty for none,
    and the types to leave are the rest. The types whose program ran, in order. InstallError names the refusal
    the child answers, and the child's exit where it ends with no answer."""
    with subprocess.Popen([sys.executable, "-c", CHILD, source or "", *leave], stdout=subprocess.PIPE,
                          text=True) as child:
        last = _said_but_last(child.stdout, say)
        answer = _answer(last) if child.wait() == 0 else None
    if answer is None:
        if last is not None:
            say(last)
        raise InstallError(f"the blocks' install programs ended with exit {child.returncode}", "nxs install")
    if "refused" in answer:
        raise InstallError(*answer["refused"])
    return list(answer["ran"])


def main(argv: Sequence[str]) -> int:
    """The child `run_installs` starts: the step run here with the bundle directory `argv` names first, empty
    for none, leaving the types the rest name, each line printed as it is said, then the answer as the last
    line, the types that ran or the refusal's fact and alternatives."""
    try:
        answer = {"ran": run_programs(functools.partial(print, flush=True), (argv[0] if argv else "") or None,
                                      argv[1:])}
    except InstallError as exc:
        answer = {"refused": [str(exc), *exc.alternatives]}
    print(json.dumps(answer), flush=True)
    return 0


def run_programs(say, source: Optional[str] = None, leave: Sequence[str] = ()) -> list[str]:
    """Run each installed block's `install` program in this process, the claiming owner block's first, its
    lines said with `say` and the bundle directory `source` names as the run's option (`nxs install --from`),
    then the `ros2` and `gstreamer` nodes' and every other that has one, by type name, and say `REBOOT NEEDED`
    once where any answered the reboot code. A program of a type `leave` names does not run. The types whose
    program ran, in that order. InstallError names the first type whose program refused, or whose root step
    refused (`_refusal`), and the programs after it do not run."""
    from nxs.owner import REBOOT, SOURCE, Run

    reboot = False
    ran = []
    for node_type, program in _ordered(blocks.claiming()):
        if node_type in leave:
            continue
        try:
            code = program(Run(resource=None, value=0, log=say, options={SOURCE: source}))
        except (Refused, RootRefused) as exc:
            raise _refusal(node_type, exc) from None
        if code not in (0, REBOOT):
            raise InstallError(f"{node_type}: its install program refused with {_named(code)}", "nxs install")
        reboot = reboot or code == REBOOT
        ran.append(node_type)
    if reboot:
        say("REBOOT NEEDED")
    return ran


def _ordered(claiming: Optional[Any]) -> List[Tuple[str, Callable[[Run], int]]]:
    """Each installed block's `install` program by the type it is installed as: the claiming one's first, then
    the `LEADING` nodes' in that order, then the others by type name."""
    def rank(held: Tuple[str, Any]) -> Tuple[bool, int, str]:
        node_type, block = held
        return (not _same(block, claiming), LEADING.index(node_type) if node_type in LEADING else len(LEADING),
                node_type)
    return [(node_type, block.install) for node_type, block in sorted(_installed(), key=rank)]


def _installed() -> List[Tuple[str, Any]]:
    """Each installed block that states an `install` program, once, with the first type name it is installed
    as, by type name."""
    found: List[Tuple[str, Any]] = []
    for node_type in sorted({ep.name for ep in packages.entry_points()}):
        block = blocks.find(node_type)
        if callable(getattr(block, "install", None)) and not any(_same(block, held) for _t, held in found):
            found.append((node_type, block))
    return found


def _refusal(node_type: str, refused: Exception) -> InstallError:
    """The refusal of the program of `node_type` whose root step `refused`: the type and the step's fact, then
    the program to install where the machine lacks one (`privileged.Lacking`), before `nxs install` again."""
    step = f"install {refused.program}, then nxs install" if isinstance(refused, Lacking) else "nxs install"

    return InstallError(f"{node_type}: {refused}", step)


def _said_but_last(lines: Iterable[str], say) -> Optional[str]:
    """Each of `lines` said as it comes but the last, which is the child's answer; the last, None for none."""
    last = None
    for line in lines:
        if last is not None:
            say(last)
        last = line.rstrip("\n")
    return last


def _answer(line: Optional[str]) -> Optional[dict]:
    """The child's answer its last line holds; None where that line holds none."""
    try:
        answer = json.loads(line or "")
    except ValueError:
        return None
    return answer if isinstance(answer, dict) and ("ran" in answer or "refused" in answer) else None


def _same(block: Any, other: Optional[Any]) -> bool:
    """Whether two blocks are one: the same object, or two of one class with equal state, as an entry point that
    names a class answers a new one each time it is read."""
    if block is other:
        return True
    return type(block) is type(other) and getattr(block, "__dict__", None) == getattr(other, "__dict__", None)


def _named(code: int) -> str:
    """A program's answer as a refusal names it: the errno's name, else the number."""
    return errno.errorcode.get(-code, str(code))
