// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <assert.h>

#include <algorithm>
#include <string>
#include <vector>

#include <redbrain/nxs/FrameConsumer.h>
#include <redbrain/nxs/nxs_camera.h>

namespace nxs_gst {

/**
 * @brief   The fake taker of a node's control events: what the open answers,
 *          the reports its status answers in turn, and what the element did.
 *
 * @details The open takes nothing for a record that names no image, as the
 *          camera library's does. The status answers `reports` one call
 *          each, the last of them from then on.
 */
class FakeEvents {
public:
    /// Answer the open with `why`, and the status with `reports` in turn.
    void script(const nxs_camera_events_report &why, std::vector<nxs_camera_events_report> reports) {
        _why = why;
        _reports = std::move(reports);
        _asked = 0;
        _opened = 0;
        _closed = 0;
        _record.clear();
    }

    /// `nxs_camera_events_open`: the handle where the record names an image and the script no failure.
    nxs_camera_events *open(const nxs_capture &record, nxs_camera_events_report &why) {
        _opened++;
        _record = record.text;
        why = _why;
        const char *image = nullptr;
        size_t len = 0;
        const bool takes = _why.state == NXS_EVENTS_NONE && nxs::cam::line_value(record.text, "image", image, len);

        return takes ? handle() : nullptr;
    }

    /// `nxs_camera_events_status`: the scripted reports in turn.
    void status(nxs_camera_events_report &out) {
        out = _reports.empty() ? nxs_camera_events_report{} : _reports[std::min(_asked, _reports.size() - 1)];
        _asked++;
    }

    /// `nxs_camera_events_close` of the handle the open handed out.
    void close(nxs_camera_events *const events) {
        assert(events == handle());
        _closed++;
    }

    /// The handle the open hands out.
    [[nodiscard]] nxs_camera_events *handle() {
        return reinterpret_cast<nxs_camera_events *>(this);
    }

    /// The opens the element made.
    [[nodiscard]] uint32_t opened() const {
        return _opened;
    }

    /// The closes the element made.
    [[nodiscard]] uint32_t closed() const {
        return _closed;
    }

    /// The record the last open was handed.
    [[nodiscard]] const std::string &record() const {
        return _record;
    }

private:
    nxs_camera_events_report _why{};
    std::vector<nxs_camera_events_report> _reports;
    size_t _asked{0};
    uint32_t _opened{0};
    uint32_t _closed{0};
    std::string _record;
};

} // namespace nxs_gst
