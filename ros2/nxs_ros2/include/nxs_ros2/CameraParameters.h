// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <sys/types.h>

#include <atomic>
#include <functional>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <rclcpp/rclcpp.hpp>

#include "nxs_ros2/OwnerArgs.h"
#include "nxs_ros2/ParameterLaws.h"

namespace nxs_ros2 {

/**
 * @brief   The tool run as a child of the node: a session of its own, no
 *          terminal, stdin from `/dev/null`, every descriptor past stderr
 *          closed, the node's user and environment.
 *
 * @details A run's output and errors come back through a pipe. A detached
 *          run writes them to a file under the state store, so the node's
 *          end does not end it. A child the node stopped waiting for runs
 *          on, and `reap` collects it once it ends.
 */
class SystemTool final : public ToolI {
public:
    /**
     * @param   say       Says one line on the node's output.
     * @param   log_name  The detached run's file under the state store's `sets` directory, `cam1-A.log`.
     */
    SystemTool(std::function<void(const std::string &)> say, std::string log_name);

    int run(const std::vector<std::string> &argv, int64_t bound_ns, const std::function<bool()> &stop,
            ToolRun &out) override;

    int run_detached(const std::vector<std::string> &argv, int64_t bound_ns, const std::function<bool()> &stop,
                     ToolRun &out) override;

    /// Collect the children the node stopped waiting for that have ended.
    void reap();

private:
    /// A child the node stopped waiting for, and its output's pipe, -1 for a file.
    struct Left {
        pid_t pid;
        int fd;
    };

    static int start(const std::vector<std::string> &argv, int output_fd, pid_t &pid);
    static int wait(pid_t pid, int64_t bound_ns, const std::function<bool()> &stop, int read_fd,
                    std::string &output, int &status);
    int open_log(std::string &path) const;
    void leave(pid_t pid, int fd);

    std::function<void(const std::string &)> _say;
    std::string _log_name;
    std::mutex _mutex;
    std::vector<Left> _left;
};

/**
 * @brief   The capture node's controls on its subdevice node: found by
 *          name, their events subscribed, their values read with a control
 *          get.
 */
class SubdevControls final : public ControlSourceI {
public:
    SubdevControls() = default;
    ~SubdevControls() override;

    SubdevControls(const SubdevControls &) = delete;
    SubdevControls &operator=(const SubdevControls &) = delete;

    /**
     * @brief   Open the node, the one opened before closed.
     * @param   path  The node, `/dev/v4l-subdev3`.
     * @return  0, or the open's negative errno.
     */
    int open(const std::string &path);

    void close();

    int find(const std::string &key, uint32_t &id) override;

    int subscribe(uint32_t id) override;

    int get(uint32_t id, ControlState &out) override;

    /**
     * @brief   Take one pending control event without waiting.
     * @param   id      Receives the control.
     * @param   state   Receives its value and range.
     * @param   ranged  Receives whether the range moved.
     * @return  0, `-ENOENT` where none is pending, or the node's negative errno.
     */
    int take(uint32_t &id, ControlState &state, bool &ranged);

    /// The node's descriptor, -1 while none is open; it reads `POLLPRI` while an event is pending.
    [[nodiscard]] int fd() const {
        return _fd;
    }

private:
    int _fd{-1};
    /// Each control found, by id: whether its value is 64 bits wide.
    std::map<uint32_t, bool> _wide;
};

/**
 * @brief   A link's camera rows as the camera node's ROS 2 parameters.
 *
 * @details A thread of its own runs `nxs describe <port>/<link> --json`
 *          once at the start and declares one parameter per row of its
 *          `report.rows`. It follows the controls the rows stand on by
 *          their events on the capture record's `subdev`, and reads on the
 *          tick each control whose subscription the node refused. It runs
 *          describe again when the tool rewrites the link's capture record
 *          with other text. `tick` asks the thread for one flush: the rows
 *          that moved are set once, so the frame loop that calls it never
 *          waits on rclcpp's parameter lock, which a set holds while the
 *          tool runs. A set of a declared row runs the tool (`RowSetter`)
 *          and answers its lines.
 */
class CameraParameters {
public:
    /**
     * @param   node  The camera node; it outlives this.
     * @param   args  The node's command line: the link and the tool's command.
     * @param   say   Says one line on the node's output.
     * @param   stop  Whether a signal asked the node to end.
     */
    CameraParameters(rclcpp::Node &node, const NodeArgs &args, std::function<void(const std::string &)> say,
                     std::function<bool()> stop);
    ~CameraParameters();

    CameraParameters(const CameraParameters &) = delete;
    CameraParameters &operator=(const CameraParameters &) = delete;

    /// Start the thread: the describe, the declarations, then the events.
    void start();

    /// Ask the thread for one flush of what moved; called once a second from the frame loop, it never blocks.
    void tick();

private:
    void run();
    void watch_record();
    [[nodiscard]] bool record_written();
    void follow_record(bool first);
    void read_events();
    void flush();
    void declare(const std::vector<Row> &rows);
    void declare_row(const Row &row);
    void say(const std::string &line) const;
    [[nodiscard]] bool stopping() const;
    rcl_interfaces::msg::SetParametersResult on_set(const std::vector<rclcpp::Parameter> &parameters);

    rclcpp::Node &_node;
    SetTarget _target;
    std::function<void(const std::string &)> _say;
    std::function<bool()> _stop;
    SystemTool _tool;
    RowSetter _setter;
    RowMirror _mirror;
    /// The node's controls and their follower, the thread's alone: the tick wakes the thread to read them.
    SubdevControls _controls;
    ControlFollower _follower;
    /// The rows declared now, by name, as they were declared.
    std::map<std::string, Row> _declared;
    std::string _record_text;
    rclcpp::node_interfaces::OnSetParametersCallbackHandle::SharedPtr _on_set;
    int _wake[2]{-1, -1};
    int _inotify{-1};
    std::atomic<bool> _ticked{false};
    std::atomic<bool> _ending{false};
    std::thread _thread;
};

} // namespace nxs_ros2
