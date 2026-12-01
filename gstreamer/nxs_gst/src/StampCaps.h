// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

namespace nxs_gst {

/// The caps of the reference timestamp each buffer of `nxssrc` carries: the frame's start-of-frame stamp, and
/// the capture stack's exposure of the frame as its duration.
constexpr const char *STAMP_CAPS = "timestamp/x-nxs-frame";

} // namespace nxs_gst
