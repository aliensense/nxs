# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Modalix's own boot entry on its fixture machine (`conformance.tests.machine`): a changed boot table lands in
both boot slots and in U-Boot's `dtbos` through `sudo -n`, and a Modalix that boots no camera bus names the bus
overlay in `dtbos` first."""

from pathlib import Path

import pytest

from conformance.tests import boots, stages
from conformance.tests.conftest import board, machine  # noqa: F401 (the fixtures register by import)
from hosts.modalix.tests.fakes import CARRIER, SLOTS


def test_a_changed_modalix_boot_table_lands_in_both_slots_and_dtbos_through_sudo_n(board):
    entered, log = board("modalix")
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
