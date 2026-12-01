// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "StampRing.h"

namespace nxs_gst {

void StampRing::note(const uint64_t running, const CameraStamp stamp) {
    const std::lock_guard<std::mutex> hold(_lock);
    _entries[_next] = {.running = running, .stamp = stamp, .noted = true};
    _next = (_next + 1) % ENTRIES;
}

bool StampRing::find(const uint64_t running, CameraStamp &out) {
    const std::lock_guard<std::mutex> hold(_lock);
    for (const Entry &entry: _entries) {
        if (entry.noted && entry.running == running) {
            out = entry.stamp;
            return true;
        }
    }

    return false;
}

} // namespace nxs_gst
