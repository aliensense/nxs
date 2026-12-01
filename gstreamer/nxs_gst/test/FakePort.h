// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <errno.h>
#include <stdio.h>

#include <string>

#include <redbrain/nxs/nxs.h>

#ifdef __linux__
#include <poll.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <mutex>
#include <span>
#include <thread>
#include <vector>

#include <redbrain/nxs/FramesRecords.h>
#endif

namespace nxs_gst {

/**
 * @brief   The fake port a lone start switches: its output gate and its
 *          link's camera, each switch a line of the port's log, which the
 *          test frame library reads at an open and appends the open to.
 *
 * @details The executor's calls the element makes (`nxs_graph_run`,
 *          `nxs_graph_set`) bind to the test's, which answer here. A
 *          schedule of the gate writes `gate 0` or `gate 1`, a set of the
 *          camera's stream row `stream 0` or `stream 1`, a set of link B's
 *          camera's `camera B 0` or `camera B 1`, and any other schedule or
 *          set a line that names it. A switch whose line the test refuses
 *          writes nothing and fails with `-EIO`.
 */
class FakePort {
public:
    /// The port as `nxs up` leaves it, its log at `path`: the gate open and the camera streaming, no line refused.
    void reset(const std::string &path) {
        _path = path;
        _refused.clear();
        FILE *const fh = fopen(_path.c_str(), "w");
        if (fh != nullptr) {
            fputs("gate 1\nstream 1\n", fh);
            fclose(fh);
        }
    }

    /// Refuse the switch whose line reads `line`, `camera B 0`, as the bus refuses a write nobody answers.
    void refuse(const std::string &line) {
        _refused = line;
    }

    /// `nxs_graph_run`: one schedule, the gate's by its index.
    int run(const uint8_t schedule, nxs_graph_report &report) {
        report = nxs_graph_report{};
        if (schedule == GATE_OFF || schedule == GATE_ON) {
            return said(schedule == GATE_ON ? "gate 1" : "gate 0", report);
        }

        return said("schedule " + std::to_string(schedule), report);
    }

    /// `nxs_graph_set`: one parameter of one block, a camera's stream row by its block, entry and row.
    int set(const uint8_t block, const uint8_t entry, const uint8_t param, const uint32_t value,
            nxs_graph_report &report) {
        report = nxs_graph_report{};
        if (block == CAMERA && entry == APPLY && param == STREAM_ROW) {
            return said("stream " + std::to_string(value), report);
        }
        if (block == CAMERA_B && entry == APPLY && param == STREAM_ROW) {
            return said("camera B " + std::to_string(value), report);
        }

        return said("set " + std::to_string(block) + "." + std::to_string(param) + "=" + std::to_string(value),
                    report);
    }

    /// The port's log as it reads now.
    [[nodiscard]] std::string log() const {
        std::string text;
        FILE *const fh = fopen(_path.c_str(), "r");
        if (fh == nullptr) {
            return text;
        }
        char chunk[256];
        size_t n = 0;
        while ((n = fread(chunk, 1, sizeof(chunk), fh)) > 0) {
            text.append(chunk, n);
        }
        fclose(fh);

        return text;
    }

    [[nodiscard]] const std::string &path() const {
        return _path;
    }

    /// The gate's schedules, the link's camera block and link B's, the entry their sets report under and the row.
    static constexpr uint8_t GATE_OFF = 1;
    static constexpr uint8_t GATE_ON = 0;
    static constexpr uint8_t CAMERA = 4;
    static constexpr uint8_t CAMERA_B = 6;
    static constexpr uint8_t APPLY = 2;
    static constexpr uint8_t STREAM_ROW = 3;

private:
    /// Append `line` to the log: 0, `-EIO` for a refused line, `-ENODEV` for a port no test reset.
    int said(const std::string &line, nxs_graph_report &report) {
        if (line == _refused) {
            snprintf(report.refusal.reason, sizeof(report.refusal.reason), "no answer");
            return -EIO;
        }
        FILE *const fh = _path.empty() ? nullptr : fopen(_path.c_str(), "a");
        if (fh == nullptr) {
            return -ENODEV;
        }
        fputs((line + "\n").c_str(), fh);
        fclose(fh);

        return 0;
    }

