# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's own boot entry on its fixture machine (`conformance.tests.machine`): a changed boot table lands in
both boot slots and in U-Boot's `dtbos` through `sudo -n`, and a Modalix that boots no camera bus names the bus
overlay in `dtbos` first."""

import shutil
from pathlib import Path

import pytest

from conformance.tests import boots, stages
from conformance.tests.conftest import board, machine  # noqa: F401 (the fixtures register by import)
from hosts.modalix.tests.fakes import CARRIER, SLOTS


def test_a_changed_modalix_boot_table_lands_in_both_slots_and_dtbos_through_sudo_n(board):
    """The machine boots before the compose, so the tool and libnxs read its boot's id, which tells the boot the
    compose wrote in from the next one, and the case reads no kernel's."""
    entered, log = board("modalix")
    entered.boot()
    with stages.tree_nodes():
        composed = stages.typed(["compose"])
        change = boots.change(entered)
        described = stages.typed(["describe"])

    assert change.installed == change.wanted, composed.said
    overlays = [path for path in change.wanted if path.endswith(".dtbo")]
    assert {Path(path).parent.as_posix() for path in overlays} == set(SLOTS), change.wanted
    assert CARRIER not in change.wanted["/boot/uboot.env"].decode()
    assert any(line.startswith("-n sh ") and line.endswith("/acts/modalix-boot-cam0/apply.sh")
               for line in log.read_text().splitlines())
    assert composed.rc == 3 and "cam0: reboot needed" in composed.said.splitlines(), composed.said
    assert "/boot/uboot.env waits for the next boot" in described.said


@pytest.mark.parametrize("declaration", ["no camera", "a camera port"])
def test_a_modalix_that_boots_no_camera_bus_names_the_bus_overlay_in_dtbos_first(board, declaration):
    """A Modalix whose camera buses stand nowhere: compose copies the bus overlay into both slots and names it in
    U-Boot's dtbos in place of the carrier's own, with or without a declared camera, and ends on the reboot."""
    entered, _log = board("modalix")
    boots.fresh(entered, declaration)
    with stages.tree_nodes():
        composed = stages.typed(["compose"])

    lines = composed.said.splitlines()
    assert composed.rc == 3 and "host: nxs-cam-buses.dtbo into /boot/boot-0 and /boot/boot-1" in lines, composed.said
    assert lines[-1] == "host: reboot needed", composed.said
    assert entered.package.loader().state()["overlays"] == ["nxs-cam-buses.dtbo"], composed.said
    for slot in SLOTS:
        assert entered.package.on_machine(f"{slot}/nxs-cam-buses.dtbo").is_file(), slot


def _redundant(dtbos: str, flag: int) -> bytes:
    """A copy of U-Boot's redundant environment naming `dtbos` alone, written with the flag `flag`."""
    import struct
    import zlib

    body = f"dtbos={dtbos}".encode() + b"\0\0"
    return struct.pack("<I", zlib.crc32(body)) + bytes([flag]) + body


def test_dtbos_set_by_hand_after_the_reboot_waits_for_the_next_boot_whichever_copy_holds_it(machine, monkeypatch):
    """`dtbos` is staged in b1 and set by hand after the reboot, in b2. `fw_setenv` writes one copy of U-Boot's
    redundant pair, here `uboot-redund.env`, and `uboot.env` keeps a time before b2 began: b2 has not booted the
    new `dtbos`."""
    import os

    from hosts.modalix.boot import DTBOS_KEY
    from nxs import store
    from nxs.host import roles

    boot = ["b1"]
    monkeypatch.setattr(store, "boot_id", lambda: boot[0])
    monkeypatch.setattr(store, "boot_started", lambda: 1000.0)
    monkeypatch.setattr(roles.time, "time", lambda: 1300.0)
    entered = machine("modalix")
    entered.lay_boot()
    boots.fresh(entered, "a camera port")
    loader = entered.package.loader()
    roles.entry_step(loader.entry(None))
    boot[0] = "b2"
    wanted = loader.entry(None).wanted[DTBOS_KEY].decode().strip()
    for name, flag, dtbos, at in (("uboot.env", 1, CARRIER, 900.0), ("uboot-redund.env", 2, wanted, 1200.0)):
        copy = entered.package.on_machine(f"/boot/{name}")
        copy.write_bytes(_redundant(dtbos, flag))
        os.utime(copy, (at, at))
    change = loader.entry(None)

    assert change.installed[DTBOS_KEY] == change.wanted[DTBOS_KEY], change.installed
    assert roles.took(entered.package, change, DTBOS_KEY) is False


@pytest.mark.parametrize("recorded", [True, False], ids=["staged", "no-record"])
def test_a_port_whose_environment_another_writer_dates_in_every_boot_asks_one_reboot_more_at_most(board, monkeypatch,
                                                                                                  recorded):
    """The camera buses are booted. The port's step was printed in one boot and run by hand, so the slots and `dtbos`
    hold what is wanted and the record says staged, or the records are gone. Another program writes a variable of
    U-Boot's environment in each boot, so its file is newer than the boot. The boot after the step cannot tell and
    asks one reboot more, and the one after that brings the port up."""
    import os

    from hosts.modalix.boot import DTBOS_KEY
    from nxs import owner, store
    from nxs.host import roles

    entered, _log = board("modalix", asks=True)
    entered.boot()
    with stages.tree_nodes():
        composed = stages.typed(["compose"])
        assert composed.rc == 4, composed.said
        port, change = boots.solved(entered), boots.change(entered)
        for path, data in change.wanted.items():
            boots.lay(entered, path, data if path != DTBOS_KEY else _redundant(data.decode().strip(), 1))
            os.utime(entered.package.on_machine(path), (900.0, 900.0))
        os.utime(entered.package.on_machine(DTBOS_KEY), (1200.0, 1200.0))
        for record in () if recorded else tuple((store.state_dir() / "boot-files").iterdir()):
            record.unlink()
        assert not roles.lacked(boots.change(entered)) and not entered.package.boots_no_camera_bus()
        monkeypatch.setattr(store, "boot_started", lambda: 1000.0)
        monkeypatch.setattr(roles.time, "time", lambda: 1300.0)
        ended = []
        for boot in ("b2", "b2", "b3", "b4"):
            monkeypatch.setattr(store, "boot_id", lambda: boot)
            ended.append(roles.setup(None, entered.package, port, print))
    assert ended == [owner.REBOOT, owner.REBOOT, 0, 0]


def test_a_rig_with_no_camera_comes_up_on_an_image_without_the_boot_slots(board):
    """An image without the two slots saves no U-Boot environment, and a port with no camera wants no overlay there: no
    line for U-Boot's prompt has an overlay to name."""
    entered, _log = board("modalix")
    for slot in SLOTS:
        shutil.rmtree(entered.package.on_machine(slot))
    for copy in ("boot/uboot.env", "boot/uboot-redund.env"):
        entered.package.on_machine(copy).unlink(missing_ok=True)
    declaration = boots.pod_with_click("modalix")
    entered.serve(declaration)
    entered.declare(declaration)
    with stages.tree_nodes():
        composed = stages.typed(["compose"])
        described = stages.typed(["describe"])

    assert composed.rc == 0 and "cam1: up, generation 1" in composed.said.splitlines(), composed.said
    assert "U-Boot" not in composed.said and described.rc == 0, composed.said + described.said
