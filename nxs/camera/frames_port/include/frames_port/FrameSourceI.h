// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <span>

#include <redbrain/nxs/FrameConsumer.h>

namespace nxs::owner {

/**
 * @brief   A frame session: one frame at a time, and its image copied out.
 */
class FrameSourceI {
public:
    virtual ~FrameSourceI() = default;

    /**
     * @brief   Wait for the next frame.
     * @param   timeout_ns  How long to wait.
     * @param   out         Receives the frame, the caller's until `release`.
     * @return  0, `-ETIMEDOUT`, `-EPIPE` once the stream ended, or another negative errno.
     */
    virtual int next(uint64_t timeout_ns, nxs_frame &out) = 0;

    /**
     * @brief   Copy a frame's whole image out.
     * @param   frame  The frame `next` handed.
     * @param   dst    At least `frame_bytes(frame)` bytes.
     * @return  0 or a negative errno.
     */
    virtual int copy(const nxs_frame &frame, std::span<uint8_t> dst) = 0;

    /**
     * @brief   Hand a frame back to the session.
     * @param   frame  The frame `next` handed.
     * @return  0 or a negative errno.
     */
    virtual int release(const nxs_frame &frame) = 0;

    /**
     * @brief   Describe a held frame's device buffer for another process (`nxs_frame_share`).
     * @param   frame  The frame `next` handed, held.
     * @param   out    Receives the planes, the kind and the buffer's format.
     * @param   blob   Receives the kind's blob, `NXS_FRAME_BLOB_MAX` bytes for any session.
     * @return  0, `-ENOTSUP` for a buffer that cannot cross, or another negative errno.
     */
    virtual int share(const nxs_frame &frame, nxs_frame_shared &out, std::span<uint8_t> blob) = 0;
};

} // namespace nxs::owner
