"""Serial-port discovery shared by the CLI and the transports.
Autodetect lists USB-attached ports only (`port.vid is not None`): one match
is picked silently, several prompt on a terminal, none returns the empty string."""

import sys

from nxs.extras import require
from nxs import term

list_ports = require("cyphal", "serial.tools.list_ports", "the cyphal transport")


def autodetect_serial_port() -> str:
    """Device path of the single USB serial port, or `""` if zero or many
    match; several matches drop into a picker showing each description when
    stdin is a terminal, since a build or a script has no one to answer it."""
    candidates = sorted(
        (p for p in list_ports.comports() if p.vid is not None),
        key=lambda p: p.device,
    )
    if len(candidates) == 1:
        return candidates[0].device
    if len(candidates) > 1 and sys.stdin.isatty():
        return _picked(candidates)
    return ""


def _picked(candidates) -> str:
    """The device path of the port the picker's answer names, each port
    listed with its description, or `""` on Enter."""
    print()
    term.warn("Multiple USB serial ports found:")
    for i, p in enumerate(candidates, 1):
        desc = p.description or "(no description)"
        print(f"  {i}) {p.device}  — {desc}")
    while True:
        a = input("Pick port number (Enter to abort): ").strip()
        if not a:
            return ""
        try:
            return candidates[int(a) - 1].device
        except (ValueError, IndexError):
            term.err("Invalid choice — try again")
