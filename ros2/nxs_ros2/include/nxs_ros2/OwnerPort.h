// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <frames_port/OwnerSocket.h>
#include <frames_port/SlotPool.h>

#include "nxs_ros2/LibnxsFrames.h"
#include "nxs_ros2/PortAdapters.h"

namespace nxs_ros2 {

/**
 * @brief   The camera node's frames port: what its frame loop runs over.
 *
 * @details Where the starter handed down a listener, the loop runs over
 *          the port's `PortSource` and `PortSink` and the port thread
 *          serves the link's consumers. Where it handed none, the loop runs
 *          over the session and the node's sink as they are, and nothing
 *          else starts. The port's depth is the record's `frames_depth`
 *          line, which `set_depth` wrote from `--depth`, 0 where the record
 *          states none. A rejoin's close of the session first has the
 *          port forget the closed session's buffers (`FramesPort::forget_session`).
 */
class OwnerPort {
public:
    /**
     * @brief   An owner's port, not started.
     * @param   frames  The link's session.
     * @param   sink    The node's sink, its topics.
     * @param   say     Says one line, from the loop's thread and from the port's.
     */
    OwnerPort(LibnxsFrames &frames, CameraSinkI &sink, std::function<void(const std::string &)> say)
        : _frames(frames)
          , _sink(sink)
          , _say(std::move(say)) {
    }

    ~OwnerPort() {
        stop();
        _frames.on_rejoin({});
    }

    OwnerPort(const OwnerPort &) = delete;
    OwnerPort &operator=(const OwnerPort &) = delete;

    /**
     * @brief   Serve the link's frames port over the starter's listener; with none, do nothing.
     * @details A port that does not start says why, once.
     * @param   record    The link's capture record, which names the link
     *                    and the depth; it outlives the port.
     * @param   listener  The listener the starter handed down, -1 for none.
     * @return  0, or the negative errno of a port thread that did not start.
     */
    int start(const nxs_capture &record, const int listener) {
        if (listener < 0) {
            return 0;
        }
        _wire.emplace(listener);
        _path = _wire->path();
        uint64_t depth = 0;
        if (nxs::cam::whole_value(record.text, NXS_FRAMES_DEPTH_KEY, depth) != 0 || depth > UINT32_MAX) {
            depth = 0;
        }
        _port.emplace(nxs::owner::PortOptions{.port = record.port, .link = record.link, .path = _path.c_str(),
                                  .depth = static_cast<uint32_t>(depth), .say = _say},
                      *_wire, _pool);
        _source.emplace(_frames, *_port);
        _served_sink.emplace(_sink, *_port, _frames);
        _frames.on_rejoin([this] { _port->forget_session(); });
        const int rc = _wire->start(*_port);
        if (rc != 0) {
            _say(std::string(record.port) + "/" + record.link + ": the link's frames port did not start ("
                 + strerror(-rc) + ")");
        }

        return rc;
    }

    /// End the port thread and every seat's connection; a second call does nothing.
    void stop() {
        if (_wire) {
            _wire->stop();
        }
    }

    /// The source the loop runs over: the port's while it serves, else the session.
    [[nodiscard]] FrameSourceI &source() {
        return _source ? static_cast<FrameSourceI &>(*_source) : _frames;
    }

    /// The sink the loop runs over: the port's while it serves, else the node's.
    [[nodiscard]] CameraSinkI &sink() {
        return _served_sink ? static_cast<CameraSinkI &>(*_served_sink) : _sink;
    }

private:
    LibnxsFrames &_frames;
    CameraSinkI &_sink;
    std::function<void(const std::string &)> _say;
    std::string _path;
    nxs::owner::SlotPool _pool;
    std::optional<nxs::owner::OwnerSocket> _wire;
    std::optional<nxs::owner::FramesPort> _port;
    std::optional<PortSource> _source;
    std::optional<PortSink> _served_sink;
};

} // namespace nxs_ros2
