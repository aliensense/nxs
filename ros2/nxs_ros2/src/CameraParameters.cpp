// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/CameraParameters.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <linux/videodev2.h>

#include <algorithm>

#include <redbrain/nxs/nxs.h>

namespace nxs_ros2 {

namespace {

constexpr int64_t NS_PER_S = 1000000000LL;
/// One slice of a bounded wait on a child: the stop and the bound are read between slices.
constexpr int WAIT_SLICE_MS = 100;
/// The descriptors a child closes past stderr where the kernel has no `close_range`.
constexpr int CLOSE_MOST = 65536;
/// The exit of a child whose exec failed, as a shell names a command it cannot run.
constexpr int EXEC_FAILED = 127;

/// Set while this thread's own declarations and mirrored values pass the set callback.
thread_local bool t_mirroring = false;

int64_t monotonic_ns() {
    timespec ts{};
    clock_gettime(CLOCK_MONOTONIC, &ts);

    return static_cast<int64_t>(ts.tv_sec) * NS_PER_S + ts.tv_nsec;
}

/// `argv[0]` as a path the child execs: a bare name is found on `PATH` before the fork.
std::string resolved(const std::string &command) {
    if (command.find('/') != std::string::npos) {
        return command;
    }
    const char *const path = getenv("PATH");
    const std::string dirs = path != nullptr ? path : "/usr/local/bin:/usr/bin:/bin";
    for (size_t at = 0; at <= dirs.size();) {
        const size_t end = std::min(dirs.find(':', at), dirs.size());
        const std::string candidate = (end > at ? dirs.substr(at, end - at) : ".") + "/" + command;
        if (access(candidate.c_str(), X_OK) == 0) {
            return candidate;
        }
        at = end + 1;
    }

    return command;
}

/// The JSON document in a child's lines: from the first `{` to the last `}`, past a warning the tool printed.
std::string document_of(const std::vector<std::string> &lines) {
    std::string text;
    for (const std::string &line: lines) {
        text += line;
        text += '\n';
    }
    const size_t first = text.find('{');
    const size_t last = text.rfind('}');
    if (first == std::string::npos || last == std::string::npos || last < first) {
        return "";
    }

    return text.substr(first, last - first + 1);
}

rclcpp::ParameterValue parameter_value(const RowValue &value) {
    if (const auto *const whole = std::get_if<int64_t>(&value)) {
        return rclcpp::ParameterValue(*whole);
    }
    if (const auto *const number = std::get_if<double>(&value)) {
        return rclcpp::ParameterValue(*number);
    }
    if (const auto *const on = std::get_if<bool>(&value)) {
        return rclcpp::ParameterValue(*on);
    }
    if (const auto *const text = std::get_if<std::string>(&value)) {
        return rclcpp::ParameterValue(*text);
    }

    return rclcpp::ParameterValue();
}

RowValue row_value(const rclcpp::Parameter &parameter) {
    switch (parameter.get_type()) {
    case rclcpp::ParameterType::PARAMETER_INTEGER: return parameter.as_int();
    case rclcpp::ParameterType::PARAMETER_DOUBLE: return parameter.as_double();
    case rclcpp::ParameterType::PARAMETER_BOOL: return parameter.as_bool();
    case rclcpp::ParameterType::PARAMETER_STRING: return parameter.as_string();
    default: return {};
    }
}

uint8_t parameter_type(const RowType type) {
    switch (type) {
    case RowType::INTEGER: return rcl_interfaces::msg::ParameterType::PARAMETER_INTEGER;
    case RowType::DOUBLE: return rcl_interfaces::msg::ParameterType::PARAMETER_DOUBLE;
    case RowType::BOOL: return rcl_interfaces::msg::ParameterType::PARAMETER_BOOL;
    case RowType::STRING: return rcl_interfaces::msg::ParameterType::PARAMETER_STRING;
    }

    return rcl_interfaces::msg::ParameterType::PARAMETER_NOT_SET;
}

/**
 * @brief   A row's descriptor: its type, its one line, its range, and
 *          read-only for a row no run sets.
 * @details A writable row takes dynamic typing: rclcpp undeclares no
 *          statically typed parameter, and a row whose range moves is
 *          declared again. A set in another type commits in that type, and
 *          the next tick publishes the row's own (`RowMirror::took`). A
 *          range carries no step, so a value the camera
 *          holds off the step still reaches the parameter.
 */
rcl_interfaces::msg::ParameterDescriptor descriptor_of(const Row &row) {
    rcl_interfaces::msg::ParameterDescriptor descriptor;
    descriptor.name = row.name;
    descriptor.type = parameter_type(row.type);
    descriptor.description = row_description(row);
    descriptor.read_only = row.read_only;
    descriptor.dynamic_typing = !row.read_only;
    if (declares_range(row)) {
        if (row.type == RowType::INTEGER) {
            rcl_interfaces::msg::IntegerRange range;
            range.from_value = static_cast<int64_t>(llround(*row.minimum));
            range.to_value = static_cast<int64_t>(llround(*row.maximum));
            range.step = 0;
            descriptor.integer_range.push_back(range);
        } else if (row.type == RowType::DOUBLE) {
            rcl_interfaces::msg::FloatingPointRange range;
            range.from_value = *row.minimum;
            range.to_value = *row.maximum;
            range.step = 0.0;
            descriptor.floating_point_range.push_back(range);
        }
    }
    if (row.type == RowType::STRING && !row.values.empty()) {
        std::string names = "one of: " + row.values[0];
        for (size_t i = 1; i < row.values.size(); i++) {
            names += ", " + row.values[i];
        }
        descriptor.additional_constraints = names;
    }

    return descriptor;
}

/// Whether two declarations of a row are one: a describe that moved nothing declares nothing.
bool same_declaration(const Row &a, const Row &b) {
    return a.type == b.type && a.read_only == b.read_only && a.minimum == b.minimum && a.maximum == b.maximum
           && a.values == b.values && a.value == b.value && row_description(a) == row_description(b);
}

} // namespace

SystemTool::SystemTool(std::function<void(const std::string &)> say, std::string log_name)
    : _say(std::move(say))
      , _log_name(std::move(log_name)) {
}

int SystemTool::start(const std::vector<std::string> &argv, const int output_fd, pid_t &pid) {
    // Everything the child touches is made before the fork: between the fork
    // and the exec a child of a threaded process may call only what a signal
    // handler may.
    const std::string path = resolved(argv[0]);
    std::vector<char *> args;
    for (const std::string &arg: argv) {
        args.push_back(const_cast<char *>(arg.c_str()));
    }
    args.push_back(nullptr);
    rlimit limit{};
    const int most = getrlimit(RLIMIT_NOFILE, &limit) == 0 && limit.rlim_cur < static_cast<rlim_t>(CLOSE_MOST)
                         ? static_cast<int>(limit.rlim_cur)
                         : CLOSE_MOST;
    const int null_fd = ::open("/dev/null", O_RDONLY | O_CLOEXEC);
    if (null_fd < 0) {
        return -errno;
    }
    sigset_t none;
    sigemptyset(&none);
    pid = fork();
    if (pid < 0) {
        const int rc = -errno;
        ::close(null_fd);
        return rc;
    }
    if (pid == 0) {
        // A session of its own: no terminal for a prompt, and the starter's signal to the node reaches no child.
        setsid();
        sigprocmask(SIG_SETMASK, &none, nullptr);
        dup2(null_fd, STDIN_FILENO);
        dup2(output_fd, STDOUT_FILENO);
        dup2(output_fd, STDERR_FILENO);
        // The node's frames socket, its slots and its subdevice stay the node's.
#ifdef SYS_close_range
        if (syscall(SYS_close_range, 3U, ~0U, 0U) != 0)
#endif
        {
            for (int fd = 3; fd < most; fd++) {
                ::close(fd);
            }
        }
        execv(path.c_str(), args.data());
        _exit(EXEC_FAILED);
    }
    ::close(null_fd);

    return 0;
}

int SystemTool::wait(const pid_t pid, const int64_t bound_ns, const std::function<bool()> &stop, const int read_fd,
                     std::string &output, int &status) {
    const int64_t deadline = monotonic_ns() + bound_ns;
    // The pipe until its end: a child that closed its output and runs on is waited for by the slice alone.
    int open_fd = read_fd;
    while (true) {
        if (open_fd >= 0) {
            pollfd ready{.fd = open_fd, .events = POLLIN, .revents = 0};
            if (poll(&ready, 1, WAIT_SLICE_MS) > 0) {
                char chunk[4096];
                const ssize_t n = read(open_fd, chunk, sizeof(chunk));
                if (n > 0) {
                    output.append(chunk, static_cast<size_t>(n));
                } else if (n == 0) {
                    open_fd = -1;
                }
            }
        } else {
            poll(nullptr, 0, WAIT_SLICE_MS);
        }
        int raw = 0;
        if (const pid_t ended = waitpid(pid, &raw, WNOHANG); ended == pid) {
            // What the child wrote before its end is in the pipe still.
            if (read_fd >= 0) {
                char chunk[4096];
                ssize_t n = 0;
                while ((n = read(read_fd, chunk, sizeof(chunk))) > 0) {
                    output.append(chunk, static_cast<size_t>(n));
                }
            }
            status = WIFEXITED(raw) ? WEXITSTATUS(raw) : 128 + (WIFSIGNALED(raw) ? WTERMSIG(raw) : 0);
            return 0;
        }
        if (stop && stop()) {
            return -ECANCELED;
        }
        if (monotonic_ns() >= deadline) {
            return -ETIMEDOUT;
        }
    }
}

int SystemTool::run(const std::vector<std::string> &argv, const int64_t bound_ns, const std::function<bool()> &stop,
                    ToolRun &out) {
    int pipe_fds[2] = {-1, -1};
    if (const int piped = tool_pipe(pipe_fds); piped != 0) {
        return piped;
    }
    pid_t pid = 0;
    const int started = start(argv, pipe_fds[1], pid);
    ::close(pipe_fds[1]);
    if (started != 0) {
        ::close(pipe_fds[0]);
        return started;
    }
    std::string output;
    int status = 0;
    const int rc = wait(pid, bound_ns, stop, pipe_fds[0], output, status);
    if (rc != 0) {
        // The child runs on: its pipe stays open, so a line it prints later does not end it.
        leave(pid, pipe_fds[0]);
        return rc;
    }
    ::close(pipe_fds[0]);
    if (status == EXEC_FAILED && output.empty()) {
        return -ENOENT;
    }
    out = {.status = status, .lines = tool_lines(output)};

    return 0;
}

int SystemTool::open_log(std::string &path) const {
    const char *const xdg = getenv("XDG_STATE_HOME");
    const char *const home = getenv("HOME");
    int last = -ENOENT;
    for (const std::string &dir: capture_dirs(xdg != nullptr ? xdg : "", home != nullptr ? home : "")) {
        const std::string sets = dir.substr(0, dir.rfind('/')) + "/sets";
        if (mkdir(sets.c_str(), 0755) != 0 && errno != EEXIST) {
            last = -errno;
            continue;
        }
        path = sets + "/" + _log_name;
        const int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
        if (fd >= 0) {
            return fd;
        }
        last = -errno;
    }

    return last;
}

int SystemTool::run_detached(const std::vector<std::string> &argv, const int64_t bound_ns,
                             const std::function<bool()> &stop, ToolRun &out) {
    std::string path;
    const int log_fd = open_log(path);
    if (log_fd < 0) {
        return log_fd;
    }
    pid_t pid = 0;
    const int started = start(argv, log_fd, pid);
    ::close(log_fd);
    if (started != 0) {
        return started;
    }
    _say("parameters: " + argv[1] + " " + argv[2] + " " + argv[3] + " runs detached, its lines in " + path);
    std::string unused;
    int status = 0;
    if (const int rc = wait(pid, bound_ns, stop, -1, unused, status); rc != 0) {
        leave(pid, -1);
        return rc;
    }
    std::string output;
    if (FILE *const fh = fopen(path.c_str(), "r"); fh != nullptr) {
        char chunk[4096];
        size_t n = 0;
        while ((n = fread(chunk, 1, sizeof(chunk), fh)) > 0) {
            output.append(chunk, n);
        }
        fclose(fh);
    }
    out = {.status = status, .lines = tool_lines(output)};

    return 0;
}

void SystemTool::leave(const pid_t pid, const int fd) {
    const std::lock_guard<std::mutex> lock(_mutex);
    _left.push_back({.pid = pid, .fd = fd});
}

void SystemTool::reap() {
    const std::lock_guard<std::mutex> lock(_mutex);
    for (auto it = _left.begin(); it != _left.end();) {
        if (it->fd >= 0) {
            // Keep the pipe drained, so the child never blocks on a full one.
            char chunk[4096];
            while (read(it->fd, chunk, sizeof(chunk)) > 0) {
            }
        }
        int raw = 0;
        if (waitpid(it->pid, &raw, WNOHANG) == it->pid) {
            if (it->fd >= 0) {
                ::close(it->fd);
            }
            it = _left.erase(it);
        } else {
            ++it;
        }
    }
}

SubdevControls::~SubdevControls() {
    close();
}

int SubdevControls::open(const std::string &path) {
    close();
    _fd = ::open(path.c_str(), O_RDWR | O_NONBLOCK | O_CLOEXEC);

    return _fd >= 0 ? 0 : -errno;
}

void SubdevControls::close() {
    if (_fd >= 0) {
        ::close(_fd);
        _fd = -1;
    }
    _wide.clear();
}

int SubdevControls::find(const std::string &key, uint32_t &id) {
    v4l2_query_ext_ctrl query{};
    query.id = V4L2_CTRL_FLAG_NEXT_CTRL | V4L2_CTRL_FLAG_NEXT_COMPOUND;
    while (_fd >= 0 && ioctl(_fd, VIDIOC_QUERY_EXT_CTRL, &query) == 0) {
        if (control_key(query.name) == key) {
            id = query.id;
            _wide[id] = query.type == V4L2_CTRL_TYPE_INTEGER64;
            return 0;
        }
        query.id |= V4L2_CTRL_FLAG_NEXT_CTRL | V4L2_CTRL_FLAG_NEXT_COMPOUND;
    }

    return -ENOENT;
}

int SubdevControls::subscribe(const uint32_t id) {
    v4l2_event_subscription subscription{};
    subscription.type = V4L2_EVENT_CTRL;
    subscription.id = id;
    // The first event carries the value in effect, so the row starts from the node's control.
    subscription.flags = V4L2_EVENT_SUB_FL_SEND_INITIAL;

    return ioctl(_fd, VIDIOC_SUBSCRIBE_EVENT, &subscription) == 0 ? 0 : -errno;
}

int SubdevControls::get(const uint32_t id, ControlState &out) {
    v4l2_query_ext_ctrl query{};
    query.id = id;
    if (ioctl(_fd, VIDIOC_QUERY_EXT_CTRL, &query) != 0) {
        return -errno;
    }
    v4l2_ext_control control{};
    control.id = id;
    v4l2_ext_controls controls{};
    controls.which = V4L2_CTRL_WHICH_CUR_VAL;
    controls.count = 1;
    controls.controls = &control;
    if (ioctl(_fd, VIDIOC_G_EXT_CTRLS, &controls) != 0) {
        return -errno;
    }
    out = {.value = _wide[id] ? control.value64 : control.value,
           .minimum = query.minimum,
           .maximum = query.maximum,
           .step = query.step};

    return 0;
}

int SubdevControls::take(uint32_t &id, ControlState &state, bool &ranged) {
    v4l2_event event{};
    if (ioctl(_fd, VIDIOC_DQEVENT, &event) != 0) {
        return -errno;
    }
    if (event.type != V4L2_EVENT_CTRL) {
        return take(id, state, ranged);
    }
    const v4l2_event_ctrl &control = event.u.ctrl;
    id = event.id;
    state = {.value = control.type == V4L2_CTRL_TYPE_INTEGER64 ? control.value64 : control.value,
             .minimum = control.minimum,
             .maximum = control.maximum,
             .step = static_cast<uint64_t>(control.step)};
    ranged = (control.changes & V4L2_EVENT_CTRL_CH_RANGE) != 0;

    return 0;
}

CameraParameters::CameraParameters(rclcpp::Node &node, const NodeArgs &args,
                                   std::function<void(const std::string &)> say, std::function<bool()> stop)
    : _node(node)
      , _target({.tool = args.set_command, .port = args.port, .link = args.link})
      , _say(std::move(say))
      , _stop(std::move(stop))
      , _tool(_say, record_name(args.port, args.link) + ".log")
      , _setter(_tool, _target, SET_BOUND_NS)
      , _follower(_controls, _mirror) {
}

CameraParameters::~CameraParameters() {
    _ending = true;
    if (_wake[1] >= 0) {
        const char byte = 's';
        (void) !write(_wake[1], &byte, 1);
    }
    if (_thread.joinable()) {
        _thread.join();
    }
    if (_on_set) {
        _node.remove_on_set_parameters_callback(_on_set.get());
    }
    for (const int fd: {_wake[0], _wake[1], _inotify}) {
        if (fd >= 0) {
            ::close(fd);
        }
    }
}

void CameraParameters::start() {
    if (pipe2(_wake, O_CLOEXEC | O_NONBLOCK) != 0) {
        say("parameters: no wake pipe (" + std::string(strerror(errno)) + "); the node declares no row");
        return;
    }
    _on_set = _node.add_on_set_parameters_callback(
        [this](const std::vector<rclcpp::Parameter> &parameters) { return on_set(parameters); });
    _thread = std::thread([this] { run(); });
}

void CameraParameters::tick() {
    if (_wake[1] < 0) {
        return;
    }
    _ticked = true;
    const char byte = 't';
    // A full pipe holds a wake already.
    (void) !write(_wake[1], &byte, 1);
}

void CameraParameters::say(const std::string &line) const {
    // No `<port>/<link>: ` head: nxsd reads such a line before the open as the node's own failure.
    _say(line);
}

bool CameraParameters::stopping() const {
    return _ending || _stop();
}

void CameraParameters::run() {
    watch_record();
    follow_record(true);
    while (!_ending) {
        // A subdevice without events answers the wait with POLLERR at once: it is waited on only while a
        // control's subscription took, and the tick reads it otherwise.
        const int events_fd = _follower.subscribed() > 0 ? _controls.fd() : -1;
        pollfd fds[3] = {{.fd = _wake[0], .events = POLLIN, .revents = 0},
                         {.fd = _inotify, .events = POLLIN, .revents = 0},
                         {.fd = events_fd, .events = POLLPRI, .revents = 0}};
        // No period: the thread sleeps until an event, a record write or the tick.
        if (poll(fds, 3, -1) < 0 && errno != EINTR) {
            say("parameters: the event wait failed (" + std::string(strerror(errno)) + "); values follow no more");
            return;
        }
        if (_ending) {
            return;
        }
        if ((fds[2].revents & (POLLERR | POLLHUP | POLLNVAL)) != 0) {
            say("parameters: " + record_key(_record_text, "subdev") + " went away; values follow no more");
            _controls.close();
        } else if ((fds[2].revents & POLLPRI) != 0) {
            read_events();
        }
        if ((fds[1].revents & POLLIN) != 0 && record_written()) {
            follow_record(false);
        }
        if ((fds[0].revents & POLLIN) != 0) {
            char drained[64];
            while (read(_wake[0], drained, sizeof(drained)) > 0) {
            }
            if (_ticked.exchange(false)) {
                _follower.tick();
                flush();
                _tool.reap();
            }
        }
    }
}

void CameraParameters::watch_record() {
    _inotify = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (_inotify < 0) {
        say("parameters: no inotify (" + std::string(strerror(errno))
            + "); a record change declares nothing again");
        return;
    }
    const char *const xdg = getenv("XDG_STATE_HOME");
    const char *const home = getenv("HOME");
    for (const std::string &dir: capture_dirs(xdg != nullptr ? xdg : "", home != nullptr ? home : "")) {
        // The tool writes a record whole, in place or by a rename into the directory.
        (void) inotify_add_watch(_inotify, dir.c_str(), IN_CLOSE_WRITE | IN_MOVED_TO);
    }
}

bool CameraParameters::record_written() {
    const std::string name = record_name(_target.port, _target.link);
    alignas(inotify_event) char buffer[4096];
    bool written = false;
    ssize_t n = 0;
    while ((n = read(_inotify, buffer, sizeof(buffer))) > 0) {
        for (ssize_t at = 0; at < n;) {
            const auto *const event = reinterpret_cast<const inotify_event *>(buffer + at);
            if (event->len > 0 && name == event->name) {
                written = true;
            }
            at += static_cast<ssize_t>(sizeof(inotify_event) + event->len);
        }
    }

    return written;
}

void CameraParameters::follow_record(const bool first) {
    nxs_capture record{};
    if (const int rc = nxs_capture_of(_target.port.c_str(), _target.link.c_str(), &record); rc != 0) {
        say("parameters: the capture record does not read (" + std::string(strerror(-rc))
            + "); no row is declared");
        return;
    }
    // A write that left the text as it was moves no row: no describe, so no bus read.
    if (!first && _record_text == record.text) {
        return;
    }
    _record_text = record.text;
    ToolRun run{.status = 0, .lines = {}};
    const int rc = _tool.run(describe_argv(_target), DESCRIBE_BOUND_NS, [this] { return stopping(); }, run);
    const std::string described = "nxs describe " + _target.port + "/" + _target.link + " --json";
    if (rc != 0 || run.status != 0) {
        std::string why = run.lines.empty() ? "exited " + std::to_string(run.status) : run.lines.front();
        if (rc == -ETIMEDOUT) {
            why = "did not answer within " + std::to_string(DESCRIBE_BOUND_NS / NS_PER_S) + " s";
        } else if (rc != 0) {
            why = strerror(-rc);
        }
        say("parameters: " + described + ": " + why + "; the rows declared stand");
        return;
    }
    std::vector<Row> rows;
    if (std::string error; !parse_rows(document_of(run.lines), rows, error)) {
        say("parameters: " + described + ": " + error + "; the rows declared stand");
        return;
    }
    _mirror.replace(rows);
    declare(rows);
    const std::string subdev = record_key(_record_text, "subdev");
    int found = 0;
    if (subdev.empty()) {
        _controls.close();
    } else if (const int opened = _controls.open(subdev); opened != 0) {
        say("parameters: " + subdev + " does not open (" + strerror(-opened) + "); values follow no control");
    } else {
        found = _follower.open();
    }
    say(declared_line(_declared.size(), rows, found, _follower.subscribed(), _follower.polled()));
}

void CameraParameters::read_events() {
    uint32_t id = 0;
    ControlState state{};
    bool ranged = false;
    int rc = 0;
    while ((rc = _controls.take(id, state, ranged)) == 0) {
        _follower.event(id, state, ranged);
    }
    if (rc != -ENOENT) {
        say("parameters: an event read failed (" + std::string(strerror(-rc)) + "); values follow no more");
        _controls.close();
    }
}

void CameraParameters::flush() {
    const MirrorChanges changes = _mirror.take_changed();
    t_mirroring = true;
    for (const Row &row: changes.redeclared) {
        declare_row(row);
    }
    std::vector<rclcpp::Parameter> moved;
    for (const auto &[name, value]: changes.values) {
        // A read-only parameter takes no set, the node's own among them: its value is its declaration's.
        if (const auto declared = _declared.find(name);
            declared != _declared.end() && !declared->second.read_only) {
            moved.emplace_back(name, parameter_value(value));
        }
    }
    const std::vector<rcl_interfaces::msg::SetParametersResult> results =
        moved.empty() ? std::vector<rcl_interfaces::msg::SetParametersResult>() : _node.set_parameters(moved);
    for (size_t i = 0; i < moved.size() && i < results.size(); i++) {
        Row &declared = _declared.at(moved[i].get_name());
        if (results[i].successful) {
            declared.value = row_value(moved[i]);
            continue;
        }
        RCLCPP_WARN(_node.get_logger(), "%s",
                    republish_refusal(declared, row_value(moved[i]), results[i].reason).c_str());
        // The declaration records what the parameter holds, so a describe that reads another value declares it.
        declared.value = row_value(_node.get_parameter(moved[i].get_name()));
    }
    t_mirroring = false;
}

void CameraParameters::declare(const std::vector<Row> &rows) {
    t_mirroring = true;
    for (auto it = _declared.begin(); it != _declared.end();) {
        const bool kept =
            std::any_of(rows.begin(), rows.end(), [&it](const Row &row) { return row.name == it->first; });
        // rclcpp undeclares no read-only parameter: one the document drops stays as it was declared.
        if (!kept && !it->second.read_only && _node.has_parameter(it->first)) {
            _node.undeclare_parameter(it->first);
            it = _declared.erase(it);
        } else {
            ++it;
        }
    }
    for (const Row &row: rows) {
        declare_row(row);
    }
    t_mirroring = false;
}

void CameraParameters::declare_row(const Row &row) {
    if (!declarable(row)) {
        return;
    }
    if (const auto declared = _declared.find(row.name); declared != _declared.end()) {
        if (declared->second.read_only || same_declaration(declared->second, row)) {
            return;
        }
        _node.undeclare_parameter(row.name);
        _declared.erase(declared);
    }
    if (_node.has_parameter(row.name)) {
        // A name the node holds already, another declarer's: the row stays off the node.
        say("parameters: " + row.name + " is declared already; the row is not declared");
        return;
    }
    try {
        _node.declare_parameter(row.name, parameter_value(row.value), descriptor_of(row));
    } catch (const std::runtime_error &exc) {
        // Every rclcpp refusal of a declaration is a runtime_error, and one past this thread ends the node.
        say("parameters: rclcpp refuses " + row.name + " (" + exc.what() + "); the row is not declared");
        return;
    }
    _declared[row.name] = row;
}

rcl_interfaces::msg::SetParametersResult
CameraParameters::on_set(const std::vector<rclcpp::Parameter> &parameters) {
    rcl_interfaces::msg::SetParametersResult result;
    result.successful = true;
    if (t_mirroring) {
        return result;
    }
    std::vector<std::string> names;
    for (const rclcpp::Parameter &parameter: parameters) {
        names.push_back(parameter.get_name());
    }
    // A batch sets one camera row once at most: each value the tool sets stays set if a later one is refused.
    if (std::string refusal = batch_refusal(_target, _mirror, names); !refusal.empty()) {
        result.successful = false;
        result.reason = std::move(refusal);
        return result;
    }
    for (const rclcpp::Parameter &parameter: parameters) {
        // The image_transport parameters and any other the node holds pass as they are.
        const std::optional<Row> row = _mirror.row(parameter.get_name());
        if (!row.has_value()) {
            continue;
        }
        std::string why;
        const RowValue asked = row_value(parameter);
        const std::optional<RowValue> value = coerce_value(*row, asked, why);
        if (!value.has_value()) {
            result.successful = false;
            result.reason = _target.port + "/" + _target.link + ": " + why;
            return result;
        }
        const SetAnswer answer = _setter.set(*row, *value, [this] { return stopping(); });
        result.successful = answer.successful;
        result.reason = answer.reason;
        if (!answer.successful) {
            return result;
        }
        // rclcpp commits the set's own type: the next flush publishes the row's.
        _mirror.took(row->name, asked, *value);
    }

    return result;
}

} // namespace nxs_ros2
