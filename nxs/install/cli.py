# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs install`'s parser and its exit status."""

from __future__ import annotations

from pathlib import Path

from nxs.discovery import PERSONALITY_DIR


def add_parser(sub) -> None:
    """Add `install` and its arguments to the tool's subparsers `sub`."""
    p = sub.add_parser("install", help="Install the release's wheels beside the tool and land its files under "
                                       "/opt/aliensense, and a personality or its .nxs into the store")
    p.add_argument("nodes", nargs="*", metavar="NODE|DIRECTORY",
                   help="a node of the release by its name (imx900) or its type (framos,imx900), with the "
                        "wheels it requires; a family (personality, camera, sensor) installs its own wheel. "
                        "With none named, every wheel of the release. A path (./my_imu, a .py or .yaml of a "
                        f"pair, a .tar.gz) is a personality, checked and copied into {PERSONALITY_DIR}. A "
                        "Click's or a camera head's .nxs lands alone in its type's directory there")
    p.add_argument("--from", dest="source", default=None, metavar="PATH",
                   help="the release's assets tarball, or the offline bundle directory that holds it "
                        "(default: the release page of this tool's version)")
    p.add_argument("--yes", action="store_true", help="accept the assets' license without the question")


def command(args) -> int:
    """Run `nxs install` with the parsed `args` and answer its exit status: the tool's commands linked
    (`commands.link_commands`), then the release's wheels the names take, then each directory in turn. The
    first refusal stops the rest. With no argument, every wheel."""
    from nxs import install
    from nxs.install import commands, directory

    commands.link_commands(print)
    arguments = list(getattr(args, "nodes", None) or [])
    paths = [a for a in arguments if install.is_path(a)]
    names = [a for a in arguments if not install.is_path(a)]
    if names or not paths:
        rc = install.attempt(lambda: install.run(names, getattr(args, "source", None),
                                                 bool(getattr(args, "yes", False))))
        if rc != 0:
            return rc
    for path in paths:
        rc = directory.install(Path(path), print)
        if rc != 0:
            return rc
    return 0


__all__ = ["add_parser", "command"]
