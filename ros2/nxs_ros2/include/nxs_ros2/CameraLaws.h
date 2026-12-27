// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <atomic>
#include <chrono>
#include <functional>
#include <optional>
#include <span>
#include <string>
#include <thread>
#include <vector>

#include <redbrain/nxs/ControlsWords.h>

#include <frames_port/FrameSourceI.h>

namespace nxs::cam {
class FirstFrame;
} // namespace nxs::cam

namespace nxs_ros2 {

using nxs::cam::CAMERA_CONTROLS;
using nxs::cam::ClockOffset;
using nxs::cam::frame_bytes;
using nxs::cam::frame_stamp_ns;
using nxs::cam::StampLaw;
using nxs::cam::stamp_law;
using nxs::owner::FrameSourceI;

/// How long one wait for a frame lasts: frames come at the link's rate.
constexpr uint64_t FRAME_WAIT_NS = 2000000000ULL;
/// The waits in a row without a frame that end the node: the stream ended, and nxsd starts it again.
constexpr int SILENT_WAITS = 3;
/// Between the lines that name the stamp's lag and the rate.
constexpr int64_t REPORT_NS = 60000000000LL;
/// Between the link's health on the diagnostics topic.
constexpr int64_t DIAGNOSTICS_NS = 1000000000LL;
/// The bytes of a frame the change check reads, at an even stride over its buffer.
constexpr size_t CHANGE_SAMPLES = 4096;
/// How long a frame's digest may stay the same before the frames repeat.
constexpr int64_t REPEAT_NS = 1000000000LL;

/// How long one slice of the service thread may wait for work: a stop ends the thread within one.
constexpr int64_t SERVICE_SLICE_NS = 100000000LL;

/// The line the node prints once its frame session is open, before its first frame.
constexpr const char *CAMERA_OPEN = "session open";
/// What the node prints, and ends on, when its session does not open; the reason follows in brackets.
constexpr const char *SESSION_REFUSED = "the session did not open";
/// The line the node prints once at its first frame.
constexpr const char *CAMERA_DELIVERING = "first frame";
/// The event the node names when its frames stop changing while their stamps advance.
constexpr const char *FRAMES_REPEAT = "frames repeat";
/// The line that names the event, once, as the node ends.
constexpr const char *FRAMES_REPEAT_LINE =
    "frames repeat: the picture did not change for 1 s while the stamps advanced; the session is lost";

/**
 * @brief   The node's two clocks, which a test replaces.
 */
class ClockI {
public:
    virtual ~ClockI() = default;

    /// `CLOCK_MONOTONIC` in nanoseconds.
    [[nodiscard]] virtual int64_t monotonic_ns() const = 0;

    /// `CLOCK_REALTIME` in nanoseconds.
    [[nodiscard]] virtual int64_t realtime_ns() const = 0;
};

/**
 * @brief   The clocks read in one bracket (`nxs::cam::clock_offset`):
 *          the realtime clock's offset from the monotonic clock.
 * @param   clock  The clocks.
 * @return  The bracket's middle and the realtime clock's offset from it.
 */
ClockOffset clock_offset(const ClockI &clock);

/**
 * @brief   `CLOCK_MONOTONIC` and `CLOCK_REALTIME`.
 */
class SystemClock final : public ClockI {
public:
    [[nodiscard]] int64_t monotonic_ns() const override;

