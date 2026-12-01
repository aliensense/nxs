// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <functional>
#include <span>
#include <string>

#include <frames_port/OwnerSocket.h>
#include <frames_port/SlotPool.h>

namespace nxs_gst {

/// One frame the encoder made: its image, the session's size, and the camera frame's stamps, exposure and number.
struct EncodedFrame {
    std::span<const uint8_t> image;
    uint32_t width;
    uint32_t height;
    uint64_t timestamp_ns;
    uint64_t exposure_ns;
    nxs::owner::CameraOrigin origin;
};

/**
 * @brief   The encoder program's frames output: the camera family's owner
 *          side of a frames port over the listener its start binds, which
 *          serves each encoded frame to copy seats.
 *
 * @details A slot is the smallest power of two that holds the session's
 *          NV12 image (`FramesPort::image`). A frame past its slot is not
 *          served and is counted, and the first one says one line with both
 *          numbers. Its frames carry no device buffer, so a device seat is
 *          refused with the port's `take a copy seat` line.
 */
class EncodedOutput {
public:
    /**
     * @brief   An output not started.
     * @param   port      The output's node, which names its socket with `link`.
     * @param   link      The node's output port, `encoded`.
     * @param   format    `NXS_FRAME_H264` or `NXS_FRAME_MJPEG`.
     * @param   listener  The listener the program's start bound and handed down.
     * @param   say       Says one line, from the loop's thread and from the port's.
     */
    EncodedOutput(const char *port, const char *link, uint32_t format, int listener,
                  std::function<void(const std::string &)> say);

    ~EncodedOutput();

    EncodedOutput(const EncodedOutput &) = delete;
    EncodedOutput &operator=(const EncodedOutput &) = delete;

    /**
     * @brief   Start the port thread.
     * @return  0, or the negative errno of a port thread that did not start.
     */
    int start();

    /// End the port thread and every seat's connection; a second call does nothing.
    void stop();

    /**
     * @brief   Serve one encoded frame: copied into a free slot while a copy seat is attached, then fanned out.
     * @param   frame  The frame, the caller's until the call returns.
     */
    void serve(const EncodedFrame &frame);

    /// The frames past their slot, which no seat was served.
    [[nodiscard]] uint64_t dropped() const {
        return _dropped;
    }

private:
    /// The session `FramesPort::serve` reads a ring buffer through: an encoded frame lies in no device buffer.
    class NoDeviceBuffer final : public nxs::owner::FrameSourceI {
    public:
        int next(uint64_t timeout_ns, nxs_frame &out) override;

        int copy(const nxs_frame &frame, std::span<uint8_t> dst) override;

        int release(const nxs_frame &frame) override;

        int share(const nxs_frame &frame, nxs_frame_shared &out, std::span<uint8_t> blob) override;
    };

    std::function<void(const std::string &)> _say;
    std::string _link;
    uint32_t _format;
    nxs::owner::SlotPool _pool;
    nxs::owner::OwnerSocket _wire;
    std::string _path;
    nxs::owner::FramesPort _port;
    NoDeviceBuffer _source;
    uint64_t _index{0};
    uint64_t _dropped{0};
};

} // namespace nxs_gst
