// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/LibnxsFrames.h"

#include <string.h>
#include <unistd.h>

#include <algorithm>

namespace nxs_ros2 {

LibnxsFrames::~LibnxsFrames() {
    if (_session != nullptr) {
        nxs_frames_close(_session);
    }
}

bool LibnxsFrames::open(const std::string &library, const std::string &data_dir, const nxs_capture &record,
                        const uint32_t format, std::string &error) {
    if (const int rc = nxs_frames_load(library.c_str(), data_dir.empty() ? nullptr : data_dir.c_str()); rc != 0) {
        error = library + ": " + strerror(-rc) + " loading the frame library";
        return false;
    }
    int err = 0;
    char path[nxs::cam::PATH_LEN]{};
    char said[2 * nxs::cam::REFUSAL_LEN]{};
    // The port's start is libnxs's: behind the port's gate where the link's capture file names one.
    _session = nxs::cam::capture_file_path(record.port, record.link, path, sizeof(path)) == 0
                   ? nxs_frames_open_link(path, format, &err, said, sizeof(said)) : nullptr;
    if (_session == nullptr && said[0] == '\0' && (path[0] == '\0' || access(path, F_OK) != 0)) {
        // A link with no capture file names no start: its session opens at once.
        _session = nxs_frames_open(&record, format, &err);
    }
    const std::string lines(said);
    if (_session == nullptr && !lines.empty()) {
        error = std::string(record.port) + "/" + record.link + ": " + lines.substr(0, lines.find('\n'));
        return false;
    }
    if (_session == nullptr) {
        nxs_refusal refused{};
        nxs_frames_last_refusal(&refused);
        char why[nxs::cam::REFUSAL_LEN]{};
        nxs::cam::open_refusal(err, refused, record.port, why);
        error = std::string(record.port) + "/" + record.link + ": " + why;
        return false;
    }
    for (size_t at = 0; at < lines.size();) {
        const size_t end = std::min(lines.find('\n', at), lines.size());
        say(std::string(record.port) + "/" + record.link + ": " + lines.substr(at, end - at));
        at = end + 1;
    }
    _opened_ns = nxs::cam::boot_clock_ns();

    return true;
}

int LibnxsFrames::next(const uint64_t timeout_ns, nxs_frame &out) {
    return nxs_frames_next(_session, timeout_ns, &out);
}

int LibnxsFrames::copy(const nxs_frame &frame, const std::span<uint8_t> dst) {
    return nxs_frame_copy(_session, &frame, dst.data(), dst.size());
}

int LibnxsFrames::release(const nxs_frame &frame) {
    return nxs_frame_release(_session, &frame);
}

int LibnxsFrames::share(const nxs_frame &frame, nxs_frame_shared &out, const std::span<uint8_t> blob) {
    return nxs_frame_share(_session, &frame, &out, blob.data(), blob.size());
}

std::optional<nxs::cam::FirstFrame> LibnxsFrames::first_frame(const nxs_capture &record) {
    char path[nxs::cam::PATH_LEN]{};
    if (nxs::cam::capture_file_path(record.port, record.link, path, sizeof(path)) != 0
        || nxs::cam::read_capture_file(path, _file) != 0) {
        say(std::string(record.port) + "/" + record.link + ": no capture file: nxs compose writes one per camera "
            "link, and no output restart runs under the session");
        return std::nullopt;
    }

    return nxs::cam::FirstFrame(_file, _opened_ns, nxs::cam::record_period_ns(record));
}

} // namespace nxs_ros2