    std::string _path;
    std::string _refused;
};

#ifdef __linux__
/**
 * @brief   A link's owner on the link's frames socket, the test's: one thread
 *          that serves each seat its stream, its slots and the newest frame
 *          it asks for, in the records an owner sends (`FramesRecords.h`).
 *
 * @details The owner plays its acts in order. An act serves one stream for a
 *          count of frames at one period, its first frame once the act's
 *          seats have their stream. A seat holds its window, which its
 *          stream states: two frames of a device seat, one of a copy seat. Each act after the first starts as an
 *          owner's restart: every connection ends, the socket stays, and the
 *          act accepts again after its gap. Every byte of frame `i`'s image
 *          is `i`, so a test reads which frame a buffer holds, and its FRAME
 *          numbers it `i` with a realtime stamp of its own. A copy seat's
 *          slot and a device seat's buffer are both anonymous shared memory,
 *          a device seat's a plain dmabuf of no kind. An act offers a count
 *          of device seats: with none it refuses a device seat with
 *          `ENOTSUP`, and past the last with `ENOSPC`, each with the owner's
 *          line. After the last act the owner ends: every connection closes
 *          and the socket goes.
 */
class FakeOwner {
public:
    /// One act: the stream it serves, its frames, the gap before it and the device seats it offers.
    struct Act {
        uint32_t format;
        uint32_t width;
        uint32_t height;
        uint32_t frames;
        uint32_t seats;
        uint64_t gap_ns;
        uint32_t device_seats;
    };

    FakeOwner() = default;

    ~FakeOwner() {
        stop();
    }

    FakeOwner(const FakeOwner &) = delete;
    FakeOwner &operator=(const FakeOwner &) = delete;

    /**
     * @brief   Bind the link's socket and play `acts` on it in a thread of the owner's own.
     * @param   path    The link's socket, `<state store>/frames/<port>-<link>`.
     * @param   link    `port/link`, which the refusal's line names.
     * @param   period  Nanoseconds between two frames.
     * @param   acts    The acts, in order.
     * @return  0, or a negative errno of the socket's bind.
     */
    int start(const std::string &path, const std::string &link, const uint64_t period, std::vector<Act> acts) {
        stop();
        _path = path;
        _link = link;
        _period = period;
        _acts = std::move(acts);
        _index = 0;
        _attached = 0;
        {
            const std::lock_guard<std::mutex> hold(_stamps_lock);
            _stamps.clear();
        }
        const std::string dir = path.substr(0, path.rfind('/'));
        if (mkdir(dir.c_str(), 0755) != 0 && errno != EEXIST) {
            return -errno;
        }
        unlink(path.c_str());
        sockaddr_un address{};
        address.sun_family = AF_UNIX;
        if (path.size() >= sizeof(address.sun_path)) {
            return -ENAMETOOLONG;
        }
        memcpy(address.sun_path, path.c_str(), path.size() + 1);
        _listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
        if (_listener < 0 || bind(_listener, reinterpret_cast<const sockaddr *>(&address), sizeof(address)) != 0
            || listen(_listener, BACKLOG) != 0) {
            const int rc = -errno;
            stop();
            return rc;
        }
        _thread = std::thread([this] { play(); });

        return 0;
    }

    /// Wait for the acts to end; the socket and every connection are gone after it.
    void stop() {
        if (_thread.joinable()) {
            _thread.join();
        }
        end_seats();
        drop_slots();
        if (_listener >= 0) {
            close(_listener);
            _listener = -1;
            unlink(_path.c_str());
        }
    }

    /// The capture stack's exposure each frame states from the next act on, 0 by default.
    void expose(const uint64_t exposure_ns) {
        _exposure_ns = exposure_ns;
    }

    /// The seats that took a stream, every act's together.
    [[nodiscard]] uint32_t attached() const {
        return _attached.load();
    }

    /// The start-of-frame stamp frame `index` was served at, 0 for one not served.
    [[nodiscard]] uint64_t stamp_of(const uint64_t index) {
        const std::lock_guard<std::mutex> hold(_stamps_lock);

        return index < _stamps.size() ? _stamps[index].monotonic_ns : 0;
    }

    /// The realtime stamp frame `index`'s FRAME names, 0 for one not served.
    [[nodiscard]] int64_t realtime_of(const uint64_t index) {
        const std::lock_guard<std::mutex> hold(_stamps_lock);

        return index < _stamps.size() ? _stamps[index].realtime_ns : 0;
    }

private:
    /// A served frame's two stamps: its start of frame and the realtime stamp its FRAME names.
    struct Stamps {
        uint64_t monotonic_ns;
        int64_t realtime_ns;
    };

