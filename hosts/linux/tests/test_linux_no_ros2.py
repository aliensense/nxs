# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The plain Linux host on its fake machine (`conformance.tests.machine`), whose package names no ROS 2 and
installs none, with no ROS 2 recorded: a declaration that draws the `ros2` node composes with no traceback and
names nxsd for the camera node's row, and the view refuses, naming the sink chain's key and the GStreamer
source's own command."""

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
    assert composed.said.splitlines()[-1] == "cam0: ros2-cam0-A needs nxsd: sudo systemctl start nxsd"


def test_the_view_refuses_naming_the_sink_chain_and_the_sources_own_command(machine):  # noqa: F811
    entered, _composed_ = _composed(machine)
    with stages.tree_nodes():
        viewed = stages.typed(["cam0", "run", "view"])

    assert viewed.rc == 2
    assert viewed.said.splitlines()[-2:] == [
        f"cam0: {entered.package.directory / 'host.yaml'}: the {HOST} host states no frames.sink, the chain a "
        f"viewer shows a link's frames in", "  - gst-launch-1.0 nxssrc port=cam0 link=<link> ! <sink chain>"]
