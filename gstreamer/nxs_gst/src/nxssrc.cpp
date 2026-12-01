// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

/**
 * @file
 * @brief   `nxssrc`, a live GStreamer source of one camera link's frames:
 *          the link's capture file, the frame library it names loaded into
 *          libnxs, each frame copied once into a buffer, or its dmabuf
 *          carried down the pipeline, stamped on the pipeline's clock from
 *          the frame's hardware stamp.
 *
 * @details `port` and `link` find the link's capture file in the
 *          generation the host runs (`nxs::cam::capture_file_path`);
 *          `capture` names a file in their place, and `format` another
 *          image of the frame library's than the file's. A buffer's PTS is
 *          the frame's stamp under the link's stamp law moved onto the
 *          pipeline's clock through one bracket of the two clocks, the law
 *          and the bracket the camera node's (`FrameConsumer.h`). Each
 *          buffer carries the frame's start-of-frame stamp on
 *          `CLOCK_MONOTONIC` as a `GstReferenceTimestampMeta` of caps
 *          `timestamp/x-nxs-frame`. A frame that arrives while the port
 *          Context holds the link down is not handed on, and a port whose
 *          Context no owner wrote streams. The stream's end is EOS; a frame
 *          library's error and six seconds without a frame are errors. The
 *          element takes a passive node's control events beside the session,
 *          as the camera node does, and says each change of how the camera
 *          follows them on the bus. Downstream's caps choose the memory,
 *          once at the start. A downstream that names a device memory gets
 *          the frame's own: the descriptor of the device memory its frame
 *          library names, as `memory:<kind>`, else its dmabuf as
 *          `memory:DMABuf` with its planes in a video meta. The frame goes
 *          back to its session when the pipeline drops the buffer. Any other
 *          downstream, `ANY` among them, gets one copy. Where a starter
 *          serves the link, the element attaches to the link's owner and
 *          opens nothing: a device seat where downstream names a device
 *          memory, else a copy seat, and the caps are the owner's stream. It
 *          waits for its owner with no bound.
 */

// GST_PLUGIN_DEFINE names the plugin's source package by this macro.
#define PACKAGE "nxs"

#include "FrameOrigin.h"
#include "LinkSource.h"

GST_DEBUG_CATEGORY(nxs_src_debug);

using nxs_gst::LinkSource;
using nxs_gst::TEMPLATE_CAPS;

/// The element's instance: a GstPushSrc and its link's session.
struct GstNxsSrc {
    GstPushSrc parent;
    LinkSource *source;
};

struct GstNxsSrcClass {
    GstPushSrcClass parent_class;
};

G_DEFINE_TYPE(GstNxsSrc, gst_nxs_src, GST_TYPE_PUSH_SRC)