    /// One connection: whether its seat has its stream, the memory it asked for, its ask and the slots it holds.
    struct Seat {
        int fd;
        bool streamed;
        bool device;
        bool wants;
        uint32_t held[nxs::frames::WINDOW_DEVICE];
        uint32_t holds;
        uint32_t sent;
    };

    static uint64_t now_ns(const clockid_t clock = CLOCK_MONOTONIC) {
        timespec ts{};
        clock_gettime(clock, &ts);

        return static_cast<uint64_t>(ts.tv_sec) * NS_PER_S + static_cast<uint64_t>(ts.tv_nsec);
    }

    static void sleep_ns(const uint64_t ns) {
        timespec ts{.tv_sec = static_cast<time_t>(ns / NS_PER_S), .tv_nsec = static_cast<long>(ns % NS_PER_S)};
        while (nanosleep(&ts, &ts) != 0 && errno == EINTR) {
        }
    }

    /// Each act in turn, then the owner's end.
    void play() {
        for (size_t i = 0; i < _acts.size(); i++) {
            const Act &act = _acts[i];
            if (i > 0) {
                end_seats();
                sleep_ns(act.gap_ns);
            }
            _act = &act;
            make_slots(act);
            // The act's first frame waits for its seats, at most the time a test's pipeline takes to reach PLAYING.
            const uint64_t ready_by = now_ns() + SEATS_WAIT_NS;
            while (streamed() < act.seats && now_ns() < ready_by) {
                pump(now_ns() + _period);
            }
            for (uint32_t frame = 0; frame < act.frames; frame++) {
                pump(now_ns() + _period);
                land(_index++);
            }
        }
        pump(now_ns() + _period);
        // The socket goes first: a seat's reconnect at the owner's end finds nobody serving.
        close(_listener);
        _listener = -1;
        unlink(_path.c_str());
        end_seats();
    }

    /// Accept and read every connection until `until`, on the monotonic clock.
    void pump(const uint64_t until) {
        for (uint64_t now = now_ns(); now < until; now = now_ns()) {
            std::vector<pollfd> polled{{.fd = _listener, .events = POLLIN, .revents = 0}};
            for (const Seat &seat: _seats) {
                polled.push_back({.fd = seat.fd, .events = POLLIN, .revents = 0});
            }
            const int ms = static_cast<int>((until - now + NS_PER_MS - 1) / NS_PER_MS);
            if (poll(polled.data(), polled.size(), ms) <= 0) {
                continue;
            }
            if (polled[0].revents != 0) {
                accept_seats();
            }
            for (size_t i = 1; i < polled.size(); i++) {
                if (polled[i].revents != 0) {
                    read_seat(polled[i].fd);
                }
            }
            std::erase_if(_seats, [](const Seat &seat) { return seat.fd < 0; });
        }
    }

    void accept_seats() {
        int fd = -1;
        while ((fd = accept4(_listener, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC)) >= 0) {
            _seats.push_back({.fd = fd, .streamed = false, .device = false, .wants = false, .held = {}, .holds = 0,
                              .sent = 0});
        }
    }

    /// One packet of a seat's: its HELLO, a WANT or a RELEASE; its end or a record the owner cannot take closes it.
    void read_seat(const int fd) {
        auto seat = std::find_if(_seats.begin(), _seats.end(), [fd](const Seat &s) { return s.fd == fd; });
        if (seat == _seats.end()) {
            return;
        }
        uint8_t packet[nxs::frames::PACKET_MAX]{};
        const ssize_t n = recv(fd, packet, sizeof(packet), MSG_DONTWAIT);
        if (n < 0 && errno == EAGAIN) {
            return;
        }
        const std::span<const uint8_t> got(packet, n > 0 ? static_cast<size_t>(n) : 0);
        nxs::frames::Hello hello{};
        nxs::frames::Release release{};
        if (nxs::frames::decode(got, hello)) {
            greet(*seat, hello);
        } else if (nxs::frames::type_of(got) == nxs::frames::RecordType::WANT) {
            seat->wants = true;
        } else if (nxs::frames::decode(got, release) && holds_slot(*seat, release.slot)) {
            give_back(*seat, release.slot);
        } else {
            end_seat(*seat);
        }
    }

