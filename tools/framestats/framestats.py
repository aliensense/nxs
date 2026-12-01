#!/usr/bin/env python3
# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""framestats: a bench tool beside `nxs`, not one of its commands.

Take one frame of an NXS image topic and judge whether it is a picture: its
mean, its spread and its extremes, its flat rows and its rows of zeros, one
line per topic. A flat row is one whose first 300 bytes hold at most three
values, the fixed word a head streams in place of its pixels. A picture has
no flat row and no row of zeros.
"""

import argparse
import sys

#: The bytes of a row's start a flat row repeats one word over.
PREFIX = 300
#: The values a flat row's start holds at most: one word of up to three bytes.
FLAT_VALUES = 3
#: How long a topic may take to deliver its frame, in seconds.
WAIT_S = 15.0


def judge(msg) -> str:
    """One frame `msg` (sensor_msgs/Image) as its line: its size and
    encoding, mean, standard deviation, minimum and maximum, then its flat
    rows and its rows of zeros."""
    import numpy as np

    rows = np.frombuffer(bytes(msg.data), dtype=np.uint8).reshape(msg.height, msg.step)
    flat = sum(1 for row in rows if len(np.unique(row[:PREFIX])) <= FLAT_VALUES)
    zero = sum(1 for row in rows if not row.any())
    return (f"{msg.width}x{msg.height} {msg.encoding} mean {rows.mean():.1f} std {rows.std():.1f} "
            f"min {rows.min()} max {rows.max()}, flat rows {flat}, zero rows {zero}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("topics", nargs="+", metavar="TOPIC", help="an image topic, /nxs/cam0/B/image_raw")
    args = parser.parse_args()

    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image

    rclpy.init()
    node = Node("framestats")
    frames = {}
    for topic in args.topics:
        node.create_subscription(Image, topic, lambda msg, topic=topic: frames.setdefault(topic, msg),
                                 qos_profile_sensor_data)
    deadline = node.get_clock().now().nanoseconds + int(WAIT_S * 1e9)
    while len(frames) < len(args.topics) and node.get_clock().now().nanoseconds < deadline:
        rclpy.spin_once(node, timeout_sec=0.5)
    for topic in args.topics:
        print(f"{topic}: {judge(frames[topic])}" if topic in frames
              else f"{topic}: no frame within {WAIT_S:.0f} s")
    node.destroy_node()
    rclpy.shutdown()
    return 0 if len(frames) == len(args.topics) else 1


if __name__ == "__main__":
    sys.exit(main())
