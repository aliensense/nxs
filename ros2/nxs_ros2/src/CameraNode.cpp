// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

/**
 * @file
 * @brief   The camera node of one link, `camera_node <port> <link>`: the
 *          link's frames through the host's frame library in libnxs, each
 *          published whole as `sensor_msgs/Image` through image_transport
 *          beside `sensor_msgs/CameraInfo`, stamped from the frame's stamp
 *          and the link's recorded timing.
 *
 * @details A frame is published only while this boot's port Context holds
 *          the link up: a link held down may carry the other link's
 *          stream. Once a second the link's health rides `/diagnostics`,
 *          with how the camera follows the node's controls where the camera
 *          library takes them (`nxs_camera_events_open`). A
 *          stream whose pixels stop changing for a second while its stamps
 *          advance is the event `frames repeat`: the node says it once and
 *          ends, and nxsd starts the session again, unless the link's
 *          capture record names a sensor test pattern. The node is the
 *          link's owner: where its starter hands down the link's listener
 *          (`--frames-fd`), it serves the link's frames port beside the
 *          topics, and its session opens at `--depth`. The camera's rows
 *          are the node's parameters, read and set through the tool
 *          (`CameraParameters`). nxsd runs one per link and reads the lines
 *          it prints. It exits 0 on SIGINT or SIGTERM,
 *          1 when the session or the frames port does not open or its
 *          stream ends, 2 for a command line it does not read.
 */

#include "nxs_ros2/CameraNode.h"

#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <algorithm>

#include "nxs_ros2/CameraParameters.h"
#include "nxs_ros2/LibnxsFrames.h"
#include "nxs_ros2/OwnerPort.h"

