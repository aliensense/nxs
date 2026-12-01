// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stddef.h>
#include <stdint.h>

#include <mutex>

namespace nxs_gst {

/// A camera frame's stamps as `nxssrc` hands them on: its start of frame, the capture stack's exposure, the stamp
/// the camera node published it at and its number.
struct CameraStamp {
    uint64_t timestamp_ns;
    uint64_t exposure_ns;
    int64_t realtime_ns;
    uint64_t number;
};

/**
 * @brief   The camera stamps of the last buffers that left `nxssrc`, each by
 *          its running time.
 *
 * @details An encoder keeps a buffer's running time and may drop its metas;
 *          one with a minimum presentation time moves the presentation time
 *          and its segment together. So the encoder program notes each
 *          buffer at the source's pad and finds an encoded buffer's camera
 *          stamp by its running time, each through its own pad's segment.
 *          The ring holds the last ENTRIES buffers, the oldest written over
 *          first. The source's streaming thread notes, and the program's
 *          loop finds.
 */
class StampRing {
public:
    /**
     * @brief   Note a buffer that left the source.
     * @param   running  Its running time through the source's segment.
     * @param   stamp    Its camera frame's stamp.
     */
    void note(uint64_t running, CameraStamp stamp);

    /**
     * @brief   The camera stamp of the buffer noted at a running time.
     * @param   running  The encoded buffer's running time through the sink's segment.
     * @param   out      Receives the stamp.
     * @return  true where a noted buffer has that running time.
     */
    bool find(uint64_t running, CameraStamp &out);

    /// The buffers the ring holds: an encoder's latency stays far under it.
    static constexpr size_t ENTRIES = 64;

private:
    struct Entry {
        uint64_t running;
        CameraStamp stamp;
        bool noted;
    };

    std::mutex _lock;
    Entry _entries[ENTRIES]{};
    size_t _next{0};
};

} // namespace nxs_gst
