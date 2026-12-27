// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <redbrain/nxs/nxs_consumer.h>

namespace nxs_gst {

/**
 * @brief   Take the claim of the link `<port>-<link>` for one session this
 *          process opens on the link itself, in the line `nxssrc (pid N)`.
 * @details `nxs up` and a set beside the image processor's loop read the
 *          claim. A session that outlives its pipeline, on a buffer the
 *          application keeps, overlaps the next pipeline's on the same link,
 *          so the process takes the claim once and frees it at its sessions'
 *          last release (`release_link_claim`). A child forked without exec
 *          drops the claims it inherited, so the parent's release frees them.
 * @param   port    The link's port.
 * @param   link    The link.
 * @param   holder  Receives the holder's line where another process holds the claim.
 * @return  0, `-EBUSY` with the holder's line, `-ENOSPC` past the links one
 *          process claims, `-ENOMEM` where the fork's handler does not
 *          register, else the store's negative errno.
 */
int take_link_claim(const char *port, const char *link, char (&holder)[NXS_CLAIM_LINE_LEN]);

/**
 * @brief   Release one session's hold of the link's claim; the last frees it.
 * @param   port  The link's port.
 * @param   link  The link.
 * @return  0, `-ENOENT` for a claim this process does not hold, else the release's negative errno.
 */
int release_link_claim(const char *port, const char *link);

} // namespace nxs_gst
