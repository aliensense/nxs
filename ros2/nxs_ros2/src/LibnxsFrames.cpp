// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/LibnxsFrames.h"

#include <string.h>
#include <unistd.h>

#include <algorithm>

#include <redbrain/nxs/PortStart.h>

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
    _link = std::string(record.port) + "/" + record.link;
    snprintf(_port, sizeof(_port), "%s", record.port);
    snprintf(_link_name, sizeof(_link_name), "%s", record.link);
    _format = format;
    if (access(path, F_OK) == 0) {
        snprintf(_path, sizeof(_path), "%s", path);
    }

    return true;
}

void LibnxsFrames::on_rejoin(std::function<void()> closing) {
    _closing = std::move(closing);
}

int LibnxsFrames::next(const uint64_t timeout_ns, nxs_frame &out) {
    // The wait spans a rejoin, so the loop counts no silence for it.
    if (_path[0] != '\0' && nxs::cam::rejoin_asked(_port, _link_name)) {
        if (const int rc = rejoin(); rc != 0) {
            return rc;
        }
    }

    return nxs_frames_next(_session, timeout_ns, &out);
}

int LibnxsFrames::rejoin() {
    say(_link + ": the port's start asks the link to rejoin: the session opens again");
    if (_closing) {
        _closing();
    }
    nxs_frames_close(_session);
    int err = 0;
    char said[2 * nxs::cam::REFUSAL_LEN]{};
    _session = nxs_frames_open_link(_path, _format, &err, said, sizeof(said));
    if (_session == nullptr) {
        const std::string lines(said);
        say(_link + ": the session did not open again ("
            + (lines.empty() ? std::string(strerror(err)) : lines.substr(0, lines.find('\n'))) + ")");
        return -EPIPE;
    }
    _opened_ns = nxs::cam::boot_clock_ns();

    return 0;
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
