// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/CameraLaws.h"

#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include <algorithm>
#include <array>
#include <utility>

#include <redbrain/nxs/FirstFrame.h>

namespace nxs_ros2 {

namespace {

constexpr int64_t NS_PER_S = 1000000000LL;
constexpr double NS_PER_MS = 1e6;

/// zlib's CRC-32 table, reflected polynomial 0xEDB88320.
constexpr std::array<uint32_t, 256> CRC_TABLE = [] {
    std::array<uint32_t, 256> table{};
    for (uint32_t n = 0; n < table.size(); n++) {
        uint32_t c = n;
        for (int k = 0; k < 8; k++) {
            c = (c & 1U) != 0 ? 0xEDB88320U ^ (c >> 1) : c >> 1;
        }
        table[n] = c;
    }

    return table;
}();

std::string strerror_of(const int rc) {
    return strerror(rc < 0 ? -rc : rc);
}

int64_t clock_ns(const clockid_t id) {
    timespec ts{};
    clock_gettime(id, &ts);

    return static_cast<int64_t>(ts.tv_sec) * NS_PER_S + ts.tv_nsec;
}

/// A frame `next` handed, given back to its session as the holder leaves its scope.
class HeldFrame {
public:
    HeldFrame(FrameSourceI &source, CameraSinkI &sink, const nxs_frame &frame)
        : _source(source)
          , _sink(sink)
          , _frame(frame) {
    }

    ~HeldFrame() {
        if (const int rc = _source.release(_frame); rc != 0) {
            _sink.log("a frame did not go back to its session (" + strerror_of(rc) + ")");
        }
    }

