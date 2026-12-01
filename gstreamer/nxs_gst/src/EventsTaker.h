// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <string>

#include <gst/gst.h>

#include <redbrain/nxs/ControlsWords.h>

namespace nxs_gst {

/**
 * @brief   Post an info on the pipeline's bus whose message and debug text
 *          both carry `format`'s line, as gst-launch-1.0 prints the debug
 *          text alone.
 * @param   element  The element the info is posted from.
 * @param   code     The resource error code the info is posted under.
 * @param   format   The line's printf format, then its arguments.
 */
void post_info(GstElement *element, GstResourceError code, const char *format, ...) G_GNUC_PRINTF(3, 4);

/**
 * @brief   The taker of a passive node's control events beside a link's
 *          session, and its report on the pipeline's bus.
 *
 * @details The camera library takes the node's events for a record that
 *          names the head's image and its node, and nothing for a door's
 *          block or a host that gives the head no passive node. Each change
 *          of how the camera follows goes on the bus once, in the camera
 *          node's words: an info while it follows, a warning while it does
 *          not, an unconfigured camera's with the command that configures it.
 */
class EventsTaker {
public:
    EventsTaker() = default;
    ~EventsTaker();

    EventsTaker(const EventsTaker &) = delete;
    EventsTaker &operator=(const EventsTaker &) = delete;

    /**
     * @brief   Take the node's control events on the link's record, before
     *          the first frame, and say why where the open failed.
     * @param   element  The element the report is posted from.
     * @param   record   The link's capture record.
     * @param   port     The link's port, which the next command names.
     * @return  true where the words changed (`said`).
     */
    bool open(GstElement *element, const nxs_capture &record, const char *port);

    /// Say the taker's report where its words changed since the last said; true where they changed.
    bool report(GstElement *element);

    /// End the taker; nothing for none.
    void close();

    /// The `camera controls` line said last, empty for none.
    [[nodiscard]] const char *said() const {
        return _said;
    }

private:
    /// Post `words` on the bus where they differ from the last said; true where they differ.
    bool say(GstElement *element, const char *words);

    nxs_camera_events *_events{nullptr};
    std::string _port;
    char _said[nxs::cam::CONTROLS_LEN]{};
};

} // namespace nxs_gst
