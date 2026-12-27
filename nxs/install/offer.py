# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs compose`'s question before it reads the declaration: the node types the declaration names that nothing
installed here describes, installed from the release on one yes. The release is read and checked first, and a
type no node of it offers is refused with the alternatives that fit its node: a host node's are the host
packages installed here and the release's own, a device's a personality of the operator's own."""

from __future__ import annotations

import sys
import tarfile
from typing import Callable, Dict, List, Optional, Set, Tuple

from nxs import install
from nxs.suite.schema_types import host_ports, type_alternatives
from nxs.install.refusal import InstallError


def absent(config_path: str) -> list[tuple[str, str]]:
    """The declaration's node types nothing installed here describes, each `(where, type)` in the
    declaration's order; [] for a declaration that does not read, which the loader refuses on its own."""
    from nxs import description

    found = []
    for name, node_type, parameters in _typed_nodes(_declaration(config_path)):
        try:
            description.of_type(node_type, parameters)
        except description.UnknownType:
            found.append((f"{config_path}.nodes.{name}.type", node_type))
        except Exception:      # noqa: BLE001 (a block that does not build: the loader names it)
            continue
    return found


def offer(config_path: str, assume_yes: bool = False, dry_run: bool = False,
          say: Callable[[str], None] = print) -> int:
    """Install the nodes of the release that offer the types `absent` finds, on one yes: `assume_yes` answers
    it. A run with no terminal, a dry run and a no refuse with the `nxs install` line, and a type no node of the
    release offers refuses with its alternatives. The install's lines and every refusal go to `say`, the action's
    answer. 0 when nothing is missing or the nodes installed, 1 when refused."""
    missing = absent(config_path)
    if not missing:
        return 0
    found = _offered_release(missing, dry_run, say, config_path)
    if found is None:
        return 1
    names = list(dict.fromkeys(found.offering(t).slug for _, t in missing))
    if not _yes(names, assume_yes, dry_run):
        install._refuse("", f"{config_path} names {', '.join(names)}, which this host has not installed",
                        " ".join(["nxs install", *names]), say=say)
        return 1
    return install.attempt(lambda: install.run(names, assume_yes=assume_yes, say=say, retry="nxs compose --yes"),
                           say)


def _yes(names: List[str], assume_yes: bool, dry_run: bool) -> bool:
    """Whether the install of `names` goes on: never on a dry run, else by `assume_yes`, else by a yes at the
    terminal."""
    if dry_run:
        return False
    if assume_yes:
        return True
    return sys.stdin.isatty() and input(f"install {', '.join(names)} from the release? [y/N] ").strip().lower() \
        in ("y", "yes")


def _declaration(config_path: str):
    """The declaration at `config_path` as YAML reads it; None where it does not read."""
    import yaml
    from nxs.store import load_yaml

    try:
        with open(config_path, encoding="utf-8") as fh:
            return load_yaml(fh)
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        return None


def _typed_nodes(raw) -> List[Tuple[str, str, dict]]:
    """Each node of a declaration that names its type: its name, its type and its parameters as written, an empty
    mapping where it writes none."""
    nodes = raw.get("nodes") if isinstance(raw, dict) else None
    found = []
    for name, spec in nodes.items() if isinstance(nodes, dict) else ():
        node_type = spec.get("type") if isinstance(spec, dict) else None
        if isinstance(node_type, str) and node_type.strip():
            parameters = spec.get("parameters")
            found.append((name, node_type.strip(), parameters if isinstance(parameters, dict) else {}))
    return found


def _offered_release(missing: List[Tuple[str, str]], dry_run: bool, say: Callable[[str], None],
                     config_path: str) -> Optional[install.Release]:
    """The release that offers a node of each `(where, type)` of `missing`; None with the refusal said to `say`
    where it does not read or offers no node of a type."""
    where, node_type = missing[0]
    try:
        # A dry run touches no file, so it reads a kept release alone.
        found = install.release(log=say, fetch=not dry_run)
        found.check()
    except InstallError as exc:
        install._refuse("", f"{where}: {node_type!r} is not installed here, and {exc}", *exc.alternatives, say=say)
        return None
    except (tarfile.TarError, OSError) as exc:
        install._refuse("", f"{where}: {node_type!r} is not installed here, and the release's assets do not "
                           f"read ({exc})", "nxs install --from <the release's assets tarball>", say=say)
        return None
    return found if _offers_every_type(found, missing, config_path, say) else None


def _offers_every_type(found: install.Release, missing: List[Tuple[str, str]], config_path: str,
                       say: Callable[[str], None]) -> bool:
    """Whether a node of `found` offers each type of `missing`; the first it does not is refused to `say`, with
    the alternatives of its node (`schema_types.type_alternatives`)."""
    hosts = _host_nodes(config_path)
    for where, node_type in missing:
        if found.offering(node_type) is None:
            install._refuse("", f"{where}: {node_type!r} names no node of the release {found.version}, and "
                               f"nothing installed here describes it",
                            *type_alternatives(node_type, found.nodes, where.rsplit(".", 2)[-2] in hosts), say=say)
            return False
    return True


def _host_nodes(config_path: str) -> Set[str]:
    """The nodes of the declaration at `config_path` that are host nodes by their connections: a port of the
    node a connection names is a port a host package installed here offers (`schema_types.host_ports`). Empty for
    a declaration that does not read."""
    ports: Dict[str, List[str]] = {}
    for node, port in _connection_ends(_declaration(config_path)):
        ports.setdefault(node, []).append(port)
    return {node for node, named in ports.items() if host_ports(named)}


def _connection_ends(raw) -> List[List[str]]:
    """Each `node.port` end the declaration `raw`'s connections name, as `[node, port]`."""
    connections = raw.get("connections") if isinstance(raw, dict) else None
    ends = []
    for start, targets in connections.items() if isinstance(connections, dict) else ():
        ends += [start, *(targets if isinstance(targets, list) else [targets])]
    return [str(end).split(".", 1) for end in ends if isinstance(end, str) and "." in end]


__all__ = ["absent", "offer"]
