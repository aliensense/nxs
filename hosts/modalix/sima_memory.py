# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The contiguous memory the Modalix's capture channels take, and the DMA
guard that sizes it.

The receiver's video driver allocates every capture buffer from the CMA
pool, at least 8 buffers a channel. The camera kernel package's kernel adds
a guard after each buffer (`video_guard_mb`) and after each channel's
scratch buffer (`scratch_guard_mb`), so a DMA block that runs on past a
lost frame end lands in memory nobody else holds. At the kernel's 48 MiB a
buffer takes 52.9 MB for a 1080p RAW10 frame, and three channels fill the
1.8 GB pool. At 32 MiB, still past the longest run measured (12 frames,
31 MB), four channels and their ISP contexts fit. The drivers are built
into the kernel, so the guard is a module parameter written at run time:
this package's udev rule writes it as each capture node appears."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

#: The guard after each capture buffer, MiB, a parameter of the receiver's video driver.
GUARD_PARAMETER = "sys/module/simaai_v4l2_video/parameters/video_guard_mb"
#: The guard after each channel's scratch buffer, MiB, a parameter of the DMA driver.
SCRATCH_PARAMETER = "sys/module/dw_axi_dmac_platform/parameters/scratch_guard_mb"
#: The guard the host runs, MiB, the one this package's udev rule writes.
GUARD_MB = 32
#: The buffers the video driver allocates a channel, its floor.
CAPTURE_BUFFERS = 8
#: The output buffers an ISP context holds.
ISP_BUFFERS = 8
#: The bytes of frame metadata the receiver writes after each frame.
FRAME_METADATA = 32
MB = 1 << 20


def read_mb(root: str, parameter: str) -> int:
    """A guard parameter's value, MiB; 0 on a kernel without it."""
    try:
        return int(Path(root, parameter).read_text().strip())
    except (OSError, ValueError):
        return 0


def cma_total_mb(root: str) -> Optional[int]:
    """The CMA pool's size, MiB; None where the kernel reports none."""
    try:
        lines = Path(root, "proc", "meminfo").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        key, _sep, value = line.partition(":")
        if key == "CmaTotal":
            return int(value.split()[0]) // 1024
    return None


def channels_mb(channels: int, width: int, height: int, bits: int, guard_mb: int, scratch_mb: int) -> int:
    """The CMA `channels` capture channels of one mode take, each with an ISP
    context's RGB output: the buffers with their guards, the scratch buffer's
    guard, and the output buffers."""
    frame = width * bits // 8 * height + FRAME_METADATA
    raw = CAPTURE_BUFFERS * (frame + guard_mb * MB) + scratch_mb * MB
    output = ISP_BUFFERS * width * 3 * height

    return -(-channels * (raw + output) // MB)


def refusal(root: str, channels: int, width: int, height: int, bits: int) -> Optional[str]:
    """Why the CMA pool cannot carry `channels` capture channels at the
    running guard, with the write that sets the host's; None where it can
    or the kernel reports no pool."""
    total = cma_total_mb(root)
    if total is None:
        return None
    guard = read_mb(root, GUARD_PARAMETER)
    need = channels_mb(channels, width, height, bits, guard, read_mb(root, SCRATCH_PARAMETER))
    if need <= total:
        return None
    buffer = (width * bits // 8 * height + FRAME_METADATA + guard * MB) / 1e6

    return (f"{channels} capture channels take {need} MiB of the {total} MiB CMA pool: "
            f"{CAPTURE_BUFFERS} buffers of {buffer:.1f} MB a channel at the DMA guard of {guard} MiB\n"
            f"  - echo {GUARD_MB} | sudo tee /{GUARD_PARAMETER}")
