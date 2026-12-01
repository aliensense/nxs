// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

/**
 * @file
 * @brief   The encoded node, `encoded_node <node> <output> --link
 *          <port>/<link>`: an encoded frames output attached as a copy
 *          seat through libnxs, each frame published whole beside the
 *          camera link's topics, JPEG as `sensor_msgs/CompressedImage` on
 *          `image_raw/compressed` and H.264 as
 *          `foxglove_msgs/CompressedVideo` on `image_raw/h264`.
 *
 * @details A frame is stamped at the stamp the camera node published the
 *          camera frame it encodes at, which the frame names, and is
 *          published only while a subscriber takes its topic. Each line the
 *          node says begins with `<node>/<output>: `. While nobody serves the
 *          output it waits for it, since its encoder starts beside it. It
 *          exits 0 on SIGINT or SIGTERM, 1 when the attach is refused or the
 *          session ends, 2 for a command line it does not read.
 */

#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>

#include <chrono>
#include <thread>

#if NXS_ROS2_H264
#include <foxglove_msgs/msg/compressed_video.hpp>
#endif
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>

#include <frames_port/FramesReport.h>

#include "nxs_ros2/EncodedLaws.h"

namespace nxs_ros2 {

namespace {

constexpr int EXIT_USAGE = 2;
/// The messages each topic keeps for a slow subscriber.
constexpr size_t QUEUE_DEPTH = 8;

volatile sig_atomic_t g_stopping = 0;

void on_signal(const int) {
    g_stopping = 1;
}

/// The refusal line of the calling thread's last attach or of its session's end, empty where it names none.
std::string last_refusal() {
    nxs_refusal why{};
    nxs_frames_last_refusal(&why);

    return why.reason;
}

/**
 * @brief   An attached copy seat through libnxs, closed with its holder.
 * @details Each frame it hands counts in the report to the node's holder,
 *          and each wait reports the count once a period.
 */
class AttachedSession final : public EncodedSourceI {
public:
    AttachedSession(nxs_frames *const session, nxs::owner::FramesReport &report, const ClockI &clock)
        : _session(session)
          , _report(report)
          , _clock(clock) {
    }

    ~AttachedSession() override {
        nxs_frames_close(_session);
    }

    AttachedSession(const AttachedSession &) = delete;
    AttachedSession &operator=(const AttachedSession &) = delete;

    int next(const uint64_t timeout_ns, nxs_frame &out) override {
        const int rc = nxs_frames_next(_session, timeout_ns, &out);
        if (rc == 0) {
            _report.frame();
        }
        // By hand no holder reads the report, and the node runs on all the same.
        (void) _report.due(_clock.monotonic_ns());

        return rc;
    }

    int bytes(const nxs_frame &frame, size_t &out) override {
        return nxs_frame_bytes(_session, &frame, &out);
    }

    int origin(const nxs_frame &frame, int64_t &realtime_ns, uint64_t &number) override {
        return nxs_frame_origin_of(_session, &frame, &realtime_ns, &number);
    }

    int copy(const nxs_frame &frame, const std::span<uint8_t> dst) override {
        return nxs_frame_copy(_session, &frame, dst.data(), dst.size());
    }

    int release(const nxs_frame &frame) override {
        return nxs_frame_release(_session, &frame);
    }

    std::string refusal() override {
        return last_refusal();
    }

private:
    nxs_frames *_session;
    nxs::owner::FramesReport &_report;
    const ClockI &_clock;
};

/**
 * @brief   The encoded streams' topics below the camera link's `image_raw`,
 *          each advertised at its stream's first frame.
 *
 * @details A frame's image lands in its message's own buffer, so the
 *          publish copies nothing more.
 */
class EncodedTopics final : public EncodedSinkI {
public:
    /**
     * @brief   No topic advertised yet.
     * @param   args  The output and the camera link.
     * @param   node  The node the topics belong to.
     */
    EncodedTopics(const EncodedArgs &args, rclcpp::Node &node)
        : _name(args.node + "/" + args.output)
          , _base("/" + args.topic_base + "/" + args.port + "/" + args.link + "/image_raw")
          , _node(node) {
        const std::string frame_id = args.port + "_" + args.link + "_optical";
        _jpeg_message.header.frame_id = frame_id;
#if NXS_ROS2_H264
        _h264_message.frame_id = frame_id;
#endif
    }

    void log(const std::string &line) override {
        say(_name + ": " + line);
    }

    int stream(const EncodedTopic &topic, const nxs_frame &frame) override {
        const std::string name = _base + "/" + topic.copy;
        if (topic.format == NXS_FRAME_MJPEG) {
            if (!_jpeg) {
                _jpeg = _node.create_publisher<sensor_msgs::msg::CompressedImage>(name, QUEUE_DEPTH);
            }
            _jpeg_message.format = topic.message_format;
        } else if (!advertise_h264(name, topic)) {
            return -ENOTSUP;
        }
        _format = topic.format;
        log(std::to_string(frame.width) + "x" + std::to_string(frame.height) + " frames on " + name);

        return 0;
    }