    /// A seat's HELLO: its stream, or the refusal of a device seat where the act offers none, or none is left.
    void greet(Seat &seat, const nxs::frames::Hello &hello) {
        seat.device = hello.memory == NXS_FRAMES_DEVICE;
        uint8_t packet[nxs::frames::PACKET_MAX]{};
        if (seat.device && device_seats() >= _act->device_seats) {
            // The owner's lines, as an owner of the link's frames says them.
            nxs::frames::Refused refused{};
            refused.error = _act->device_seats == 0 ? ENOTSUP : ENOSPC;
            if (_act->device_seats == 0) {
                snprintf(refused.text, sizeof(refused.text), "%s: the link's owner serves no device buffer: take a "
                         "copy seat", _link.c_str());
            } else {
                snprintf(refused.text, sizeof(refused.text), "%s: every device seat of the link's frames is taken "
                         "(%u): take a copy seat, or end a consumer", _link.c_str(), _act->device_seats);
            }
            send_packet(seat, std::span<const uint8_t>(packet, nxs::frames::encode(refused, packet)), -1);
            end_seat(seat);
            return;
        }
        nxs::frames::Stream stream{};
        stream.major = nxs::frames::MAJOR;
        stream.minor = nxs::frames::MINOR;
        stream.format = _act->format;
        stream.width = _act->width;
        stream.height = _act->height;
        stream.pitch = pitch();
        stream.bytes = bytes();
        stream.memory = hello.memory;
        stream.slots = SLOTS;
        stream.window = window_of(seat);
        if (send_packet(seat, std::span<const uint8_t>(packet, nxs::frames::encode(stream, packet)), -1)) {
            seat.streamed = true;
            _attached++;
        }
    }

    /// Frame `index` written into the lowest slot no seat holds, then sent to each seat that asked.
    void land(const uint64_t index) {
        uint32_t slot = 0;
        while (slot < SLOTS && _holders[slot] != 0) {
            slot++;
        }
        if (slot == SLOTS) {
            return;
        }
        const std::vector<uint8_t> image(bytes(), static_cast<uint8_t>(index));
        if (pwrite(_slots[slot], image.data(), image.size(), 0) != static_cast<ssize_t>(image.size())) {
            return;
        }
        nxs::frames::Frame frame{};
        frame.slot = slot;
        frame.index = index;
        frame.timestamp_ns = now_ns();
        frame.exposure_ns = _exposure_ns;
        frame.gain = 1.0F;
        frame.realtime_ns = static_cast<int64_t>(now_ns(CLOCK_REALTIME));
        frame.number = index;
        {
            const std::lock_guard<std::mutex> hold(_stamps_lock);
            _stamps.resize(std::max<size_t>(_stamps.size(), index + 1));
            _stamps[index] = {.monotonic_ns = frame.timestamp_ns, .realtime_ns = frame.realtime_ns};
        }
        for (Seat &seat: _seats) {
            if (!seat.streamed || !seat.wants || seat.holds >= window_of(seat) || !send_slot(seat, slot)) {
                continue;
            }
            uint8_t packet[nxs::frames::PACKET_MAX]{};
            if (send_packet(seat, std::span<const uint8_t>(packet, nxs::frames::encode(frame, packet)), -1)) {
                seat.wants = false;
                seat.held[seat.holds++] = slot;
                _holders[slot]++;
            }
        }
        std::erase_if(_seats, [](const Seat &seat) { return seat.fd < 0; });
    }

    /// The slot's SLOT and its descriptor, once a seat.
    bool send_slot(Seat &seat, const uint32_t slot) {
        if ((seat.sent & (1U << slot)) != 0) {
            return true;
        }
        nxs_frame_shared shared{};
        shared.size = bytes();
        shared.pitch[0] = pitch();
        shared.count = 1;
        shared.format = _act->format;
        uint8_t packet[nxs::frames::PACKET_MAX]{};
        const nxs::frames::Slot record = nxs::frames::slot_of(slot, shared);
        if (!send_packet(seat, std::span<const uint8_t>(packet, nxs::frames::encode(record, packet)), _slots[slot])) {
            return false;
        }
        seat.sent |= 1U << slot;

        return true;
    }

