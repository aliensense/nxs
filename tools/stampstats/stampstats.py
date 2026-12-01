#!/usr/bin/env python3
# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""stampstats: a bench tool beside `nxs`, not one of its commands.

Subscribe to NXS topics for a while and judge their header stamps: the
period's median, the p99 deviation from it, the largest gap in periods and
the gaps above two periods, one line per topic. Each `--pair A:B` matches
the two topics' frames by nearest stamp and prints the A-B skew, one line
per pair.
"""

import argparse
import statistics
import sys
import time


def sink(stamps, arrivals, topic):
    """The callback that keeps each message of `topic`: its header stamp and
    its arrival, both nanoseconds on the realtime clock the stamps run on."""
    def on_msg(msg):
        stamps[topic].append(msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec)
        arrivals[topic].append(time.time_ns())
    return on_msg


def judge(s):
    """The cadence of one topic's stamps `s` (ns, in order): the span, the
    rate, the period's median, the p99 deviation from it, the largest period
    in medians, the periods over two medians, and the samples those gaps
    swallowed (a period of k medians hides k - 1)."""
    periods = [b - a for a, b in zip(s, s[1:])]
    median = statistics.median(periods)
    devs = sorted(abs(p - median) for p in periods)
    span = (s[-1] - s[0]) / 1e9
    return {"span_s": span, "rate_hz": (len(s) - 1) / span, "median_ns": median,
            "p99_dev_ns": devs[int(0.99 * (len(devs) - 1))],
            "largest_periods": max(periods) / median,
            "gaps": sum(1 for p in periods if p > 2 * median),
            "missing": sum(round(p / median) - 1 for p in periods if p > 1.5 * median)}


def pair(a, b, bound_ns):
    """Match the frames of two topics' stamps `a` and `b` (ns, in order):
    each frame of A takes the nearest frame of B within half of A's median
    period, each frame of B at most once. Unmatched frames count inside the
    two streams' overlap past its first second, since the subscriptions
    start and stop apart. The skew is A - B: its median, the p99 and the
    largest of its size, and the fraction of matches within `bound_ns`. A
    whole period of skew matches the neighbouring frame and reads near zero."""
    half = statistics.median(q - p for p, q in zip(a, a[1:])) / 2
    lo, hi = max(a[0], b[0]) + 1_000_000_000, min(a[-1], b[-1])
    skews, used_a, used_b = _match(a, b, half)
    return {"matched": len(skews),
            "unmatched_a": _unmatched(a, used_a, lo, hi),
            "unmatched_b": _unmatched(b, used_b, lo, hi),
            **_skew(skews, bound_ns)}


def _match(a, b, half):
    """The skews of the matched frames and the indices of A and of B they
    used: each frame of A takes B's nearest frame closer than `half`, unless
    an earlier frame of A took it."""
    skews, used_a, used_b, j = [], set(), set(), 0
    for i, t in enumerate(a):
        while j + 1 < len(b) and abs(b[j + 1] - t) <= abs(b[j] - t):
            j += 1
        if abs(b[j] - t) < half and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            skews.append(t - b[j])
    return skews, used_a, used_b


def _unmatched(stamps, used, lo, hi):
    """The frames of `stamps` from `lo` to `hi` whose index is not in `used`."""
    return sum(1 for i, t in enumerate(stamps) if lo <= t <= hi and i not in used)


def _skew(skews, bound_ns):
    """The skews' median, the p99 and the largest of their size, and the
    fraction within `bound_ns`; zeros when nothing matched."""
    if not skews:
        return {"median_ns": 0, "p99_ns": 0, "max_ns": 0, "within": 0.0}
    sizes = sorted(abs(d) for d in skews)
    return {"median_ns": statistics.median(skews),
            "p99_ns": sizes[int(0.99 * (len(sizes) - 1))],
            "max_ns": sizes[-1],
            "within": sum(1 for d in sizes if d <= bound_ns) / len(sizes)}


def parse(argv):
    """The command line: the seconds, the topics with their types, the
    pairs as (A, B) topic tuples and the skew bound in microseconds."""
    parser = argparse.ArgumentParser(prog="stampstats.py", description=__doc__.strip(),
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("seconds", type=float, help="how long to subscribe")
    parser.add_argument("topics", nargs="+", metavar="TOPIC:TYPE", help="a topic and its type, imu or info")
    parser.add_argument("--pair", action="append", default=[], metavar="TOPIC_A:TOPIC_B",
                        help="match two of the topics' frames by nearest stamp and print the A-B skew (repeatable)")
    parser.add_argument("--skew-bound-us", type=float, default=50.0,
                        help="the skew a matched pair counts as aligned within (default 50 us). A GMSL2 "
                             "link's GPIO forward skew is a few us, so 50 us is a first bound, to re-set "
                             "from the rig's first measurement")
    args = parser.parse_args(argv)
    specs = [arg.rsplit(":", 1) for arg in args.topics]
    if any(len(spec) != 2 or spec[1] not in ("imu", "info") for spec in specs):
        parser.error("each topic takes a type: TOPIC:imu or TOPIC:info")
    names = {topic for topic, _ in specs}
    pairs = [tuple(arg.split(":")) for arg in args.pair]
    if any(len(p) != 2 or not set(p) <= names for p in pairs):
        parser.error("--pair takes TOPIC_A:TOPIC_B, two of the topics given")
    return args.seconds, specs, pairs, args.skew_bound_us


def main() -> int:
    seconds, specs, pairs, bound_us = parse(sys.argv[1:])
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import CameraInfo, Imu

    types = {"imu": Imu, "info": CameraInfo}
    rclpy.init()
    node = Node("stampstats")
    qos = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT, history=HistoryPolicy.KEEP_LAST, depth=500)
    stamps = {topic: [] for topic, _ in specs}
    arrivals = {topic: [] for topic, _ in specs}
    subs = [node.create_subscription(types[kind], topic, sink(stamps, arrivals, topic), qos)
            for topic, kind in specs]
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
    del subs
    node.destroy_node()
    rclpy.shutdown()
    for topic, _ in specs:
        print(_topic_line(topic, stamps[topic], arrivals[topic]))
    for a, b in pairs:
        print(_pair_line(a, b, stamps, bound_us))
    return 0


def _topic_line(topic, s, arrivals):
    """The line of one topic's stamps `s` and their `arrivals` (ns)."""
    if len(s) < 3:
        return f"{topic}: {len(s)} messages"
    j = judge(s)
    lag = statistics.median(a - t for a, t in zip(arrivals, s)) / 1e6
    return (f"{topic}: n={len(s)} over {j['span_s']:.1f} s, rate {j['rate_hz']:.2f} Hz, "
            f"period median {j['median_ns'] / 1e6:.3f} ms, p99 dev {j['p99_dev_ns'] / 1e3:.0f} us, "
            f"largest {j['largest_periods']:.2f} periods, gaps>2 periods {j['gaps']}, "
            f"missing {j['missing']}, stamp-to-arrival median {lag:.1f} ms")


def _pair_line(a, b, stamps, bound_us):
    """The line of the pair of topics `a` and `b` over their `stamps`."""
    if len(stamps[a]) < 3 or len(stamps[b]) < 3:
        return f"pair {a} - {b}: {len(stamps[a])} and {len(stamps[b])} messages"
    p = pair(stamps[a], stamps[b], bound_us * 1e3)
    return (f"pair {a} - {b}: matched {p['matched']}, unmatched A {p['unmatched_a']} B {p['unmatched_b']}, "
            f"skew median {p['median_ns'] / 1e3:.1f} us, |skew| p99 {p['p99_ns'] / 1e3:.1f} us, "
            f"max {p['max_ns'] / 1e3:.1f} us, within {bound_us:.0f} us {p['within']:.4f}")


if __name__ == "__main__":
    sys.exit(main())