namespace {

enum Property : guint {
    PROP_0,
    PROP_PORT,
    PROP_LINK,
    PROP_CAPTURE,
    PROP_FORMAT,
    PROP_OWNED,
};

GstStaticPadTemplate src_template = GST_STATIC_PAD_TEMPLATE("src", GST_PAD_SRC, GST_PAD_ALWAYS,
                                                            GST_STATIC_CAPS(TEMPLATE_CAPS));

LinkSource &source_of(gpointer const object) {
    return *reinterpret_cast<GstNxsSrc *>(object)->source;
}

void set_property(GObject *const object, const guint id, const GValue *const value, GParamSpec *const pspec) {
    LinkSource &source = source_of(object);
    switch (id) {
    case PROP_PORT:
        source.set_port(g_value_get_string(value));
        break;
    case PROP_LINK:
        source.set_link(g_value_get_string(value));
        break;
    case PROP_CAPTURE:
        source.set_capture(g_value_get_string(value));
        break;
    case PROP_FORMAT:
        source.set_format(g_value_get_string(value));
        break;
    case PROP_OWNED:
        source.set_owned(g_value_get_boolean(value));
        break;
    default:
        G_OBJECT_WARN_INVALID_PROPERTY_ID(object, id, pspec);
        break;
    }
}

void get_property(GObject *const object, const guint id, GValue *const value, GParamSpec *const pspec) {
    const LinkSource &source = source_of(object);
    switch (id) {
    case PROP_PORT:
        g_value_set_string(value, source.port().c_str());
        break;
    case PROP_LINK:
        g_value_set_string(value, source.link().c_str());
        break;
    case PROP_CAPTURE:
        g_value_set_string(value, source.capture().c_str());
        break;
    case PROP_FORMAT:
        g_value_set_string(value, source.format().c_str());
        break;
    case PROP_OWNED:
        g_value_set_boolean(value, source.owned());
        break;
    default:
        G_OBJECT_WARN_INVALID_PROPERTY_ID(object, id, pspec);
        break;
    }
}

void finalize(GObject *const object) {
    delete reinterpret_cast<GstNxsSrc *>(object)->source;
    G_OBJECT_CLASS(gst_nxs_src_parent_class)->finalize(object);
}

gboolean start(GstBaseSrc *const src) {
    LinkSource &source = source_of(src);
    source.set_flushing(false);
    if (!source.start(GST_ELEMENT(src))) {
        source.stop();
        return FALSE;
    }

    return TRUE;
}

gboolean stop(GstBaseSrc *const src) {
    source_of(src).stop();

    return TRUE;
}

GstCaps *get_caps(GstBaseSrc *const src, GstCaps *const filter) {
    GstCaps *caps = source_of(src).caps();
    if (caps == nullptr) {
        caps = gst_pad_get_pad_template_caps(GST_BASE_SRC_PAD(src));
    }
    if (filter == nullptr) {
        return caps;
    }
    GstCaps *const both = gst_caps_intersect_full(filter, caps, GST_CAPS_INTERSECT_FIRST);
    gst_caps_unref(caps);

    return both;
}

gboolean set_caps(GstBaseSrc *const src, GstCaps *const caps) {
    source_of(src).set_caps(caps);

    return TRUE;
}

gboolean negotiate(GstBaseSrc *const src) {
    return source_of(src).negotiate(src) && GST_BASE_SRC_CLASS(gst_nxs_src_parent_class)->negotiate(src);
}

gboolean decide_allocation(GstBaseSrc *const src, GstQuery *const query) {
    // The buffers come from the element's own pool at the caps' strides, or carry the frame's own memory:
    // downstream's pool is not taken, only whether it reads a video meta.
    source_of(src).set_reads_meta(gst_query_find_allocation_meta(query, GST_VIDEO_META_API_TYPE, nullptr));

    return TRUE;
}

gboolean query(GstBaseSrc *const src, GstQuery *const query) {
    if (GST_QUERY_TYPE(query) != GST_QUERY_LATENCY) {
        return GST_BASE_SRC_CLASS(gst_nxs_src_parent_class)->query(src, query);
    }
    const GstClockTime latency = source_of(src).latency();
    gst_query_set_latency(query, TRUE, latency, latency);

    return TRUE;
}

gboolean unlock(GstBaseSrc *const src) {
    source_of(src).set_flushing(true);

    return TRUE;
}

gboolean unlock_stop(GstBaseSrc *const src) {
    source_of(src).set_flushing(false);

    return TRUE;
}

GstFlowReturn create(GstPushSrc *const src, GstBuffer **const out) {
    return source_of(src).create(GST_BASE_SRC(src), out);
}

/// The element's properties, each set before the element starts.
void install_properties(GObjectClass *const object) {
    const auto flags = static_cast<GParamFlags>(G_PARAM_READWRITE | G_PARAM_STATIC_STRINGS | GST_PARAM_MUTABLE_READY);
    g_object_class_install_property(object, PROP_PORT, g_param_spec_string(
        "port", "Port", "The port, cam0: with link, the capture file of the generation the host runs", "", flags));
    g_object_class_install_property(object, PROP_LINK, g_param_spec_string(
        "link", "Link", "The port's camera link, A", "", flags));
    g_object_class_install_property(object, PROP_CAPTURE, g_param_spec_string(
        "capture", "Capture file", "A link's capture file, in place of port and link", "", flags));
    g_object_class_install_property(object, PROP_FORMAT, g_param_spec_string(
        "format", "Format", "The image the session hands out, mono8, rgb8 or nv12, in place of the capture file's; on "
        "a served link the owner's, which rgba8 names for a colour link's device buffers", "", flags));
    g_object_class_install_property(object, PROP_OWNED, g_param_spec_boolean(
        "owned", "Owned", "The link has an owner's row: wait for the owner to serve it and attach, never open the "
        "link alone", FALSE, flags));
}

} // namespace

static void gst_nxs_src_class_init(GstNxsSrcClass *const klass) {
    GObjectClass *const object = G_OBJECT_CLASS(klass);
    GstElementClass *const element = GST_ELEMENT_CLASS(klass);
    GstBaseSrcClass *const base = GST_BASE_SRC_CLASS(klass);
    GstPushSrcClass *const push = GST_PUSH_SRC_CLASS(klass);

    object->set_property = set_property;
    object->get_property = get_property;
    object->finalize = finalize;
    install_properties(object);
    gst_element_class_add_static_pad_template(element, &src_template);
    gst_element_class_set_static_metadata(element, "NXS link source", "Source/Video",
                                          "A camera link's frames with their hardware stamps: the capture's own "
                                          "memory where downstream's caps name it, else one copy", "Aliensense");
    base->start = start;
    base->stop = stop;
    base->get_caps = get_caps;
    base->negotiate = negotiate;
    base->set_caps = set_caps;
    base->decide_allocation = decide_allocation;
    base->query = query;
    base->unlock = unlock;
    base->unlock_stop = unlock_stop;
    push->create = create;
}

static void gst_nxs_src_init(GstNxsSrc *const self) {
    self->source = new LinkSource();
    gst_base_src_set_live(GST_BASE_SRC(self), TRUE);
    gst_base_src_set_format(GST_BASE_SRC(self), GST_FORMAT_TIME);
}

namespace {

gboolean plugin_init(GstPlugin *const plugin) {
    GST_DEBUG_CATEGORY_INIT(nxs_src_debug, "nxssrc", 0, "NXS link source");
    nxs_gst::register_origin_meta();

    return gst_element_register(plugin, "nxssrc", GST_RANK_NONE, gst_nxs_src_get_type());
}

} // namespace

GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, nxs, "A camera link's frames over libnxs", plugin_init,
                  NXSSRC_VERSION, "Apache 2.0", "nxs", "https://aliensense.github.io/nxs-docs/")
