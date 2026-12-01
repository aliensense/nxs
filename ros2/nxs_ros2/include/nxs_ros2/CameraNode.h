// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <functional>
#include <memory>
#include <string>

#include <diagnostic_msgs/msg/diagnostic_array.hpp>
#include <image_transport/image_transport.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/camera_info.hpp>
#include <sensor_msgs/msg/image.hpp>

#include <frames_port/FramesReport.h>

#include "nxs_ros2/CameraInfo.h"
#include "nxs_ros2/OwnerArgs.h"

namespace nxs_ros2 {

/// The taker of the node's control events (`nxs_camera_events_open`), NULL with its open's report where none opened.
struct FollowedControls {
    nxs_camera_events *events;
    nxs_camera_events_report why;
};

/**
 * @brief   One link's camera topics: `image_raw` through image_transport,
 *          `camera_info`, and the link's health on `/diagnostics`.
 *
 * @details image_transport loads the raw transport alone: an encoded copy of
 *          the link is an encoder drawn into `ros2`, published by the
 *          encoded node. A frame's image lands in the image message's own
 *          buffer, and no transport is fed while nobody subscribes. Whether
 *          the link is up is read from this boot's port Context at each frame.
 */
class CameraTopics final : public CameraSinkI {
public:
    /**
     * @brief   Advertise the link's topics.
     * @param   args         The link and its topics' base.
     * @param   calibration  The link's calibration.
     * @param   clock        The clocks the diagnostics are stamped on.
     * @param   followed     The taker of the node's control events, whose status rides the diagnostics.
     */
    CameraTopics(const NodeArgs &args, Calibration calibration, const ClockI &clock, FollowedControls followed);

    void log(const std::string &line) override;

    bool up() override;

    bool pattern() override;

    std::span<uint8_t> buffer(const nxs_frame &frame) override;

    int publish(int64_t stamp_realtime_ns, const nxs_frame &frame, std::span<const uint8_t> image) override;

    void diagnose(const Health &period) override;

    /// Run `tick` at each diagnostics period, after the health is published; empty for nothing.
    void on_diagnose(std::function<void()> tick) {
        _tick = std::move(tick);
    }

    /// The node, which an executor spins for its parameter services.
    [[nodiscard]] const rclcpp::Node::SharedPtr &node() const {
        return _node;
    }

    /// The report to the node's holder: each published frame counts, and the count goes out at each period.
    nxs::owner::FramesReport &report() {
        return _report;
    }

private:
    static rclcpp::NodeOptions options(const NodeArgs &args);

    NodeArgs _args;
    Calibration _calibration;
    const ClockI &_clock;
    FollowedControls _followed;
    ControlsLine _controls;
    std::string _namespace;
    std::string _frame_id;
    rclcpp::Node::SharedPtr _node;
    image_transport::Publisher _images;
    rclcpp::Publisher<sensor_msgs::msg::CameraInfo>::SharedPtr _infos;
    rclcpp::Publisher<diagnostic_msgs::msg::DiagnosticArray>::SharedPtr _diagnostics;
    sensor_msgs::msg::Image _image;
    sensor_msgs::msg::CameraInfo _info;
    std::function<void()> _tick;
    nxs::owner::FramesReport _report;
    /// This boot's id as the port Context's head carries it; zeros where the kernel names none.
    uint8_t _boot_id[nxs::cam::BOOT_ID_LEN]{};
};

} // namespace nxs_ros2
