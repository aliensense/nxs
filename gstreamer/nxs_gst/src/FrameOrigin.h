// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

#include <gst/gst.h>

namespace nxs_gst {

/**
 * @brief   Register the meta that carries a camera frame's origin, once in
 *          the process.
 * @details `nxssrc`'s plugin registers it as it loads, and the encoder
 *          program before it parses its pipeline. A second call finds the
 *          meta registered and does nothing.
 */
void register_origin_meta();

/**
 * @brief   Put the camera frame's origin on a buffer: the stamp the camera
 *          node published it at and its number.
 * @param   buffer       The buffer, writable.
 * @param   realtime_ns  The stamp on `CLOCK_REALTIME`.
 * @param   number       The camera frame's number.
 * @return  false where the buffer took no meta.
 */
bool add_origin(GstBuffer *buffer, int64_t realtime_ns, uint64_t number);

/**
 * @brief   Read the camera frame's origin a buffer carries.
 * @param   buffer       The buffer.
 * @param   realtime_ns  Receives the stamp on `CLOCK_REALTIME`.
 * @param   number       Receives the camera frame's number.
 * @return  false where the buffer carries none.
 */
bool origin_of(GstBuffer *buffer, int64_t &realtime_ns, uint64_t &number);

} // namespace nxs_gst