    [[nodiscard]] int64_t realtime_ns() const override;
};

/**
 * @brief   Say one line on the output, whole: a program's loop and its frames port's thread both say lines.
 * @param   line  The line, with no newline.
 */
void say(const std::string &line);

/**
 * @brief   A ROS node's name, the camera node's and the encoded node's: two
 *          words joined by `_`, every character outside letters, digits and
 *          `_` mapped to `_`, since a declaration's node names hold `-`.
 * @param   first   The port, `cam0`, or the encoder node, `enc-cam0-a`.
 * @param   second  The link, `A`, or the encoder's output, `encoded`.
 * @return  The name, `cam0_A` or `enc_cam0_a_encoded`.
 */
std::string ros_node_name(const std::string &first, const std::string &second);

/**
 * @brief   The line of a link whose capture record or timing does not read.
 * @param   port  The port, `cam0`.
 * @param   link  The link, `A`.
 * @param   rc    The read's negative errno.
 * @return  The line, which names `nxs up` where the link has no record.
 */
std::string record_error(const std::string &port, const std::string &link, int rc);

/**
 * @brief   The link over one diagnostics period.
 *
 * @details The frames a second the node delivered, by their stamps, the
 *          frames that arrived in the period, the link's recoveries since
 *          the node started, the frames the session never handed in the
 *          period, by the gaps in their numbers, whether the port Context
 *          held the link down at the period's last frame, whether its
 *          frames repeat, and how its camera follows the node's controls
 *          (`nxs::cam::controls_words`), empty where nothing takes them.
 */
struct Health {
    double delivered_fps;
    uint32_t frames;
    uint32_t recoveries;
    uint64_t lost{0};
    bool held;
    bool repeating;
    std::string controls;
};

/// `diagnostic_msgs/DiagnosticStatus`'s levels.
enum class Level : uint8_t {
    OK = 0,
    WARN = 1,
    ERROR = 2,
};

/// A health's level and message, as the diagnostics topic carries them.
struct Status {
    Level level;
    std::string message;
};

/**
 * @brief   The status of a period's health.
 *
 * @details ERROR when the frames repeat. WARN while the port Context holds
 *          the link down. ERROR over a period in which no frame arrived.
 *          WARN over a period whose frames added no interval, and while
 *          the camera does not follow the node's controls. OK while it
 *          delivers.
 * @param   health  The period's health.
 * @return  The level and the message.
 */
Status status_of(const Health &health);

/**
 * @brief   The line the node says at each change of how its camera follows
 *          the node's controls.
 */
class ControlsLine {
public:
    /**
     * @brief   The lines to say for `words`: none where they did not change.
     * @details The line is `CAMERA_CONTROLS: <words>`, and an unconfigured
     *          camera's carries the next command under it.
     * @param   words  `nxs::cam::controls_words`, empty for nothing taken.
     * @param   port   The link's port, which the next command names.
     * @return  The lines, none for none.
     */
    std::vector<std::string> changed(const std::string &words, const std::string &port);

private:
    std::string _said;
};

/**
 * @brief   Counts what `Health` carries.
 *
 * @details The rate is the intervals between the stamps of consecutive
 *          frames that reached the topics, over their summed length, so
 *          the node's scheduling of their arrival does not move it. An
 *          interval counts in the report that holds its later frame. A
 *          start, a recovery and a stamp no later than the one before open
 *          a new chain: that frame adds no interval. A recovery is a frame
 *          that finds the link up after one that found it held down: the
 *          executor's tick joined the link again while the node ran.
 */
class HealthMeter {
public:
    explicit HealthMeter(const int64_t now_ns) : _since(now_ns) {
    }

    /// One frame arrived, the link `up` or held down.
    void frame(bool up);

    /**
     * @brief   The arriving frame's number: the gap since the last frame's is
     *          the frames lost.
     * @details A gap is frames the node did not take, or frames the capture
     *          numbered and never handed out. A number at or below the last
     *          one counts nothing: a session that opens again numbers its
     *          frames again.
     * @param   number  The frame's index.
     */
    void numbered(uint64_t number);

    /// One frame reached the topics, stamped `stamp_ns` on the monotonic clock.
    void delivered(int64_t stamp_ns);

    /**
     * @brief   The period's health once DIAGNOSTICS_NS passed since the last one.
     * @details A period whose frames added no interval while the link was up
     *          has no rate: a start, a recovery or a stamp that did not
     *          advance. The first such period gives no health, and the next
     *          period starts. A second such period in a row gives its health.
     * @param   now_ns  The monotonic time.
     * @return  The health, or none before the period ends and for a first such period.
     */
    std::optional<Health> due(int64_t now_ns);

    /**
     * @brief   The health since the last one, due or not; a new period starts.
     * @param   now_ns  The monotonic time.
     * @return  The health.
     */
    Health taken(int64_t now_ns);

private:
    int64_t _since;
    /// The last delivered frame's stamp, none after a start or a recovery.
    std::optional<int64_t> _last;
    /// The intervals since the last report, and their summed length in nanoseconds.
    uint64_t _intervals{0};
    int64_t _span{0};
    /// The frames that arrived since the last report, the link up or held down.
    uint32_t _frames{0};
    uint32_t _recoveries{0};
    /// The frames lost since the last report, and the last frame's number.
    uint64_t _lost{0};
    std::optional<uint64_t> _number;
    bool _held{false};
    /// The last period's frames added no interval while the link was up.
    bool _untimed{false};
};

/**
 * @brief   Whether a stream's pixels still change.
 *
 * @details A digest of each frame's sampled bytes, about CHANGE_SAMPLES at
 *          an even stride, the CRC-32 of zlib. The same digest for
 *          REPEAT_NS of frames is the event. A uniform picture, every
 *          sampled byte one value, is judged nothing: a capped lens
 *          repeats by right.
 */
class FrameChange {
public:
    /**
     * @brief   One frame's buffer.
     * @param   buffer  The frame's image.
     * @param   now_ns  The monotonic time it came to hand.
     * @return  true once, at the frame that makes REPEAT_NS of one digest.
     */
    bool frame(std::span<const uint8_t> buffer, int64_t now_ns);

private:
    std::optional<uint32_t> _digest;
    int64_t _since{0};
    bool _said{false};
};

/**
 * @brief   The CRC-32 zlib computes.
 * @param   data  The bytes.
 * @return  The CRC.
 */
uint32_t crc32(std::span<const uint8_t> data);

/**
 * @brief   What the frame loop hands each frame to: the topics, the
 *          journal's lines and the port Context's view of the link.
 */
class CameraSinkI {
public:
    virtual ~CameraSinkI() = default;

