"""Declarative suite management: one declaration describes every NXS pod attached
to this host; `nxs generate` transcribes reality into it, `nxs compose`
converges reality to it, `nxs describe` reports every node against it. Learned
state lives apart."""
import os
from typing import Optional, Tuple

_SYSTEM_CONFIG = "/etc/aliensense/suite.yaml"
#: The group the system declaration's directory is made for, which the I2C devices' group is.
_DECLARATION_GROUP = "i2c"


def _user_config_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return os.path.join(base, "aliensense", "suite.yaml")


def _camera_host() -> bool:
    """Whether a host block that is no fallback claims this machine (`blocks.claiming`): its one declaration
    is the system file nxsd reads, whoever runs the action."""
    from nxs import blocks

    host = blocks.claiming()

    return host is not None and not getattr(host, "fallback", False)


def declaration_directory(path: str) -> Optional[str]:
    """The directory of the declaration at `path` made for the declaration group (`_DECLARATION_GROUP`)
    through the root helper, as `nxs compose` makes it and `nxs generate` before it, where `path` is the
    system declaration of a camera host (`_camera_host`) and its directory does not stand yet: its line,
    `declaration directory <dir>`. None for any other path, and where the directory stands. A machine with no
    such group gets the directory without it."""
    import grp

    from nxs.install import privileged as root

    target = os.path.dirname(_SYSTEM_CONFIG)
    if os.path.dirname(os.path.abspath(path)) != target or os.path.isdir(target) or not _camera_host():
        return None
    try:
        group = ["-g", grp.getgrnam(_DECLARATION_GROUP).gr_name]
    except KeyError:
        group = []
    root.run(["install", "-d", "-m", "2775", *group, target])

    return f"declaration directory {target}"


def land(path: str, text: str, like: Optional[Tuple[int, int, int]] = None) -> None:
    """`text` at `path` whole (`write.landed`), with the mode, the owner and the group of `like` where one
    is given: how a declaration, its `hardware.yaml` and a copy kept beside it land. Where this user may not
    write there the root helper writes it, the system declaration's directory first made for its group
    where it does not stand (`declaration_directory`). `privileged.RootRefused`, which is no OSError, where
    the helper cannot write it either, and an OSError as the system raised it."""
    from nxs.install import privileged as root
    from nxs.suite import write

    try:
        write.landed(path, text, like)
    except PermissionError:
        declaration_directory(path)
        root.write_text(path, text, like)


_config_override: Optional[str] = None


def use_config_path(path: Optional[str]) -> None:
    """Resolve the declaration at `path` for the rest of the run, so every
    reader of it (the camera declaration, the laws, the ports' bring-up)
    follows `nxs compose -c`; None returns to the host's own."""
    global _config_override
    _config_override = os.path.abspath(path) if path else None


def default_config_path() -> str:
    """The declaration named for this run (`use_config_path`), else the
    host's own (`host_config_path`)."""
    if _config_override is not None:
        return _config_override
    return host_config_path()


def host_config_path() -> str:
    """The host's own declaration, whatever a run names: the system
    declaration when present, under root (the daemon runs the host's
    declaration, present or not yet) and on a camera host (its one
    declaration is the daemon's), else the XDG per-user one. A switch of it
    records a generation."""
    from nxs.install import privileged as root

    if os.path.exists(_SYSTEM_CONFIG) or root.is_root() or _camera_host():
        return _SYSTEM_CONFIG
    return _user_config_path()


def stray_declaration(config_path: str) -> Optional[str]:
    """The refusal when `config_path` is a camera host's absent system
    declaration and a per-user one stands, which no action reads there: the
    fact, then the move of it and its report, which first makes the
    directory as `nxs compose` does where it does not exist yet. None
    otherwise."""
    from nxs.suite.schema import hardware_path

    if (os.path.abspath(config_path) != os.path.abspath(_SYSTEM_CONFIG)
            or os.path.exists(_SYSTEM_CONFIG) or not _camera_host()):
        return None
    stray = _user_config_path()
    if not os.path.exists(stray):
        return None
    moved = [path for path in (stray, hardware_path(stray)) if os.path.exists(path)]
    target = os.path.dirname(_SYSTEM_CONFIG)
    move = f"mv {' '.join(moved)} {target}/"
    if not os.path.isdir(target):
        move = f"sudo install -d -m 2775 -g {_DECLARATION_GROUP} {target} && {move}"
    return (f"the declaration on this host is {_SYSTEM_CONFIG}, and {stray} is not read here\n"
            f"  - {move}")


def default_state_path() -> str:
    """`/var/lib/aliensense/state.yaml` where the machine has a shared store (`store.has_shared_store`), else
    the XDG data dir's."""
    from nxs import store

    if store.has_shared_store():
        return os.path.join(store.SYSTEM_STATE_DIR, "state.yaml")
    base = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
    return os.path.join(base, "aliensense", "state.yaml")


def declared_pods(path: str) -> list:
    """The NXS Pods of the declaration at `path` that its host node reaches, each with its routes
    (`pods.of` on the rig `schema.load` reads). DeclarationError for a declaration that does not
    load and for one a law refuses, at its first finding."""
    from nxs.personality import pods

    return pods.of(_judged(path))


def _judged(path: str):
    """The rig `schema.load` reads at `path`; DeclarationError where it does not load and at the first
    finding of its laws."""
    from nxs.suite import schema

    rig = schema.load(path)
    if rig.findings:
        first = rig.findings[0]
        raise schema.DeclarationError(f"{first.where}: {first.fact}" if first.where else first.fact,
                                      first.alternatives)
    return rig


def declared_devices(path: str) -> list:
    """The Cyphal devices of the declaration at `path` that its host node reaches, each with its routes
    and its registers (`pods.devices` on the rig `schema.load` reads). DeclarationError as
    `declared_pods` raises it."""
    from nxs.personality import pods

    rig = _judged(path)

    return pods.devices(rig.graph, rig.roots, rig.path)


def declaration_pod(pod_name: str):
    """A pod of the suite declaration by its name, as a node addresses it
    (`declared_pods`). Exits with one line on any miss."""
    from nxs.suite.schema import DeclarationError

    path = default_config_path()
    if not os.path.exists(path):
        raise SystemExit(f"an NXS Pod's name needs a declaration; none at {path}")
    try:
        declared = declared_pods(path)
    except (DeclarationError, OSError) as e:
        raise SystemExit(f"{pod_name}: {e}") from None
    for pod in declared:
        if pod.name == pod_name:
            return pod
    raise SystemExit(f"no NXS Pod named {pod_name!r} in {path}")
