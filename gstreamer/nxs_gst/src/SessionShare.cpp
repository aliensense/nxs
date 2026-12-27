// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "SessionShare.h"

#include <chrono>

#include "LinkClaim.h"

namespace nxs_gst {

namespace {

/// A frame a buffer carries, and the share whose session it came from.
struct Carried {
    SessionShare *share;
    nxs_frame frame;
};

} // namespace

SessionShare::SessionShare(nxs_frames *const session, const char *const port, const char *const link,
                           const char *const at, const bool claimed)
    : _session(session)
      , _claimed(claimed) {
    g_strlcpy(_port, port, sizeof(_port));
    g_strlcpy(_link, link, sizeof(_link));
    g_strlcpy(_at, at, sizeof(_at));
}

SessionShare::~SessionShare() {
    nxs_frames_close(_session);
    // The record names the session until it closed, unless a later session wrote its own since.
    nxs::cam::remove_session_record(_port, _link, _at);
    // The claim names the session's holder until it closed.
    if (const int rc = _claimed ? release_link_claim(_port, _link) : 0; rc != 0) {
        GST_WARNING("%s/%s: the link's claim did not release (%s)", _port, _link, g_strerror(-rc));
    }
}

void SessionShare::give_back(const gpointer token) {
    auto *const carried = static_cast<Carried *>(token);
    SessionShare *const share = carried->share;
    const bool last = share->take_back(carried->frame);
    delete carried;
    if (last) {
        delete share;
    }
}

void SessionShare::stop() {
    bool last = false;
    {
        const std::lock_guard<std::mutex> lock(_lock);
        last = --_holds == 0;
    }
    if (last) {
        delete this;
    }
}

gpointer SessionShare::carry(const nxs_frame &frame) {
    const std::lock_guard<std::mutex> lock(_lock);
    _holds++;

    return new Carried{.share = this, .frame = frame};
}

void SessionShare::drain() {
    const std::lock_guard<std::mutex> lock(_lock);
    for (const nxs_frame &frame: _returned) {
        if (const int rc = nxs_frame_release(_session, &frame); rc != 0) {
            GST_WARNING("frame %" G_GUINT64_FORMAT " did not go back to its session (%s)", frame.index,
                        g_strerror(-rc));
        }
    }
    _returned.clear();
}

void SessionShare::wait_back(const uint64_t ns) {
    std::unique_lock<std::mutex> lock(_lock);
    // A frame back from the pipeline ends the wait: the bound lets a flush end it too.
    if (!_back.wait_for(lock, std::chrono::nanoseconds(ns), [this] { return !_returned.empty(); })) {
        GST_LOG("no frame came back within %" G_GUINT64_FORMAT " ns", ns);
    }
}

bool SessionShare::carries() {
    const std::lock_guard<std::mutex> lock(_lock);

    // The element's own hold is the one left once every carried frame came back.
    return _holds > 1;
}

bool SessionShare::take_back(const nxs_frame &frame) {
    const std::lock_guard<std::mutex> lock(_lock);
    _returned.push_back(frame);
    // Under the lock: once it is let go, the element's end may free the share.
    _back.notify_all();

    return --_holds == 0;
}

} // namespace nxs_gst
