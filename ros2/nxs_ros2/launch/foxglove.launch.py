# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Foxglove for the NXS camera links: the Foxglove bridge, started again
when it ends. Each camera node publishes `image_raw`. An encoder drawn into
`ros2` adds `image_raw/compressed` (JPEG) or `image_raw/h264` (H.264 as
Foxglove's video message) in the link's namespace, which the bridge serves.
Usage: ros2 launch nxs_ros2 foxglove.launch.py [port:=8765]."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

#: The Foxglove bridge's TCP port, the bridge's own default.
BRIDGE_PORT = 8765
#: Seconds the bridge waits after it ended before it starts again.
RESPAWN_S = 2.0


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("port", default_value=str(BRIDGE_PORT), description="the Foxglove bridge's TCP port"),
        Node(package="foxglove_bridge", executable="foxglove_bridge", name="foxglove_bridge",
             parameters=[{"port": LaunchConfiguration("port")}], respawn=True, respawn_delay=RESPAWN_S,
             output="screen")])
