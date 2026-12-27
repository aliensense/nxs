"""Optional stacks: a command whose dependency is absent answers one line."""
import importlib
import os
import sys
from typing import Sequence

#: The ROS 2 packages the camera node builds without, leaving out what each
#: serves (`ros2_costs`).
OPTIONAL_ROS_PACKAGES = ("foxglove_msgs", "foxglove_bridge")


def extra_requirements(extra: str) -> list:
    """The requirements the installed tool's metadata lists under `extra`
    (`mcp>=2,<3` for `mcp`), each without its marker; empty where no
    distribution is installed, as in a source tree."""
    from importlib import metadata

    try:
        listed = metadata.requires("aliensense-nxs") or []
    except metadata.PackageNotFoundError:
        return []
    found = []
    wanted = (f'extra=="{extra}"', f"extra=='{extra}'")
    for requirement in listed:
        spec, _, marker = requirement.partition(";")
        clauses = marker.replace(" ", "").split("and")
        if any(clause in wanted for clause in clauses):
            found.append(spec.strip())
    return found


def reinstall_step(why: str, pipx: bool = False) -> str:
    """The command that installs the platform wheel again, under the
    installer the tool runs under: pipx where the interpreter runs from an
    environment pipx made (`pipx_venv`), or with `pipx` where that
    environment has no pip to name. pipx's line carries `--force`, without
    which pipx reads the tool as installed and installs nothing, pip's
    `--upgrade`, without which pipx 1.0 keeps the installed release, and
    `--system-site-packages`, without which the viewer finds no GStreamer
    binding. Elsewhere the pip of that prefix, as a Modalix's virtual
    environment. `why` names what the wheel carries."""
    if pipx or pipx_venv():
        return f"pipx install --force --system-site-packages --pip-args=--upgrade aliensense-nxs ({why})"
    return f"{os.path.join(sys.prefix, 'bin', 'pip')} install --force-reinstall aliensense-nxs ({why})"


def release_step(version: str) -> str:
    """The command that installs the release `version` of the tool over this one, under the installer the tool
    runs under: pipx (`pipx_venv`), the environment's own pip, or uv where the environment carries none. The node
    packages beside the tool stay as they are."""
    if pipx_venv():
        return f"pipx install --force --system-site-packages aliensense-nxs=={version}"
    pip = os.path.join(sys.prefix, "bin", "pip")
    if not os.path.isfile(pip):
        return f"uv pip install --python {sys.executable} aliensense-nxs=={version}"
    return f"{pip} install aliensense-nxs=={version}"


def pipx_venv() -> bool:
    """Whether the interpreter runs from an environment pipx made: its
    prefix holds pipx's metadata file, wherever `PIPX_HOME` puts it."""
    return os.path.isfile(os.path.join(sys.prefix, "pipx_metadata.json"))


def install_line(extra: str) -> str:
    """The command that adds the optional stack `extra` to this install. In
    an environment pipx made, the `pipx inject` line names the extra's own
    requirements: pipx takes the tool itself as injected already and would
    add nothing for `aliensense-nxs[extra]`. Elsewhere, the `pip` line."""
    spec = f"'aliensense-nxs[{extra}]'"
    if pipx_venv():
        requirements = extra_requirements(extra)
        if requirements:
            return "pipx inject aliensense-nxs " + " ".join(f"'{r}'" for r in requirements)
        return f"pipx inject aliensense-nxs {spec}"
    return f"pip install {spec}"


def require(extra: str, module: str, what: str):
    """Import `module` for the optional stack `extra`, or raise ImportError
    naming the install (`<what> needs: <install_line(extra)>`)."""
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise ImportError(f"{what} needs: {install_line(extra)}") from exc


def ros2_costs(lacking: Sequence[str]) -> str:
    """What a camera node built without the optional ROS 2 packages
    `lacking` leaves out: the H.264 copy needs foxglove_msgs alone, the
    Foxglove launch both."""
    return "no image_raw/h264 topic and no Foxglove launch" if "foxglove_msgs" in lacking else "no Foxglove launch"
