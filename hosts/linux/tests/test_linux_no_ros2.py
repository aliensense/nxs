# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The plain Linux host on its fake machine (`conformance.tests.machine`), whose package names no ROS 2 and
installs none, with no ROS 2 recorded: a declaration that draws the `ros2` node composes with no traceback and
names nxsd for the camera node's row before the line of the NXS Pod its stopped link leaves, and the view
starts `nxssrc` on the link into the package's sink chain and names the window `nxssrc`'s refusal of a colour
link's image ends."""

from conformance import cases
from conformance.tests import stages
from conformance.tests.conftest import machine  # noqa: F401 (the fixture registers by import)

HOST = "linux"


def _composed(machine):  # noqa: F811
    """Rig 01 on the host with its `ros2` node drawn and no encoder, served and declared, then composed: the
    machine and the compose."""
    from aliensense_nxs_ros2 import ros2_package

    entered = machine(HOST)
    (case,) = [found for found in cases.load() if found.id == "rig-01"]
    doc = case.declaration(HOST)
    del doc["nodes"]["enc-cam0-a"], doc["connections"]["enc-cam0-a.encoded"]
    doc["connections"]["host.cam0.frames.A"] = ["ros2.frames"]
    entered.serve(doc)
    entered.declare(doc)
    assert ros2_package.recorded() is None
    with stages.tree_nodes():
        return entered, stages.typed(["compose"])


def test_a_declaration_that_draws_ros2_composes_and_names_nxsd_for_the_camera_nodes_row(machine):  # noqa: F811
    _entered, composed = _composed(machine)

    assert "Traceback" not in composed.said
    assert composed.said.splitlines()[-3:] == [
        "cam0: ros2-cam0-A needs nxsd: sudo systemctl start nxsd",
        "nxs-pod-cam0-a: its link gmsl.A is not up, so compose lands no personality on it", "  - nxs compose"]


def test_the_view_starts_nxssrc_on_the_colour_link_and_names_the_window_its_refusal_ends(
        machine, monkeypatch, tmp_path):  # noqa: F811
    """GStreamer's programs are the stand-ins of `nxs.tests.viewers`. The fake machine's link A carries a colour
    part, whose image is `bayer_rggb8`, which `nxssrc` hands on in no form. Its refusal fails the pipeline's
    start, so the stand-in ends that window with 255, the status `gst-launch-1.0` ends with there."""
    from nxs import generations
    from nxs.tests import viewers

    _composed(machine)
    assert "format=bayer_rggb8" in generations.current().named("capture/cam0-A").read_text().splitlines()
    log = viewers.stand_in(tmp_path, monkeypatch.setenv, ends={"A": 255})
    with stages.tree_nodes():
        viewed = stages.typed(["cam0", "run", "view"])

    assert viewed.rc == 1
    assert viewed.said.splitlines()[-1] == "cam0/A: its window ended with status 255"
    assert viewers.commands(log) == ["nxssrc port=cam0 link=A ! videoconvert ! autovideosink"]
