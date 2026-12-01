"""Launch the NXS ROS 2 bridge from the suite declaration: one `nxs ros2 --pod
<name>` process per pod (one suite-mode process without a declaration);
`viz:=true` adds RViz2 and a static TF per pod. On a host where `nxsd` runs,
its bridge is the host's one and the launch starts none. The camera links are nxsd's: the
host's `up` program starts a camera node per link.
Usage: ros2 launch "$(nxs ros2 --launch-file)"."""

import importlib.util
import os
import re
import sys

if importlib.util.find_spec("nxs") is None:
    # `ros2 launch` runs this file under the distribution's interpreter, which
    # does not see an `nxs` installed with pipx. The package's own root goes
    # last on the path, behind every package that interpreter already has.
    package = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.append(os.path.dirname(package))

from nxs.stamp_modes import STAMP_MODES, STAMP_SYNCED

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, LogInfo, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

BASE_FRAME = "nxs"
#: nxsd's line in the holder lock: its name first, its pid last.
HOLDER_LINE = re.compile(r"nxsd\b.* \(pid (\d+)\)$")


def _declaration_pods():
    """(pod name, sanitized frame, its plan with no publication) per
    declaration pod, the plan on the camera link the declaration rides it
    on; an absent or unreadable declaration yields an empty list."""
    try:
        from aliensense_nxs_ros2.bridge import PodPlan, sanitize_ros_name
        from aliensense_nxs_ros2.semantics import pod_links
        from nxs.suite import declared_pods, default_config_path
        declared = declared_pods(default_config_path())
        links = pod_links(declared)
        return [(u.name, sanitize_ros_name(u.name),
                 PodPlan(u.name, u.name, [], None, *links.get(u.name, (None, None))))
                for u in declared]
    except Exception:
        return []


def _nxsd():
    """The pid of the nxsd that holds the roots on this host, read from the
    line of the store's holder lock (`nxs.store.HOLDER_LOCK`), whose bridge is the
    host's one; None for none, or for the tool's own holder: the launch then
    runs the bridges itself."""
    try:
        from nxs import store
        line = store.holder_of(store.run_dir() / store.HOLDER_LOCK) or ""
    except Exception:
        return None
    found = HOLDER_LINE.match(line)

    return int(found.group(1)) if found else None



def _viz_actions(context):
    """Deferred until launch so `viz` and `topic_base` resolve to
    strings: the RViz config is generated from the declaration, one Imu
    display per pod on its `imu` topic. The bridge publishes the topic for
    a pod whose served output rows plan one; the display of any other pod
    stays empty."""
    if LaunchConfiguration("viz").perform(context).lower() not in ("true",
                                                                   "1"):
        return []
    from aliensense_nxs_ros2.bridge import build_viz_rviz_config
    pods = _declaration_pods()
    displayed = [plan for _name, _frame, plan in pods]
    topic_base = LaunchConfiguration("topic_base").perform(context)
    rviz = Node(package="rviz2", executable="rviz2",
                arguments=["-d", build_viz_rviz_config(displayed, topic_base)],
                output="log")

    # One static transform per pod so RViz can place each frame, spread along
    # Y (real mounting is the consumer's URDF); positional args are the stable form.
    transforms = [
        Node(package="tf2_ros", executable="static_transform_publisher",
             output="log",
             arguments=["0", str(0.5 * i), "0", "0", "0", "0",
                        BASE_FRAME, frame])
        for i, (_, frame, _) in enumerate(pods)]

    return [rviz, *transforms]



def generate_launch_description():
    stamp = LaunchConfiguration("stamp")
    topic_base = LaunchConfiguration("topic_base")

    pods = _declaration_pods()
    pid = _nxsd()
    if pid is not None:
        bridges = [LogInfo(msg=f"nxsd (pid {pid}) serves the NXS Pods; "
                               "the launch starts no bridge")]
    elif pods:
        bridges = [ExecuteProcess(
            cmd=["nxs", "ros2", "--pod", name,
                 "--stamp", stamp, "--topic-base", topic_base],
            output="screen") for name, _, _ in pods]
    else:
        bridges = [ExecuteProcess(
            cmd=["nxs", "ros2", "--stamp", stamp, "--topic-base", topic_base],
            output="screen")]

    return LaunchDescription([
        DeclareLaunchArgument("stamp", default_value=STAMP_SYNCED,
                              description="header.stamp source: "
                                          + "|".join(STAMP_MODES)),
        DeclareLaunchArgument("topic_base", default_value="nxs",
                              description="leading topic namespace"),
        DeclareLaunchArgument("viz", default_value="false",
                              description="also start RViz + per NXS Pod static TF"),
        *bridges, OpaqueFunction(function=_viz_actions)])