    /// One packet to a seat, `descriptor` beside it or -1; a send that fails closes the seat.
    bool send_packet(Seat &seat, const std::span<const uint8_t> packet, const int descriptor) {
        iovec io{.iov_base = const_cast<uint8_t *>(packet.data()), .iov_len = packet.size()};
        alignas(cmsghdr) uint8_t control[CMSG_SPACE(sizeof(int))]{};
        msghdr message{};
        message.msg_iov = &io;
        message.msg_iovlen = 1;
        if (descriptor >= 0) {
            message.msg_control = control;
            message.msg_controllen = sizeof(control);
            cmsghdr *const rights = CMSG_FIRSTHDR(&message);
            rights->cmsg_level = SOL_SOCKET;
            rights->cmsg_type = SCM_RIGHTS;
            rights->cmsg_len = CMSG_LEN(sizeof(int));
            memcpy(CMSG_DATA(rights), &descriptor, sizeof(int));
        }
        if (packet.empty() || sendmsg(seat.fd, &message, MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {
            end_seat(seat);
            return false;
        }

        return true;
    }

    /// The frames a seat may hold at once.
    static uint32_t window_of(const Seat &seat) {
        return seat.device ? nxs::frames::WINDOW_DEVICE : nxs::frames::WINDOW_COPY;
    }

    /// Whether the seat holds a frame in `slot`.
    static bool holds_slot(const Seat &seat, const uint32_t slot) {
        return std::find(seat.held, seat.held + seat.holds, slot) != seat.held + seat.holds;
    }

    /// A seat's RELEASE: the slot it held is free of it.
    void give_back(Seat &seat, const uint32_t slot) {
        uint32_t *const end = seat.held + seat.holds;
        uint32_t *const it = std::find(seat.held, end, slot);
        if (it != end) {
            _holders[slot]--;
            *it = seat.held[--seat.holds];
        }
    }

    void end_seat(Seat &seat) {
        while (seat.holds > 0) {
            give_back(seat, seat.held[seat.holds - 1]);
        }
        if (seat.fd >= 0) {
            close(seat.fd);
            seat.fd = -1;
        }
    }

    /// The owner's restart and its end: every connection closes.
    void end_seats() {
        for (Seat &seat: _seats) {
            end_seat(seat);
        }
        _seats.clear();
    }

    [[nodiscard]] uint32_t streamed() const {
        return static_cast<uint32_t>(std::count_if(_seats.begin(), _seats.end(),
                                                   [](const Seat &seat) { return seat.streamed; }));
    }

    /// The device seats that have their stream.
    [[nodiscard]] uint32_t device_seats() const {
        return static_cast<uint32_t>(std::count_if(_seats.begin(), _seats.end(),
                                                   [](const Seat &seat) { return seat.streamed && seat.device; }));
    }

    /// The act's slots, each an anonymous memory of one frame's bytes.
    void make_slots(const Act &act) {
        drop_slots();
        _act = &act;
        for (int &slot: _slots) {
            slot = memfd_create("nxs-gst-test-slot", MFD_CLOEXEC);
            if (slot >= 0 && ftruncate(slot, static_cast<off_t>(bytes())) != 0) {
                close(slot);
                slot = -1;
            }
        }
    }

    void drop_slots() {
        for (int &slot: _slots) {
            if (slot >= 0) {
                close(slot);
                slot = -1;
            }
        }
        for (uint32_t &holders: _holders) {
            holders = 0;
        }
    }

    /// Bytes of a row of the act's image: one plane, packed.
    [[nodiscard]] uint32_t pitch() const {
        const uint32_t pixel = _act->format == NXS_FRAME_RGBA8 ? 4 : _act->format == NXS_FRAME_RGB8 ? 3 : 1;

        return _act->width * pixel;
    }

    [[nodiscard]] uint64_t bytes() const {
        return static_cast<uint64_t>(pitch()) * _act->height;
    }

    /// The slots an owner keeps: the seats' frames, the newest and the one being written.
    static constexpr uint32_t SLOTS = 4;
    static constexpr int BACKLOG = 8;
    static constexpr uint64_t NS_PER_S = 1000000000ULL;
    static constexpr uint64_t NS_PER_MS = 1000000ULL;
    static constexpr uint64_t SEATS_WAIT_NS = 5 * NS_PER_S;

    std::string _path;
    std::string _link;
    uint64_t _period{0};
    std::vector<Act> _acts;
    const Act *_act{nullptr};
    std::thread _thread;
    int _listener{-1};
    int _slots[SLOTS]{-1, -1, -1, -1};
    uint32_t _holders[SLOTS]{};
    std::vector<Seat> _seats;
    uint64_t _index{0};
    std::atomic<uint32_t> _attached{0};
    std::atomic<uint64_t> _exposure_ns{0};
    std::mutex _stamps_lock;
    std::vector<Stamps> _stamps;
};
#endif

} // namespace nxs_gst
