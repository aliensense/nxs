// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "EventsTaker.h"

#include <stdarg.h>
#include <string.h>

namespace nxs_gst {

using nxs::cam::CAMERA_CONTROLS;
using nxs::cam::CONTROLS_LEN;

void post_info(GstElement *const element, const GstResourceError code, const char *const format, ...) {
    va_list args;
    va_start(args, format);
    gchar *const line = g_strdup_vprintf(format, args);
    va_end(args);
    GST_INFO_OBJECT(element, "info: %s", line);
    // gst-launch-1.0 prints an info's debug text alone: the line is both.
    gst_element_message_full(element, GST_MESSAGE_INFO, GST_RESOURCE_ERROR, code, line, g_strdup(line), __FILE__,
                             GST_FUNCTION, __LINE__);
}

EventsTaker::~EventsTaker() {
    close();
}

bool EventsTaker::open(GstElement *const element, const nxs_capture &record, const char *const port) {
    close();
    _port = port;
    _said[0] = '\0';
    nxs_camera_events_report why{};
    _events = nxs_camera_events_open(&record, &why);
    if (_events != nullptr) {
        return false;
    }
    char words[CONTROLS_LEN]{};
    nxs::cam::controls_words(why, false, words);

    return say(element, words);
}

bool EventsTaker::report(GstElement *const element) {
    nxs_camera_events_report report{};
    if (_events == nullptr || nxs_camera_events_status(_events, &report) != 0) {
        return false;
    }
    char words[CONTROLS_LEN]{};
    nxs::cam::controls_words(report, true, words);

    return say(element, words);
}

void EventsTaker::close() {
    nxs_camera_events_close(_events);
    _events = nullptr;
}

bool EventsTaker::say(GstElement *const element, const char *const words) {
    if (strcmp(words, _said) == 0) {
        return false;
    }
    snprintf(_said, sizeof(_said), "%s", words);
    if (words[0] == '\0') {
        return true;
    }
    if (strcmp(words, nxs::cam::CONTROLS_FOLLOWED) == 0) {
        post_info(element, GST_RESOURCE_ERROR_SETTINGS, "%s: %s", CAMERA_CONTROLS, words);
    } else if (strcmp(words, nxs::cam::CONTROLS_NOT_CONFIGURED) == 0) {
        GST_ELEMENT_WARNING(element, RESOURCE, SETTINGS,
                            ("%s: %s\n  - nxs up %s", CAMERA_CONTROLS, words, _port.c_str()), (nullptr));
    } else {
        GST_ELEMENT_WARNING(element, RESOURCE, SETTINGS, ("%s: %s", CAMERA_CONTROLS, words), (nullptr));
    }

    return true;
}

} // namespace nxs_gst
