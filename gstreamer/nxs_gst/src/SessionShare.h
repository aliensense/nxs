// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <condition_variable>
#include <mutex>
#include <vector>

#include <gst/gst.h>

#include <redbrain/nxs/ConsumerSession.h>

namespace nxs_gst {

/**
 * @brief   A link's frame session, shared by the element and the buffers
 *          that carry its frames down the pipeline.
 *
 * @details A buffer that carries a frame's own memory holds the frame until
 *          the pipeline drops it, on whatever thread drops it. That thread
 *          queues the frame (`give_back`), and the streaming thread releases
 *          the queued frames before its next call to the session (`drain`),
 *          so the session is called from one thread at a time. The session
 *          and its record end once the element stopped and every carried
 *          frame came back: the share frees itself with them.
 */
class SessionShare {
public:
    /**
     * @brief   The notify of a carried frame's memory, freed by the pipeline:
     *          the frame queued for `drain`.
     * @param   token  What `carry` answered.
     */
    static void give_back(gpointer token);

    /**
     * @brief   Share an open session.
     * @param   session  The session, which the share closes.
     * @param   port     The link's port, whose session record ends with the session.
     * @param   link     The link.
     * @param   at       The session's start, which names its record (`write_session_record`).
     * @param   claimed  Whether the session holds the link's claim, which the share releases (`release_link_claim`).
     */
    SessionShare(nxs_frames *session, const char *port, const char *link, const char *at, bool claimed = false);

    SessionShare(const SessionShare &) = delete;
    SessionShare &operator=(const SessionShare &) = delete;

    /// The element's end of the share: the session closes now, or as its last carried frame comes back.
    void stop();

    /**
     * @brief   Hold a frame that a buffer carries down the pipeline.
     * @param   frame  The frame, held from the session.
     * @return  The token the buffer's memory hands to `give_back` when the
     *          pipeline frees it.
     */
    gpointer carry(const nxs_frame &frame);

    /// Release the frames the pipeline gave back; the streaming thread's.
    void drain();

    /**
     * @brief   Wait for the pipeline to give a carried frame back.
     * @param   ns  The longest wait: a flush ends the element's wait within it.
     */
    void wait_back(uint64_t ns);

    /// Whether the pipeline still holds a frame the share carries.
    [[nodiscard]] bool carries();

    /// The session; the streaming thread's.
    [[nodiscard]] nxs_frames *session() const {
        return _session;
    }

private:
    ~SessionShare();

    /// A carried frame back from the pipeline; true where it held the share last.
    bool take_back(const nxs_frame &frame);

    nxs_frames *_session;
    bool _claimed;
    char _port[NXS_NAME_LEN]{};
    char _link[NXS_NAME_LEN]{};
    char _at[nxs::cam::AT_LEN]{};
    std::mutex _lock;
    std::condition_variable _back;
    std::vector<nxs_frame> _returned;
    /// The element's hold and each carried frame's.
    uint32_t _holds{1};
};

} // namespace nxs_gst