namespace nxs_ros2 {

namespace {

constexpr const char *DIAGNOSTICS_TOPIC = "/diagnostics";
constexpr int64_t NS_PER_S = 1000000000LL;
constexpr int EXIT_USAGE = 2;

volatile sig_atomic_t g_stopping = 0;

void on_signal(const int) {
    g_stopping = 1;
}

void stamp(builtin_interfaces::msg::Time &out, const int64_t realtime_ns) {
    out.sec = static_cast<int32_t>(realtime_ns / NS_PER_S);
    out.nanosec = static_cast<uint32_t>(realtime_ns % NS_PER_S);
}

/// The link's `image_raw` topic.
std::string image_topic(const NodeArgs &args) {
    return "/" + args.topic_base + "/" + args.port + "/" + args.link + "/image_raw";
}

/// The prefix of the image publisher's parameters: image_transport names them after its topic below the
/// node's namespace, dotted.
std::string image_parameters(const NodeArgs &args) {
    std::string parameters = image_topic(args).substr(1);
    std::replace(parameters.begin(), parameters.end(), '/', '.');

    return parameters;
}

} // namespace

CameraTopics::CameraTopics(const NodeArgs &args, Calibration calibration, const ClockI &clock,
                           const FollowedControls followed)
    : _args(args)
      , _calibration(std::move(calibration))
      , _clock(clock)
      , _followed(followed)
      , _namespace("/" + args.topic_base + "/" + args.port + "/" + args.link)
      , _frame_id(args.port + "_" + args.link + "_optical")
      , _node(std::make_shared<rclcpp::Node>(ros_node_name(args.port, args.link), options(args))) {
    // Reliable matches every subscriber; a best-effort publisher never reaches a reliable one.
    _images = image_transport::create_publisher(_node.get(), _namespace + "/image_raw");
    _infos = _node->create_publisher<sensor_msgs::msg::CameraInfo>(_namespace + "/camera_info", 10);
    _diagnostics = _node->create_publisher<diagnostic_msgs::msg::DiagnosticArray>(DIAGNOSTICS_TOPIC, 10);
    _image.header.frame_id = _frame_id;
    _image.is_bigendian = 0;
    _info.header.frame_id = _frame_id;
    _info.height = _calibration.height;
    _info.width = _calibration.width;
    _info.distortion_model = _calibration.distortion_model;
    _info.d = _calibration.d;
    std::copy(_calibration.k.begin(), _calibration.k.end(), _info.k.begin());
    std::copy(_calibration.r.begin(), _calibration.r.end(), _info.r.begin());
    std::copy(_calibration.p.begin(), _calibration.p.end(), _info.p.begin());
    nxs::cam::this_boot_id(_boot_id);
}

rclcpp::NodeOptions CameraTopics::options(const NodeArgs &args) {
    // An encoded copy is an encoder drawn into `ros2`: an image_transport plugin the host installs adds no topic.
    return rclcpp::NodeOptions().parameter_overrides(
        {rclcpp::Parameter(image_parameters(args) + ".enable_pub_plugins",
                           std::vector<std::string>{"image_transport/raw"})});
}

void CameraTopics::log(const std::string &line) {
    say(line);
}

bool CameraTopics::up() {
    return nxs::cam::link_up_now(_args.port.c_str(), _args.resource, _boot_id);
}

bool CameraTopics::pattern() {
    return nxs::cam::test_pattern_now(_args.port.c_str(), _args.link.c_str());
}

std::span<uint8_t> CameraTopics::buffer(const nxs_frame &frame) {
    // The size holds from frame to frame, so the buffer is allocated once.
    _image.data.resize(frame_bytes(frame));

    return _image.data;
}

int CameraTopics::publish(const int64_t stamp_realtime_ns, const nxs_frame &frame,
                          const std::span<const uint8_t> image) {
    _report.frame();
    // No transport is fed a frame nobody subscribes to.
    if (_images.getNumSubscribers() != 0) {
        // A frame the frames port's slot took is copied into the message here, and only here.
        if (image.data() != _image.data.data()) {
            _image.data.assign(image.begin(), image.end());
        }
        stamp(_image.header.stamp, stamp_realtime_ns);
        _image.height = frame.height;
        _image.width = frame.width;
        _image.encoding = nxs::cam::format_name(frame.format);
        _image.step = frame.pitch;
        _images.publish(_image);
    }
    stamp(_info.header.stamp, stamp_realtime_ns);
    _infos->publish(_info);

    return 0;
}

void CameraTopics::diagnose(const Health &period) {
    Health health = period;
    nxs_camera_events_report report = _followed.why;
    if (_followed.events != nullptr && nxs_camera_events_status(_followed.events, &report) != 0) {
        report = {};
    }
    char words[nxs::cam::CONTROLS_LEN]{};
    nxs::cam::controls_words(report, _followed.events != nullptr, words);
    health.controls = words;
    for (const std::string &line: _controls.changed(health.controls, _args.port)) {
        say(line);
    }
    diagnostic_msgs::msg::DiagnosticArray array;
    stamp(array.header.stamp, _clock.realtime_ns());
    diagnostic_msgs::msg::DiagnosticStatus status;
    const Status of = status_of(health);
    status.level = static_cast<uint8_t>(of.level);
    status.message = of.message;
    status.name = _namespace.substr(1);
    status.hardware_id = _args.port + "/" + _args.link;
    char fps[32];
    snprintf(fps, sizeof(fps), "%.2f", health.delivered_fps);
    diagnostic_msgs::msg::KeyValue delivered;
    delivered.key = "delivered_fps";
    delivered.value = fps;
    diagnostic_msgs::msg::KeyValue recoveries;
    recoveries.key = "recoveries";
    recoveries.value = std::to_string(health.recoveries);
    diagnostic_msgs::msg::KeyValue lost;
    lost.key = "lost";
    lost.value = std::to_string(health.lost);
    status.values = {delivered, recoveries, lost};
    if (!health.controls.empty()) {
        diagnostic_msgs::msg::KeyValue controls;
        controls.key = "controls";
        controls.value = health.controls;
        status.values.push_back(controls);
    }
    array.status = {status};
    _diagnostics->publish(array);
    // By hand no holder reads the report, and the node runs on all the same.
    (void) _report.due(_clock.monotonic_ns());
    if (_tick) {
        _tick();
    }
}

} // namespace nxs_ros2

