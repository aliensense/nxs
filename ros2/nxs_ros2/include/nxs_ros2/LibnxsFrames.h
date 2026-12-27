// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <optional>
#include <string>

#include <redbrain/nxs/FirstFrame.h>

#include "nxs_ros2/CameraLaws.h"

namespace nxs_ros2 {

/**
 * @brief   A link's frame session through libnxs and the host's frame
 *          library: the camera node's frame source.
 */
class LibnxsFrames final : public FrameSourceI {
public:
    LibnxsFrames() = default;
    ~LibnxsFrames() override;

    LibnxsFrames(const LibnxsFrames &) = delete;
    LibnxsFrames &operator=(const LibnxsFrames &) = delete;

    /**
     * @brief   Load the frame library and open the link's session as its
     *          capture file names the port's start (`nxs_frames_open_link`),
     *          each line of the start said.
     * @param   library   The frame library the host package names.
     * @param   data_dir  The directory of its data files, empty for none.
     * @param   record    The link's capture record, which names the port and the link.
     * @param   format    The `nxs_frame_format` the session hands out.
     * @param   error     Receives why it did not open.
     * @return  true where the session is open.
     */
    bool open(const std::string &library, const std::string &data_dir, const nxs_capture &record, uint32_t format,
              std::string &error);

    /**
     * @brief   Name what runs as a rejoin closes the session, on the loop's
     *          thread before the close.
     * @details The frames port forgets the closed session's buffers there
     *          (`OwnerPort`), so none reaches the new session.
     * @param   closing  Called at each rejoin; empty for nothing.
     */
    void on_rejoin(std::function<void()> closing);

    int next(uint64_t timeout_ns, nxs_frame &out) override;

    int copy(const nxs_frame &frame, std::span<uint8_t> dst) override;

    int release(const nxs_frame &frame) override;

    int share(const nxs_frame &frame, nxs_frame_shared &out, std::span<uint8_t> blob) override;

    /**
     * @brief   The first-frame rule of the open session, on the link's
     *          capture file where `nxssrc` reads it (`FirstFrame.h`).
     * @param   record  The link's capture record, whose rate gives the frame period.
     * @return  The rule, which lives while the frames do; none where the
     *          file does not read, which is said in one line.
     */
    std::optional<nxs::cam::FirstFrame> first_frame(const nxs_capture &record);

private:
    /**
     * @brief   Close the session and open it again through the port's start,
     *          which asked the link to rejoin (`nxs::cam::rejoin_asked`).
     * @details The open waits inside the start until both links open behind
     *          one closing of the gate.
     * @return  0, or `-EPIPE` for a session that did not open again, said in one line.
     */
    int rejoin();

    nxs_frames *_session{nullptr};
    /// The link's capture file, which the first-frame rule reads.
    nxs::cam::CaptureFile _file{};
    /// The session's open on the boot clock, which the port's restart mark is read against.
    uint64_t _opened_ns{0};
    /// The capture file the session opened through, empty for a link that names no start.
    char _path[nxs::cam::PATH_LEN]{};
    /// The port and the link the session holds, and `port/link` as a line names them.
    char _port[NXS_NAME_LEN]{};
    char _link_name[NXS_NAME_LEN]{};
    std::string _link;
    /// The `nxs_frame_format` the session hands out.
    uint32_t _format{0};
    /// What runs as a rejoin closes the session (`on_rejoin`).
    std::function<void()> _closing;
};

} // namespace nxs_ros2
