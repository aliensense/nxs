// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "CarriedMemory.h"

#include <string.h>

#include <gst/allocators/allocators.h>

namespace nxs_gst {

namespace {

/// The caps feature of a memory kind.
std::string feature_of(const std::string &kind) {
    return "memory:" + kind;
}

/// `caps` with one more structure, `info`'s, carried in the memory `feature` names.
void append_carried(GstCaps *const caps, const GstVideoInfo &info, const char *const feature) {
    GstCaps *const plain = gst_video_info_to_caps(&info);
    gst_caps_append_structure_full(caps, gst_structure_copy(gst_caps_get_structure(plain, 0)),
                                   gst_caps_features_new(feature, nullptr));
    gst_caps_unref(plain);
}

/// Whether a structure's `features` name `memory`: features of `ANY` name none.
bool names(const GstCapsFeatures *const features, const char *const memory) {
    return !gst_caps_features_is_any(features) && gst_caps_features_contains(features, memory);
}

} // namespace

std::string kind_of(const nxs_frame_planes &planes) {
    if (planes.descriptor == nullptr || planes.descriptor_size == 0) {
        return "";
    }

    return std::string(planes.memory, strnlen(planes.memory, sizeof(planes.memory)));
}

GstCaps *carrying_caps(const GstVideoInfo &info, const std::string &kind, const bool dmabuf) {
    GstCaps *const caps = gst_caps_new_empty();
    if (!kind.empty()) {
        append_carried(caps, info, feature_of(kind).c_str());
    }
    if (dmabuf) {
        append_carried(caps, info, GST_CAPS_FEATURE_MEMORY_DMABUF);
    }

    return caps;
}

std::string memories_of(const GstCaps *const caps) {
    std::string names;
    for (guint i = 0; i < gst_caps_get_size(caps); i++) {
        gchar *const name = gst_caps_features_to_string(gst_caps_get_features(caps, i));
        names += (names.empty() ? "" : " or ") + std::string(name);
        g_free(name);
    }

    return names;
}

bool names_device_memory(const GstCaps *const caps) {
    for (guint i = 0; i < gst_caps_get_size(caps); i++) {
        const GstCapsFeatures *const features = gst_caps_get_features(caps, i);
        for (guint f = 0; !gst_caps_features_is_any(features) && f < gst_caps_features_get_size(features); f++) {
            const gchar *const name = gst_caps_features_get_nth(features, f);
            if (g_str_has_prefix(name, "memory:") && strcmp(name, GST_CAPS_FEATURE_MEMORY_SYSTEM_MEMORY) != 0) {
                return true;
            }
        }
    }

    return false;
}

bool takes_copy(const GstCaps *const caps) {
    GstCaps *const system = gst_caps_new_empty_simple("video/x-raw");
    const bool takes = gst_caps_can_intersect(caps, system);
    gst_caps_unref(system);

    return takes;
}

GstCaps *named_by(const GstCaps *const offered, const GstCaps *const peer) {
    GstCaps *const named = gst_caps_new_empty();
    for (guint i = 0; i < gst_caps_get_size(offered); i++) {
        const GstCapsFeatures *const features = gst_caps_get_features(offered, i);
        const gchar *const memory = gst_caps_features_get_nth(features, 0);
        for (guint j = 0; memory != nullptr && j < gst_caps_get_size(peer); j++) {
            if (names(gst_caps_get_features(peer, j), memory)) {
                gst_caps_append_structure_full(named, gst_structure_copy(gst_caps_get_structure(offered, i)),
                                               gst_caps_features_copy(features));
                break;
            }
        }
    }

    return named;
}

bool carries_kind(const GstCaps *const caps, const std::string &kind) {
    return !kind.empty() && gst_caps_get_size(caps) != 0
           && gst_caps_features_contains(gst_caps_get_features(caps, 0), feature_of(kind).c_str());
}

GstBuffer *descriptor_buffer(const nxs_frame_planes &planes, const gpointer token) {
    // The library owns the descriptor: no element downstream writes it.
    const auto size = static_cast<gsize>(planes.descriptor_size);

    return gst_buffer_new_wrapped_full(GST_MEMORY_FLAG_READONLY, const_cast<void *>(planes.descriptor), size, 0, size,
                                       token, SessionShare::give_back);
}

} // namespace nxs_gst
