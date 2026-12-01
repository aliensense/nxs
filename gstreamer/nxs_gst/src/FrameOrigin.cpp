// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "FrameOrigin.h"

namespace nxs_gst {

namespace {

/// The custom meta's name and its two fields.
constexpr const char *ORIGIN_META = "NxsFrameOriginMeta";
constexpr const char *REALTIME = "realtime";
constexpr const char *NUMBER = "number";

} // namespace

void register_origin_meta() {
    // GStreamer refuses a second registration of a name with an assertion, so the meta is looked up first.
    if (gst_meta_get_info(ORIGIN_META) != nullptr) {
        return;
    }
    const gchar *tags[] = {nullptr};
    gst_meta_register_custom(ORIGIN_META, tags, nullptr, nullptr, nullptr);
}

bool add_origin(GstBuffer *const buffer, const int64_t realtime_ns, const uint64_t number) {
    GstCustomMeta *const meta = gst_buffer_add_custom_meta(buffer, ORIGIN_META);
    if (meta == nullptr) {
        return false;
    }
    gst_structure_set(gst_custom_meta_get_structure(meta), REALTIME, G_TYPE_INT64, realtime_ns, NUMBER,
                      G_TYPE_UINT64, number, nullptr);

    return true;
}

bool origin_of(GstBuffer *const buffer, int64_t &realtime_ns, uint64_t &number) {
    GstCustomMeta *const meta = gst_buffer_get_custom_meta(buffer, ORIGIN_META);
    if (meta == nullptr) {
        return false;
    }
    const GstStructure *const fields = gst_custom_meta_get_structure(meta);
    gint64 realtime = 0;
    guint64 count = 0;
    if (!gst_structure_get_int64(fields, REALTIME, &realtime) || !gst_structure_get_uint64(fields, NUMBER, &count)) {
        return false;
    }
    realtime_ns = realtime;
    number = count;

    return true;
}

} // namespace nxs_gst
