// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

/**
 * @file
 * @brief   `nxsminpts`, a test-only element that moves each buffer's
 *          presentation time and its segment together, as an encoder with a
 *          minimum presentation time does.
 *
 * @details x264enc gives its base class a minimum presentation time of 1000
 *          hours. GstVideoEncoder then moves each frame's presentation time
 *          and its output segment by the same amount, so the frame keeps its
 *          running time behind a presentation time no buffer upstream
 *          carried. The element does the same to the buffers it passes on,
 *          for a build machine whose GStreamer holds no such encoder.
 */

// GST_PLUGIN_DEFINE names the plugin's source package by this macro.
#define PACKAGE "nxstest"

#include <gst/base/gstbasetransform.h>
#include <gst/gst.h>

/// The element's instance: an in-place GstBaseTransform with no state of its own.
struct GstNxsMinPts {
    GstBaseTransform parent;
};

struct GstNxsMinPtsClass {
    GstBaseTransformClass parent_class;
};

G_DEFINE_TYPE(GstNxsMinPts, gst_nxs_min_pts, GST_TYPE_BASE_TRANSFORM)

namespace {

/// x264enc's minimum presentation time, 1000 hours, by which the element moves its buffers and its segment.
constexpr GstClockTime MIN_PTS_NS = 1000ULL * 60 * 60 * GST_SECOND;

GstStaticPadTemplate sink_template = GST_STATIC_PAD_TEMPLATE("sink", GST_PAD_SINK, GST_PAD_ALWAYS, GST_STATIC_CAPS_ANY);
GstStaticPadTemplate src_template = GST_STATIC_PAD_TEMPLATE("src", GST_PAD_SRC, GST_PAD_ALWAYS, GST_STATIC_CAPS_ANY);

/// A time moved by the minimum presentation time, none where it is none.
GstClockTime moved(const GstClockTime time) {
    return GST_CLOCK_TIME_IS_VALID(time) ? time + MIN_PTS_NS : time;
}

/// The segment passed on moved as the buffers are, so each buffer keeps its running time.
gboolean sink_event(GstBaseTransform *const transform, GstEvent *const event) {
    GstBaseTransformClass *const parent = GST_BASE_TRANSFORM_CLASS(gst_nxs_min_pts_parent_class);
    if (GST_EVENT_TYPE(event) != GST_EVENT_SEGMENT) {
        return parent->sink_event(transform, event);
    }
    GstSegment segment;
    gst_event_copy_segment(event, &segment);
    gst_event_unref(event);
    segment.start = moved(segment.start);
    segment.stop = moved(segment.stop);
    segment.position = moved(segment.position);

    return parent->sink_event(transform, gst_event_new_segment(&segment));
}

GstFlowReturn transform_ip(GstBaseTransform *, GstBuffer *const buffer) {
    GST_BUFFER_PTS(buffer) = moved(GST_BUFFER_PTS(buffer));

    return GST_FLOW_OK;
}

} // namespace

static void gst_nxs_min_pts_class_init(GstNxsMinPtsClass *const klass) {
    GstElementClass *const element = GST_ELEMENT_CLASS(klass);
    GstBaseTransformClass *const base = GST_BASE_TRANSFORM_CLASS(klass);

    gst_element_class_add_static_pad_template(element, &sink_template);
    gst_element_class_add_static_pad_template(element, &src_template);
    gst_element_class_set_static_metadata(element, "NXS minimum presentation time", "Filter/Video",
                                          "Moves each buffer's presentation time and its segment together, as an "
                                          "encoder with a minimum presentation time does", "Aliensense");
    base->sink_event = sink_event;
    base->transform_ip = transform_ip;
}

static void gst_nxs_min_pts_init(GstNxsMinPts *const self) {
    gst_base_transform_set_in_place(GST_BASE_TRANSFORM(self), TRUE);
}

namespace {

gboolean plugin_init(GstPlugin *const plugin) {
    return gst_element_register(plugin, "nxsminpts", GST_RANK_NONE, gst_nxs_min_pts_get_type());
}

} // namespace

GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, nxstest, "The encoder program's test-only elements",
                  plugin_init, "0.0.0", "Apache 2.0", "nxs", "https://aliensense.github.io/nxs-docs/")
