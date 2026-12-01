// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <redbrain/nxs/nxs_consumer.h>

namespace nxs::owner {

/// Between two reports of the count: the time push's cadence (`nxs-time-push --interval-ms`).
constexpr int64_t REPORT_PERIOD_NS = 1000000000LL;

/**
 * @brief   A frames program's report to its holder (`nxs_consumer.h`): open
 *          once what it opens is open, then the frames it counted once a period.
 *
 * @details A holder ends a row that reports no open within its open bound.
 *          After a frame it reads a count that stands still from one report
 *          to the next as the row's resource silent. So the program reports
 *          open once what it opens is open, before its first frame, then its
 *          count every REPORT_PERIOD_NS, and a failed open reports its error. Started by hand no holder's
 *          descriptor is named: each report answers `-ENOTCONN` and writes
 *          nothing, and the program runs as it would under a holder.
 */
class FramesReport {
public:
    /**
     * @brief   Report what the program opens open, its count 0.
     * @param   now_ns  The monotonic time, from which the next period counts.
     * @return  0, `-ENOTCONN` by hand, else the write's negative errno.
     */
    int opened(const int64_t now_ns) {
        _open = true;
        _count = 0;
        _reported_ns = now_ns;

        return nxs_consumer_report(1, 0, 0);
    }

    /**
     * @brief   Report an open that failed, with its error.
     * @param   error  The failure as a negative errno.
     * @return  0, `-ENOTCONN` by hand, else the write's negative errno.
     */
    int failed(const int16_t error) {
        _open = false;

        return nxs_consumer_report(0, error, _count);
    }

    /// Count one frame.
    void frame() {
        _count++;
    }

    /**
     * @brief   Report the count once REPORT_PERIOD_NS passed since the last report.
     * @param   now_ns  The monotonic time.
     * @return  0 where nothing is due or before an open, `-ENOTCONN` by hand,
     *          else the write's negative errno.
     */
    int due(const int64_t now_ns) {
        if (!_open || now_ns - _reported_ns < REPORT_PERIOD_NS) {
            return 0;
        }
        _reported_ns = now_ns;

        return nxs_consumer_report(1, 0, _count);
    }

private:
    int64_t _reported_ns{0};
    uint32_t _count{0};
    bool _open{false};
};

} // namespace nxs::owner
