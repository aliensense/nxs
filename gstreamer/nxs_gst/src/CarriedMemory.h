// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

/**
 * @file
 * @brief   The caps and the buffers of frames carried down the pipeline in
 *          their own memory: the device memory their frame library names,
 *          else their dmabuf.
 *
 * @details A frame library that names its frames' device memory (a kind,
 *          `nxs_frame_planes.memory`, with a descriptor) is offered as
 *          `video/x-raw(memory:<kind>)`, ahead of `memory:DMABuf` where the
 *          frame's dmabuf holds its image. The element knows no kind by
 *          name: it hands the descriptor on under the kind the library says.
 */

#include <string>

#include <gst/video/video.h>

#include "SessionShare.h"

namespace nxs_gst {

/**
 * @brief   The device memory kind a frame's planes name, empty where they
 *          name none or carry no descriptor.
 * @param   planes  The frame's planes.
 * @return  The kind.
 */
std::string kind_of(const nxs_frame_planes &planes);

/**
 * @brief   The caps of a session's frames carried in their own memory, in
 *          the order the element prefers them.
 * @param   info    The frames' video format, geometry and rate.
 * @param   kind    The device memory its frame library names, empty for none.
 * @param   dmabuf  Whether the frame's dmabuf holds its image.
 * @return  A new reference: `memory:<kind>` where a kind is named, then
 *          `memory:DMABuf` where the dmabuf holds the image; empty for
 *          neither.
 */
GstCaps *carrying_caps(const GstVideoInfo &info, const std::string &kind, bool dmabuf);

/**
 * @brief   The memories `caps` carry, as a refusal names them.
 * @param   caps  The caps.
 * @return  `memory:<kind> or memory:DMABuf`, one name for one structure.
 */
std::string memories_of(const GstCaps *caps);

/**
 * @brief   Whether a downstream's caps name a device memory.
 * @param   caps  The downstream's caps, unfiltered.
 * @return  true where a structure's features name a memory other than
 *          system memory; caps of `ANY`, and features of `ANY`, name none.
 */
bool names_device_memory(const GstCaps *caps);

/**
 * @brief   Whether a downstream's caps take system memory: a copy.
 * @param   caps  The downstream's caps, unfiltered.
 * @return  true for caps that intersect `video/x-raw`, `ANY` included.
 */
bool takes_copy(const GstCaps *caps);

/**
 * @brief   The structures of `offered` whose memory a downstream names.
 * @param   offered  The caps a frame can be carried in, one memory each.
 * @param   peer     The downstream's caps, unfiltered.
 * @return  A new reference, empty where the downstream names none of them.
 */
GstCaps *named_by(const GstCaps *offered, const GstCaps *peer);

/**
 * @brief   Whether `caps` carry a frame in the device memory `kind` names.
 * @param   caps  Negotiated caps.
 * @param   kind  The kind the frame library names, empty for none.
 * @return  true for caps of `memory:<kind>`.
 */
bool carries_kind(const GstCaps *caps, const std::string &kind);

/**
 * @brief   A buffer whose one memory is a frame's device memory descriptor.
 *
 * @details The memory is read-only and carries no video meta: an element
 *          that takes the kind reads the descriptor for the frame's layout.
 *          The frame is the buffer's until the pipeline frees the memory.
 * @param   planes  The frame's planes, its descriptor among them.
 * @param   token   The frame's hold (`SessionShare::carry`), given back as
 *                  the memory is freed.
 * @return  The buffer.
 */
GstBuffer *descriptor_buffer(const nxs_frame_planes &planes, gpointer token);

} // namespace nxs_gst