    /// One line for the journal, which nxsd reads.
    virtual void log(const std::string &line) = 0;

    /// Whether the port Context holds the link up now.
    virtual bool up() = 0;

    /// Whether the link's capture record names a sensor test pattern now, asked as the frames repeat.
    virtual bool pattern() = 0;

    /**
     * @brief   Where a frame's image is copied: the image message's own
     *          buffer, or the frames port's slot while a copy seat is attached.
     * @param   frame  The frame.
     * @return  At least `frame_bytes(frame)` bytes, valid until the next call.
     */
    virtual std::span<uint8_t> buffer(const nxs_frame &frame) = 0;

    /**
     * @brief   Publish a frame and the image the loop copied into `buffer`.
     * @details A sink copies `image` into its message only where `image` is
     *          not its own buffer and a subscriber takes the message.
     * @param   stamp_realtime_ns  The frame's stamp on the realtime clock.
     * @param   frame              The frame.
     * @param   image              The frame's image, the span `buffer` handed for it.
     * @return  0 or a negative errno that ends the node.
     */
    virtual int publish(int64_t stamp_realtime_ns, const nxs_frame &frame, std::span<const uint8_t> image) = 0;

    /// The link's health over one period.
    virtual void diagnose(const Health &health) = 0;
};

/**
 * @brief   The frame loop: each frame stamped and published; the lag and
 *          the rate named every REPORT_NS, the link's health handed to the
 *          sink every DIAGNOSTICS_NS.
 *
 * @details A frame that arrives while the link is held down is not copied
 *          or published, and keeps the stream alive. The clocks' offset is
 *          read in one bracket before any per-frame work: the copy and the
 *          digest must not land in the stamp. Under the first-frame rule of
 *          a session the owner opened (`FirstFrame.h`), each wait before the
 *          first frame ends where the rule's does, its lines are said, and a
 *          restart counts the silence from 0 again.
 * @param   source  The frame session.
 * @param   law     The link's stamp law.
 * @param   sink    The topics.
 * @param   clock   The clocks.
 * @param   stop    Whether a signal asked for the end, read before each wait.
 * @param   first   The session's first-frame rule, NULL for none.
 * @return  0 when `stop` asked for the end; 1 once the stream ended, stayed
 *          silent for SILENT_WAITS waits of FRAME_WAIT_NS, the rule's second
 *          silence passed, a frame did not copy or publish, or the frames
 *          repeat with no test pattern on.
 */
int run_frames(FrameSourceI &source, const StampLaw &law, CameraSinkI &sink, const ClockI &clock,
               const std::function<bool()> &stop, nxs::cam::FirstFrame *first = nullptr);

/**
 * @brief   A thread that runs one bounded slice of work after another until
 *          it is stopped: the node's parameter services beside its frames.
 *
 * @details The stop is a flag the thread reads before each slice, so no
 *          order of the stop and the thread's start leaves it running: a
 *          stop that lands before the first slice runs none. `wake` ends a
 *          slice in its wait, and a wake the slice misses costs one slice.
 */
class ServiceThread {
public:
    /**
     * @brief   Start the thread.
     * @param   slice  One slice of work, which returns within the time it is given, in nanoseconds.
     * @param   wake   Ends a slice that waits, called once by the stop; it may do nothing.
     */
    ServiceThread(std::function<void(int64_t)> slice, std::function<void()> wake);
    ~ServiceThread();

    ServiceThread(const ServiceThread &) = delete;
    ServiceThread &operator=(const ServiceThread &) = delete;

    /// Stop the thread and wait for its end; a second call does nothing.
    void stop();

private:
    void run();

    std::function<void(int64_t)> _slice;
    std::function<void()> _wake;
    std::atomic<bool> _stopping{false};
    std::thread _thread;
};

/**
 * @brief   The node's parameter services on a thread of their own, over
 *          `executor`: each slice one `spin_once` given `SERVICE_SLICE_NS`,
 *          the wake its `cancel`.
 *
 * @details The executor's cancel reaches only a spin in hand, so the slice's
 *          own bound is what ends the thread after a cancel it missed.
 * @tparam  Executor  rclcpp's executor, or a test's: `spin_once(std::chrono::nanoseconds)` and `cancel()`.
 * @param   executor  The executor; it outlives the thread.
 * @return  The running thread.
 */
template<typename Executor>
ServiceThread spin_services(Executor &executor) {
    return ServiceThread(
        [&executor](const int64_t slice_ns) { executor.spin_once(std::chrono::nanoseconds(slice_ns)); },
        [&executor] { executor.cancel(); });
}

} // namespace nxs_ros2
