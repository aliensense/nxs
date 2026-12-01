// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

/**
 * @file
 * @brief   `nxs-camera-owner <port> <link>`: a link's owner for a host with
 *          no ROS 2. It runs the camera node's frame loop over the link's
 *          session and serves the link's frames port, with a sink that only
 *          says its lines.
 *
 * @details `nxs-camera`, the starter, binds the link's socket and hands
 *          the listener down by `--frames-fd`. The owner opens its
 *          session at `--depth`, follows the camera's controls as the node
 *          does, and says the node's lines on its output, which the starter
 *          reads as it reads a camera node's. It exits 0 on SIGINT or
 *          SIGTERM, 1 when the session or the frames port does not open or
 *          its stream ends, 2 for a command line it does not read.
 */

#include <signal.h>

#include "nxs_ros2/LibnxsFrames.h"
#include "nxs_ros2/OwnerArgs.h"
#include "nxs_ros2/OwnerPort.h"

namespace nxs_ros2 {

namespace {

constexpr int EXIT_USAGE = 2;

volatile sig_atomic_t g_stopping = 0;

void on_signal(const int) {
    g_stopping = 1;
}

/**
 * @brief   The plain owner's sink: the loop's lines and the controls line,
 *          and no topic.
 *
 * @details The frame's copy lands in a buffer of the sink's own while no
 *          copy seat takes it, since the loop's repeat check reads it.
 */
class OwnerLines final : public CameraSinkI {
public:
    /**
     * @brief   The sink of one link.
     * @param   args    The link and its resource row.
     * @param   events  The taker of the owner's control events, NULL where none opened.
     * @param   why     The taker's open's report.
     */
    OwnerLines(const OwnerArgs &args, nxs_camera_events *const events, const nxs_camera_events_report &why)
        : _port(args.port)
          , _link(args.link)
          , _resource(args.resource)
          , _events(events)
          , _why(why) {
        nxs::cam::this_boot_id(_boot_id);
    }

    void log(const std::string &line) override {
        say(line);
    }

    bool up() override {
        return nxs::cam::link_up_now(_port.c_str(), _resource, _boot_id);
    }

    bool pattern() override {
        return nxs::cam::test_pattern_now(_port.c_str(), _link.c_str());
    }

    std::span<uint8_t> buffer(const nxs_frame &frame) override {
        // The size holds from frame to frame, so the buffer is allocated once.
        _image.resize(frame_bytes(frame));

        return _image;
    }

    int publish(const int64_t stamp_realtime_ns, const nxs_frame &frame, const std::span<const uint8_t> image) override {
        static_cast<void>(stamp_realtime_ns);
        static_cast<void>(frame);
        static_cast<void>(image);

        return 0;
    }

    void diagnose(const Health &health) override {
        static_cast<void>(health);
        nxs_camera_events_report report = _why;
        if (_events != nullptr && nxs_camera_events_status(_events, &report) != 0) {
            report = {};
        }
        char words[nxs::cam::CONTROLS_LEN]{};
        nxs::cam::controls_words(report, _events != nullptr, words);
        for (const std::string &line: _controls.changed(words, _port)) {
            say(line);
        }
    }

private:
    std::string _port;
    std::string _link;
    int _resource;
    nxs_camera_events *_events;
    nxs_camera_events_report _why;
    ControlsLine _controls;
    std::vector<uint8_t> _image;
    /// This boot's id as the port Context's head carries it; zeros where the kernel names none.
    uint8_t _boot_id[nxs::cam::BOOT_ID_LEN]{};
};

} // namespace

} // namespace nxs_ros2

int main(const int argc, char **const argv) {
    using namespace nxs_ros2;

    setvbuf(stdout, nullptr, _IOLBF, 0);
    OwnerArgs args;
    if (std::string error; !parse_owner_args(argc, argv, args, error)) {
        fprintf(stderr, "%s\n", error.c_str());
        return EXIT_USAGE;
    }
    nxs_capture record{};
    if (const int rc = nxs_capture_of(args.port.c_str(), args.link.c_str(), &record); rc != 0) {
        say(record_error(args.port, args.link, rc));
        return 1;
    }
    // The session opens at the starter's depth: the frame library reads it from the record.
    if (set_depth(record, args.served.depth) != 0) {
        say(args.port + "/" + args.link + ": the capture record has no room for its " + NXS_FRAMES_DEPTH_KEY
            + " line");
        return 1;
    }
    nxs_capture_timing timing{};
    if (const int rc = nxs_capture_timing_of(args.port.c_str(), args.link.c_str(), &timing); rc != 0) {
        say(record_error(args.port, args.link, rc));
        return 1;
    }
    const StampLaw law = stamp_law(timing);

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    const SystemClock clock;
    // The camera follows the owner's controls before the first frame, as it follows the node's.
    nxs_camera_events_report why{};
    nxs_camera_events *const events = nxs_camera_events_open(&record, &why);
    int rc = 1;
    {
        OwnerLines lines(args, events, why);
        LibnxsFrames frames;
        // `parse_owner_args` takes a format only where a session opens in it.
        uint32_t format = NXS_FRAME_RGB8;
        (void) nxs::cam::format_of(args.format.c_str(), format);
        if (std::string error; !frames.open(args.frames, args.frames_data, record, format, error)) {
            say(std::string(SESSION_REFUSED) + " (" + error + ")");
        } else if (OwnerPort port(frames, lines, say); port.start(record, args.served.frames_fd) == 0) {
            // The session is open and its requests are out. Where the link's capture file names the port's
            // output restart, a first wait with no frame restarts the output under the session.
            std::optional<nxs::cam::FirstFrame> first = frames.first_frame(record);
            say(CAMERA_OPEN);
            if (law.note[0] != '\0') {
                say(law.note);
            }
            rc = run_frames(port.source(), law, port.sink(), clock, [] { return g_stopping != 0; },
                            first ? &*first : nullptr);
            port.stop();
        }
    }
    nxs_camera_events_close(events);

    return rc;
}
