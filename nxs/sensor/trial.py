# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The trial of the click personalities: the Click an NXS Pod carries,
named where the pod runs nothing. Every personality the tool knows is
uploaded in turn, and the one whose sensor answers its probe stays running
from RAM (`named`). `nxs generate` asks it for an NXS Pod on a bare bus
that runs nothing, and seeds the declaration with the answer."""

from typing import Callable, List, Optional, Tuple

from nxs._generated_constants import RunnerStates
from nxs.personality.capabilities import stated_bus
from nxs.personality.client import running_socket
from nxs.image_program import dump
from nxs.time_sync import activate_driver, run_driver


def candidates() -> List[Tuple[str, type, dict]]:
    """The (module, class, config) trials: every personality the tool
    knows, I2C first, then SPI, UART last. A two-bus part is tried once
    per bus."""
    from nxs.discovery import ClickPersonalityNotFound, known_click_personalities, load_click_personality
    passes = {"i2c": [], "spi": [], "uart": [], "other": []}
    for name in known_click_personalities():
        try:
            cls = load_click_personality(name)
        except ClickPersonalityNotFound:
            continue
        buses = tuple(getattr(cls, "BUSES", None) or ())
        if not buses:
            buses = (getattr(cls, "BUS", None) or "other",)
        for bus in buses:
            config = {"bus": bus} if len(buses) > 1 else {}
            passes.get(bus, passes["other"]).append((name, cls, config))
    return passes["i2c"] + passes["spi"] + passes["uart"] + passes["other"]


def identity_note(cls) -> str:
    """` (WHO_AM_I 0xA9, I2C 0x68/0x69)` from a personality's declared
    identity, or nothing for a part without one."""
    parts = []
    values = getattr(cls, "WHO_AM_I_VALUES", None) or []
    if values:
        parts.append(f"WHO_AM_I 0x{int(values[0]):02X}")
    addrs = getattr(cls, "I2C_ADDRS", None) or []
    if addrs:
        parts.append("I2C " + "/".join(f"0x{int(a):02X}" for a in addrs))
    return f" ({', '.join(parts)})" if parts else ""


def _restore(t, ran: Optional[int], report: Callable[[str], None]) -> None:
    """Leave the pod as the trials found it: the store socket that ran runs
    again; a RAM-only personality cannot come back, so the last trial is
    cleared."""
    if ran is None:
        t.vm_reset()
        return
    activate_driver(t, ran)
    if running_socket(t) != ran:
        report(f"the personality of store socket {ran} did not come back; "
               f"nxs describe <nxs-pod> shows what runs")


def detect(t, report: Callable[[str], None] = lambda line: None) -> Optional[str]:
    """Upload each candidate and run it; the first whose sensor answers stays
    running and its name is returned. None when nothing answers, with the
    Click personality that ran before put back. `report` takes one line per trial."""
    state = RunnerStates.RunnerState
    ran = running_socket(t)
    for name, cls, config in candidates():
        label = name if not config else f"{name} ({config['bus']})"
        try:
            img = dump(cls().compile(dict(config)))
        except Exception as e:             # noqa: BLE001 (the personality's own code)
            report(f"{label}: skipped ({type(e).__name__}: {e})")
            continue
        t.upload_image(img)
        if run_driver(t) != state.MEASURING:
            report(f"{label}: no answer")
            continue
        report(f"{name} answers{identity_note(cls)}")
        return name
    _restore(t, ran, report)
    return None


def named(client, label: str, report: Callable[[str], None]) -> Tuple[str, str]:
    """The type of the click personality the NXS Pod `client` reaches, which runs nothing, is named by
    (`detect`), with the bus it answered on where a declaration has to state it (`stated_bus`); both "" where
    no sensor answers. `report` takes the trial's lines, the first led by the pod's `label`."""
    report(f"{label}: runs nothing; trying every personality")

    name = detect(client, report=lambda line: report(f"  {line}"))

    return (name, stated_bus(client)) if name else ("", "")
