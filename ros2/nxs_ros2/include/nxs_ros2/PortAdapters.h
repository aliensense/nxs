// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <frames_port/FramesPort.h>

#include "nxs_ros2/CameraLaws.h"

namespace nxs_ros2 {

/**
 * @brief   The session as the frame loop sees it beside a frames port: it
 *          passes `copy` and `share` through, keeps a frame the port still
 *          holds past the loop's release, and gives the port's freed frames
 *          back at the top of the next `next`.
 *
 * @details A seat's release arrives on the port's thread and the session
 *          belongs to the loop's, so the port only marks a frame free and
 *          this source hands it back on the loop's thread. With no device
 *          seat and no frame the port keeps, a release goes through at once.
 */
class PortSource final : public FrameSourceI {
public:
    /**
     * @brief   The loop's source over a session and a port.
     * @param   inner  The session.
     * @param   port   The frames port.
     */
    PortSource(FrameSourceI &inner, nxs::owner::FramesPort &port);

    int next(uint64_t timeout_ns, nxs_frame &out) override;

    int copy(const nxs_frame &frame, std::span<uint8_t> dst) override;

    int release(const nxs_frame &frame) override;

    int share(const nxs_frame &frame, nxs_frame_shared &out, std::span<uint8_t> blob) override;

private:
    FrameSourceI &_inner;
    nxs::owner::FramesPort &_port;
};

/**
 * @brief   The main's sink as the frame loop sees it beside a frames port:
 *          the frame's copy lands in the port's slot while a copy seat is
 *          attached, and each published frame goes to the port's fan-out
 *          with the stamp it was published at and its own index.
 */
class PortSink final : public CameraSinkI {
public:
    /**
     * @brief   The loop's sink over the main's sink and a port.
     * @param   inner   The main's sink: the topics, or the plain owner's lines.
     * @param   port    The frames port.
     * @param   source  The session `serve` describes ring buffers through.
     */
    PortSink(CameraSinkI &inner, nxs::owner::FramesPort &port, FrameSourceI &source);

    void log(const std::string &line) override;

    bool up() override;

    bool pattern() override;

    std::span<uint8_t> buffer(const nxs_frame &frame) override;

    int publish(int64_t stamp_realtime_ns, const nxs_frame &frame, std::span<const uint8_t> image) override;

    void diagnose(const Health &health) override;

private:
    CameraSinkI &_inner;
    nxs::owner::FramesPort &_port;
    FrameSourceI &_source;
};

} // namespace nxs_ros2
