// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "EncodedOutput.h"

#include <errno.h>
#include <string.h>

namespace nxs_gst {

EncodedOutput::EncodedOutput(const char *const port, const char *const link, const uint32_t format,
                             const int listener, std::function<void(const std::string &)> say)
    : _say(std::move(say))
      , _link(std::string(port) + "/" + link)
      , _format(format)
      , _wire(listener)
      , _path(_wire.path())
      , _port({.port = port, .link = link, .path = _path.c_str(), .depth = 0, .say = _say}, _wire, _pool) {
}

EncodedOutput::~EncodedOutput() {
    stop();
}

int EncodedOutput::start() {
    return _wire.start(_port);
}

void EncodedOutput::stop() {
    _wire.stop();
}

void EncodedOutput::serve(const EncodedFrame &frame) {
    const nxs_frame served{.fd = -1, .width = frame.width, .height = frame.height, .pitch = 0, .index = ++_index,
                           .timestamp_ns = frame.timestamp_ns, .exposure_ns = frame.exposure_ns, .gain = 0.0F,
                           .format = _format};
    const std::span<uint8_t> slot = _port.image(served);
    if (!slot.empty() && slot.size() < frame.image.size()) {
        if (_dropped++ == 0) {
            _say(_link + ": an encoded frame of " + std::to_string(frame.image.size()) + " bytes passes its slot's " +
                 std::to_string(slot.size()) + " bytes, and no frame past its slot is served");
        }
        return;
    }
    if (!slot.empty()) {
        memcpy(slot.data(), frame.image.data(), frame.image.size());
    }
    _port.serve(served, _source, static_cast<uint32_t>(frame.image.size()), frame.origin);
}

int EncodedOutput::NoDeviceBuffer::next(const uint64_t, nxs_frame &) {
    return -ENOTSUP;
}

int EncodedOutput::NoDeviceBuffer::copy(const nxs_frame &, const std::span<uint8_t>) {
    return -ENOTSUP;
}

int EncodedOutput::NoDeviceBuffer::release(const nxs_frame &) {
    return 0;
}

int EncodedOutput::NoDeviceBuffer::share(const nxs_frame &, nxs_frame_shared &, const std::span<uint8_t>) {
    return -ENOTSUP;
}

} // namespace nxs_gst