    HeldFrame(const HeldFrame &) = delete;
    HeldFrame &operator=(const HeldFrame &) = delete;

private:
    FrameSourceI &_source;
    CameraSinkI &_sink;
    nxs_frame _frame;
};

/// What the frame loop carries from one frame to the next: the link's health, the repeat judge and the rate line's sums.
struct LoopState {
    HealthMeter meter;
    FrameChange change;
    int64_t reported;
    uint64_t count;
    int64_t lag_total;
};

/// The link's health handed to the sink once a period is due.
void report_health(HealthMeter &meter, CameraSinkI &sink, const int64_t now_ns) {
    if (const std::optional<Health> health = meter.due(now_ns)) {
        sink.diagnose(*health);
    }
}

/**
 * @brief   The first-frame rule's step on a wait that passed with no frame,
 *          its lines said.
 * @param   first      The rule, NULL for none.
 * @param   silent_ns  The silence, from 0 again after a restart.
 * @return  1 where the rule's second silence passed, else 0.
 */
int first_waited(nxs::cam::FirstFrame *const first, CameraSinkI &sink, uint64_t &silent_ns) {
    const nxs::cam::FirstWait step = first != nullptr ? first->waited(silent_ns) : nxs::cam::FirstWait::WAIT;
    if (step == nxs::cam::FirstWait::WAIT) {
        return 0;
    }
    for (const char *const line: {first->said(), first->warned()}) {
        if (line[0] != '\0') {
            sink.log(line);
        }
    }
    silent_ns = 0;

    return step == nxs::cam::FirstWait::SILENT ? 1 : 0;
}

/**
 * @brief   Wait for the next frame, the wait shortened to the first-frame
 *          rule's where it runs.
 * @param   first      The session's first-frame rule, NULL for none.
 * @param   silent_ns  The silence so far, counted here.
 * @return  0 with `frame`, `-ETIMEDOUT` for a wait that passed, 1 once the
 *          stream ended, the rule's second silence passed or the stream
 *          stayed silent for SILENT_WAITS waits of FRAME_WAIT_NS, its line
 *          said.
 */
int wait_frame(FrameSourceI &source, CameraSinkI &sink, nxs::cam::FirstFrame *const first, uint64_t &silent_ns,
               nxs_frame &frame) {
    const uint64_t wait_ns = first != nullptr ? first->wait_ns(silent_ns, FRAME_WAIT_NS) : FRAME_WAIT_NS;
    if (const int rc = source.next(wait_ns, frame); rc == -ETIMEDOUT) {
        silent_ns += wait_ns;
        if (first_waited(first, sink, silent_ns) != 0) {
            return 1;
        }
        if (silent_ns >= SILENT_WAITS * FRAME_WAIT_NS) {
            sink.log("no frame for " + std::to_string(SILENT_WAITS * FRAME_WAIT_NS / 1000000000ULL) +
                     " s: the stream ended");
            return 1;
        }
        return -ETIMEDOUT;
    } else if (rc == -EPIPE) {
        // The session's close then makes no call to the capture stack, whose daemon may be gone.
        sink.log("the capture stack ended the stream");
        return 1;
    } else if (rc != 0) {
        sink.log("a frame was not handed over (" + strerror_of(rc) + ")");
        return 1;
    }
    silent_ns = 0;
    if (first != nullptr) {
        first->delivered();
    }

    return 0;
}

/**
 * @brief   A live frame's image copied into the sink's buffer, judged for
 *          repeats and published.
 * @param   stamp_ns  The frame's stamp on the monotonic clock.
 * @param   now       The clocks' bracket read before the frame's work.
 * @return  0, or 1 for a frame that did not copy or publish, or frames that
 *          repeat with no test pattern on, its line said.
 */
int deliver(FrameSourceI &source, CameraSinkI &sink, const nxs_frame &frame, const int64_t stamp_ns,
            const ClockOffset &now, LoopState &state) {
    const std::span<uint8_t> buffer = sink.buffer(frame);
    if (const int rc = source.copy(frame, buffer); rc != 0) {
        sink.log("a frame was not handed over (" + strerror_of(rc) + ")");
        return 1;
    }
    if (state.change.frame(buffer, now.monotonic_ns) && !sink.pattern()) {
        sink.log(FRAMES_REPEAT_LINE);
        Health health = state.meter.taken(now.monotonic_ns);
        health.repeating = true;
        sink.diagnose(health);
        return 1;
    }
    if (const int rc = sink.publish(stamp_ns + now.offset_ns, frame, buffer); rc != 0) {
        sink.log("a frame was not processed (" + strerror_of(rc) + ")");
        return 1;
    }
    // The monotonic stamp, not the published one: a step of the realtime clock would land in the span.
    state.meter.delivered(stamp_ns);

    return 0;
}

/// One delivered frame's lag into the sums, and the lag and the rate said once REPORT_NS passed.
void rate_line(CameraSinkI &sink, const int64_t lag_ns, const int64_t now_ns, LoopState &state) {
    state.count++;
    state.lag_total += lag_ns;
    if (now_ns - state.reported < REPORT_NS) {
        return;
    }
    const double seconds = static_cast<double>(now_ns - state.reported) / NS_PER_S;
    char line[64];
    snprintf(line, sizeof(line), "stamp lag %.1f ms, %.1f fps",
             static_cast<double>(state.lag_total) / static_cast<double>(state.count) / NS_PER_MS,
             static_cast<double>(state.count) / seconds);
    sink.log(line);
    state.reported = now_ns;
    state.count = 0;
    state.lag_total = 0;
}

} // namespace

ClockOffset clock_offset(const ClockI &clock) {
    return nxs::cam::clock_offset([&clock] { return clock.monotonic_ns(); }, [&clock] { return clock.realtime_ns(); });
}

int64_t SystemClock::monotonic_ns() const {
    return clock_ns(CLOCK_MONOTONIC);
}

int64_t SystemClock::realtime_ns() const {
    return clock_ns(CLOCK_REALTIME);
}

void say(const std::string &line) {
    flockfile(stdout);
    fputs(line.c_str(), stdout);
    fputc('\n', stdout);
    fflush(stdout);
    funlockfile(stdout);
}

std::string ros_node_name(const std::string &first, const std::string &second) {
    std::string name = first + "_" + second;
    for (char &c: name) {
        // A ROS node name holds letters, digits and `_` alone: a declaration's `-` would abort the node.
        if (isalnum(static_cast<unsigned char>(c)) == 0) {
            c = '_';
        }
    }

    return name;
}

std::string record_error(const std::string &port, const std::string &link, const int rc) {
    // nxsd runs the camera node, and an `up` of one link of a port it runs is refused: the hint is the port's.
    if (rc == -ENOENT) {
        return port + "/" + link + ": no capture record (nxs up " + port + ")";
    }

    return port + "/" + link + ": " + strerror_of(rc) + " reading its capture record";
}

Status status_of(const Health &health) {
    if (health.repeating) {
        return {.level = Level::ERROR, .message = FRAMES_REPEAT};
    }
    if (health.held) {
        return {.level = Level::WARN, .message = "the port holds the link down"};
    }
    if (health.frames == 0) {
        return {.level = Level::ERROR, .message = "no frame delivered"};
    }
    // The rate is 0 exactly when the period's frames added no interval.
    if (health.delivered_fps == 0.0) {
        return {.level = Level::WARN, .message = "frames arrive with no interval to time"};
    }
    if (!health.controls.empty() && health.controls != nxs::cam::CONTROLS_FOLLOWED) {
        return {.level = Level::WARN, .message = std::string(CAMERA_CONTROLS) + ": " + health.controls};
    }
    char text[48];
    snprintf(text, sizeof(text), "delivering %.1f fps", health.delivered_fps);

    return {.level = Level::OK, .message = text};
}

std::vector<std::string> ControlsLine::changed(const std::string &words, const std::string &port) {
    if (words == _said) {
        return {};
    }
    _said = words;
    if (words.empty()) {
        return {};
    }
    std::vector<std::string> lines = {std::string(CAMERA_CONTROLS) + ": " + words};
    if (words == nxs::cam::CONTROLS_NOT_CONFIGURED) {
        lines.push_back("  - nxs up " + port);
    }

    return lines;
}

void HealthMeter::frame(const bool up) {
    _frames++;
    if (up && _held) {
        _recoveries++;
        // The interval across the hold would carry the time the port held the link down.
        _last.reset();
    }
    _held = !up;
}

void HealthMeter::numbered(const uint64_t number) {
    // A session that takes its frames whatever the node does replaces those the node did not take, and the capture
    // numbers frames it never hands out: both are a gap in the numbers.
    if (_number && number > *_number + 1) {
        _lost += number - *_number - 1;
    }
    _number = number;
}

void HealthMeter::delivered(const int64_t stamp_ns) {
    // A stamp that does not advance opens a new chain, as a start and a recovery do.
    if (_last && stamp_ns > *_last) {
        _intervals++;
        _span += stamp_ns - *_last;
    }
    _last = stamp_ns;
}

std::optional<Health> HealthMeter::due(const int64_t now_ns) {
    if (now_ns - _since < DIAGNOSTICS_NS) {
        return std::nullopt;
    }
    // run_frames delivers each frame that finds the link up before it asks, so frames that added no interval
    // opened a chain, as a start and a recovery do, or carried a stamp that did not advance.
    const bool untimed = _frames > 0 && _intervals == 0 && !_held;
    if (untimed && !_untimed) {
        _untimed = true;
        _since = now_ns;
        _frames = 0;
        return std::nullopt;
    }
    _untimed = untimed;

    return taken(now_ns);
}

Health HealthMeter::taken(const int64_t now_ns) {
    const double fps = _intervals == 0 ? 0.0 : static_cast<double>(_intervals) * NS_PER_S / static_cast<double>(_span);
    const Health health{.delivered_fps = fps, .frames = _frames, .recoveries = _recoveries, .lost = _lost,
                        .held = _held, .repeating = false, .controls = ""};
    _since = now_ns;
    _lost = 0;
    _intervals = 0;
    _span = 0;
    _frames = 0;

    return health;
}

uint32_t crc32(const std::span<const uint8_t> data) {
    uint32_t c = 0xFFFFFFFFU;
    for (const uint8_t byte: data) {
        c = CRC_TABLE[(c ^ byte) & 0xFFU] ^ (c >> 8);
    }

    return c ^ 0xFFFFFFFFU;
}

bool FrameChange::frame(const std::span<const uint8_t> buffer, const int64_t now_ns) {
    if (buffer.empty()) {
        _digest.reset();
        return false;
    }
    const size_t stride = std::max<size_t>(1, buffer.size() / CHANGE_SAMPLES);
    std::array<uint8_t, 2 * CHANGE_SAMPLES> sample{};
    size_t count = 0;
    bool uniform = true;
    for (size_t at = 0; at < buffer.size() && count < sample.size(); at += stride) {
        sample[count] = buffer[at];
        uniform = uniform && sample[count] == sample[0];
        count++;
    }
    if (uniform) {
        _digest.reset();
        return false;
    }
    const uint32_t digest = crc32(std::span<const uint8_t>(sample.data(), count));
    if (!_digest || digest != *_digest) {
        _digest = digest;
        _since = now_ns;
        _said = false;
        return false;
    }
    if (_said || now_ns - _since < REPEAT_NS) {
        return false;
    }
    _said = true;

    return true;
}

int run_frames(FrameSourceI &source, const StampLaw &law, CameraSinkI &sink, const ClockI &clock,
               const std::function<bool()> &stop, nxs::cam::FirstFrame *const first) {
    bool delivered = false;
    uint64_t silent_ns = 0;
    const int64_t start = clock.monotonic_ns();
    LoopState state{.meter = HealthMeter(start), .change = {}, .reported = start, .count = 0, .lag_total = 0};
    while (!stop()) {
        nxs_frame frame{};
        if (const int rc = wait_frame(source, sink, first, silent_ns, frame); rc == -ETIMEDOUT) {
            report_health(state.meter, sink, clock.monotonic_ns());
            continue;
        } else if (rc != 0) {
            return rc;
        }
        // The frame goes back to the session as the loop leaves it, its image the message's by then.
        const HeldFrame held(source, sink, frame);
        if (!delivered) {
            sink.log(CAMERA_DELIVERING);
            delivered = true;
        }
        const bool live = sink.up();
        state.meter.frame(live);
        state.meter.numbered(frame.index);
        const ClockOffset now = clock_offset(clock);
        if (!live) {
            report_health(state.meter, sink, now.monotonic_ns);
            continue;
        }
        const int64_t stamp = frame_stamp_ns(law, frame.timestamp_ns, frame.exposure_ns);
        if (const int rc = deliver(source, sink, frame, stamp, now, state); rc != 0) {
            return rc;
        }
        report_health(state.meter, sink, now.monotonic_ns);
        rate_line(sink, now.monotonic_ns - stamp, now.monotonic_ns, state);
    }

    return 0;
}

ServiceThread::ServiceThread(std::function<void(int64_t)> slice, std::function<void()> wake)
    : _slice(std::move(slice))
      , _wake(std::move(wake))
      , _thread([this] { run(); }) {
}

ServiceThread::~ServiceThread() {
    stop();
}

void ServiceThread::stop() {
    if (_stopping.exchange(true) || !_thread.joinable()) {
        return;
    }
    _wake();
    _thread.join();
}

void ServiceThread::run() {
    while (!_stopping.load()) {
        _slice(SERVICE_SLICE_NS);
    }
}

} // namespace nxs_ros2