int main(const int argc, char **const argv) {
    using namespace nxs_ros2;

    setvbuf(stdout, nullptr, _IOLBF, 0);
    NodeArgs args;
    if (std::string error; !parse_node_args(argc, argv, args, error)) {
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
    uint64_t camera_id = 0;
    uint64_t width = 0;
    uint64_t height = 0;
    const std::pair<const char *, uint64_t *> mode[] = {{"camera_id", &camera_id}, {"width", &width}, {"height", &height}};
    for (const auto &[key, value]: mode) {
        if (nxs::cam::whole_value(record.text, key, *value) != 0) {
            say(args.port + "/" + args.link + ": the capture record does not name the node's mode (" + key + ")");
            return 1;
        }
    }
    std::vector<std::string> notes;
    Calibration calibration = load_calibration(args.camera_info, static_cast<uint32_t>(width),
                                               static_cast<uint32_t>(height), notes);
    const StampLaw law = stamp_law(timing);

    rclcpp::init(1, argv, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    const SystemClock clock;
    // The camera follows the node's controls before the first frame: the first pass paints and heals the node.
    nxs_camera_events_report why{};
    nxs_camera_events *const events = nxs_camera_events_open(&record, &why);
    int rc = 1;
    {
        CameraTopics topics(args, std::move(calibration), clock, {.events = events, .why = why});
        LibnxsFrames frames;
        // `parse_node_args` takes an encoding only where a session format carries it.
        uint32_t format = NXS_FRAME_RGB8;
        (void) nxs::cam::format_of(args.encoding.c_str(), format);
        if (std::string error; !frames.open(args.frames, args.frames_data, record, format, error)) {
            say(std::string(SESSION_REFUSED) + " (" + error + ")");
            // The line names why; the holder takes the failure, and by hand nobody reads it.
            (void) topics.report().failed(-EIO);
        } else if (OwnerPort port(frames, topics, say); port.start(record, args.served.frames_fd) == 0) {
            // The session is open and its requests are out. Where the link's capture file names the port's
            // output restart, a first wait with no frame restarts the output under the session.
            std::optional<nxs::cam::FirstFrame> first = frames.first_frame(record);
            say(CAMERA_OPEN);
            // By hand no holder reads the report, and the node runs on all the same.
            (void) topics.report().opened(clock.monotonic_ns());
            for (const std::string &note: notes) {
                say(note);
            }
            if (law.note[0] != '\0') {
                say(law.note);
            }
            // The camera's rows as parameters: declared and followed on a thread of their own,
            // flushed at each diagnostics period, set through the tool.
            CameraParameters parameters(*topics.node(), args, say, [] { return g_stopping != 0; });
            parameters.start();
            topics.on_diagnose([&parameters] { parameters.tick(); });
            // The parameter services answer on a thread of their own; the frames come on this one.
            // The thread spins one bounded wait at a time and reads its stop before each, so a
            // signal that lands before its first wait ends it as one that lands inside does.
            rclcpp::executors::SingleThreadedExecutor executor;
            executor.add_node(topics.node());
            ServiceThread services = spin_services(executor);
            rc = run_frames(port.source(), law, port.sink(), clock, [] { return g_stopping != 0; },
                            first ? &*first : nullptr);
            topics.on_diagnose({});
            services.stop();
            port.stop();
        } else {
            // The port said why it did not start; the holder takes the failure, and by hand nobody reads it.
            (void) topics.report().failed(-EIO);
        }
    }
    nxs_camera_events_close(events);
    rclcpp::shutdown();

    return rc;
}