    bool taken() override {
#if NXS_ROS2_H264
        if (_format == NXS_FRAME_H264) {
            return _h264->get_subscription_count() != 0;
        }
#endif
        return _jpeg->get_subscription_count() != 0;
    }

    std::span<uint8_t> buffer(const size_t bytes) override {
        std::vector<uint8_t> &data = message_data();
        data.resize(bytes);

        return data;
    }

    int publish(const int64_t stamp_realtime_ns, const std::span<const uint8_t> image) override {
        // The image lies in the message's buffer already: `buffer` handed it, sized to the image.
        static_cast<void>(image);
        const builtin_interfaces::msg::Time stamp = rclcpp::Time(stamp_realtime_ns, RCL_SYSTEM_TIME);
#if NXS_ROS2_H264
        if (_format == NXS_FRAME_H264) {
            _h264_message.timestamp = stamp;
            _h264->publish(_h264_message);
            return 0;
        }
#endif
        _jpeg_message.header.stamp = stamp;
        _jpeg->publish(_jpeg_message);

        return 0;
    }

private:
    /**
     * @brief   Advertise the H.264 topic, where the build carries Foxglove's video message.
     * @return  false, said, where it does not.
     */
    bool advertise_h264(const std::string &name, const EncodedTopic &topic) {
#if NXS_ROS2_H264
        if (!_h264) {
            _h264 = _node.create_publisher<foxglove_msgs::msg::CompressedVideo>(name, QUEUE_DEPTH);
        }
        _h264_message.format = topic.message_format;

        return true;
#else
        static_cast<void>(topic);
        log("the package is built without foxglove_msgs, so " + name + " is not published: nxs install ros2");

        return false;
#endif
    }

    /// The buffer of the message the current stream's frames land in.
    std::vector<uint8_t> &message_data() {
#if NXS_ROS2_H264
        if (_format == NXS_FRAME_H264) {
            return _h264_message.data;
        }
#endif
        return _jpeg_message.data;
    }

    std::string _name;
    std::string _base;
    rclcpp::Node &_node;
    uint32_t _format{NXS_FRAME_MJPEG};
    rclcpp::Publisher<sensor_msgs::msg::CompressedImage>::SharedPtr _jpeg;
    sensor_msgs::msg::CompressedImage _jpeg_message;
#if NXS_ROS2_H264
    rclcpp::Publisher<foxglove_msgs::msg::CompressedVideo>::SharedPtr _h264;
    foxglove_msgs::msg::CompressedVideo _h264_message;
#endif
};

/// The output's attach as a copy seat into `session`, waiting while nobody serves it: 0, or 1 with its line said
/// and its errno reported to the holder.
int attach(const EncodedArgs &args, const std::string &name, nxs_frames *&session, nxs::owner::FramesReport &report) {
    bool waiting = false;
    const int err = attach_served(
        [&] {
            int rc = 0;
            session = nxs_frames_attach(args.node.c_str(), args.output.c_str(), NXS_FRAMES_COPIES, &rc);
            if (session == nullptr && rc == ENOENT && !waiting) {
                say(name + ": nobody serves the output yet: it waits for it");
                waiting = true;
            }

            return session != nullptr ? 0 : rc;
        },
        [] { return g_stopping != 0; },
        [] { std::this_thread::sleep_for(std::chrono::milliseconds(ATTACH_RETRY_MS)); });
    if (err == 0 || err == ECANCELED) {
        return 0;
    }
    const std::string why = last_refusal();
    say(name + ": " + strerror(err) + (why.empty() ? "" : " (" + why + ")"));
    // By hand no holder reads the report.
    (void) report.failed(static_cast<int16_t>(-err));

    return 1;
}

} // namespace

} // namespace nxs_ros2

int main(const int argc, char **const argv) {
    using namespace nxs_ros2;

    setvbuf(stdout, nullptr, _IOLBF, 0);
    EncodedArgs args;
    if (std::string error; !parse_encoded_args(argc, argv, args, error)) {
        fprintf(stderr, "%s\n", error.c_str());
        return EXIT_USAGE;
    }
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    const std::string name = args.node + "/" + args.output;
    nxs_frames *session = nullptr;
    nxs::owner::FramesReport report;
    if (const int refused = attach(args, name, session, report); session == nullptr) {
        return refused;
    }
    const SystemClock clock;
    // By hand no holder reads the report, and the node runs on all the same.
    (void) report.opened(clock.monotonic_ns());

    rclcpp::init(1, argv, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
    int rc = 1;
    {
        AttachedSession attached(session, report, clock);
        const auto node = std::make_shared<rclcpp::Node>(ros_node_name(args.node, args.output));
        EncodedTopics topics(args, *node);
        rc = run_encoded(attached, topics, clock, [] { return g_stopping != 0; });
    }
    rclcpp::shutdown();

    return rc;
}
