// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/PortAdapters.h"

namespace nxs_ros2 {

PortSource::PortSource(FrameSourceI &inner, nxs::owner::FramesPort &port)
    : _inner(inner)
      , _port(port) {
}

int PortSource::next(const uint64_t timeout_ns, nxs_frame &out) {
    nxs_frame freed[nxs::frames::SLOTS];
    const uint32_t count = _port.freed(freed);
    int first_rc = 0;
    for (uint32_t i = 0; i < count; i++) {
        // Every freed frame goes back, so one refusal strands no other buffer.
        if (const int rc = _inner.release(freed[i]); rc != 0 && first_rc == 0) {
            first_rc = rc;
        }
    }
    if (first_rc != 0) {
        return first_rc;
    }

    return _inner.next(timeout_ns, out);
}

int PortSource::copy(const nxs_frame &frame, const std::span<uint8_t> dst) {
    return _inner.copy(frame, dst);
}

int PortSource::release(const nxs_frame &frame) {
    if (_port.keeps(frame)) {
        return 0;
    }

    return _inner.release(frame);
}

int PortSource::share(const nxs_frame &frame, nxs_frame_shared &out, const std::span<uint8_t> blob) {
    return _inner.share(frame, out, blob);
}

PortSink::PortSink(CameraSinkI &inner, nxs::owner::FramesPort &port, FrameSourceI &source)
    : _inner(inner)
      , _port(port)
      , _source(source) {
}

void PortSink::log(const std::string &line) {
    _inner.log(line);
}

bool PortSink::up() {
    return _inner.up();
}

bool PortSink::pattern() {
    return _inner.pattern();
}

std::span<uint8_t> PortSink::buffer(const nxs_frame &frame) {
    if (const std::span<uint8_t> slot = _port.image(frame); !slot.empty()) {
        return slot;
    }

    return _inner.buffer(frame);
}

int PortSink::publish(const int64_t stamp_realtime_ns, const nxs_frame &frame, const std::span<const uint8_t> image) {
    const int rc = _inner.publish(stamp_realtime_ns, frame, image);
    _port.serve(frame, _source, 0, {.realtime_ns = stamp_realtime_ns, .number = frame.index});

    return rc;
}

void PortSink::diagnose(const Health &health) {
    _inner.diagnose(health);
}

} // namespace nxs_ros2
