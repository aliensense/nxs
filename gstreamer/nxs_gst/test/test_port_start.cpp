// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

// A link's session opened through libnxs as its capture file names the port's
// start (`nxs_frames_open_link`), the call the delivery count and the camera
// node make, on the test's fake port over the test frame library. The library
// refuses an open while the gate is open and the camera streams, as the
// Modalix receiver's stop-state poll does. A lone open parks every camera,
// closes the gate, opens, then opens the gate and starts its camera. It waits
// out another program's hold of the bus within the start's wait, and past it
// names the bus. Two links of one port that open at the same time, each in a
// process of its own as the camera nodes do, share one closing of the gate,
// and a port pulled and started again starts the same way. A link that opens
// while another process's link of the port streams asks that link to rejoin:
// the streaming process closes its session and opens it again inside one
// start of the whole port. A link that opens while another process streams
// the same link is refused before any switch. Two links that open at the same
// time in threads of one process, each under a hold of the bus the process
// that started it took, as the delivery count opens a port's links, share one
// closing too. A session that closed holds no other program's start off, though
// its own program lives on, and a close beside a held bus ends within one wait
// of it. A program that closes and opens its links in threads of its own is
// refused nothing. The executor's calls bind to the test's fake port on Linux.

#include <assert.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <string>
#include <thread>
#include <vector>

#include <redbrain/nxs/PortStart.h>

#include "FakePort.h"

namespace {

constexpr const char *PORT = "cam9";
/// The lanes' rest the capture files name: ten of them are the join's wait.
constexpr const char *SETTLE_MS = "20";
/// A rest long enough for a test to start a link while the closer's gate opens.
constexpr const char *SLOW_SETTLE_MS = "200";
/// How many reads of the port's log a test waits for a switch, a millisecond apart.
constexpr int LOG_READS = 10000;

nxs_gst::FakePort g_port;
std::string g_dir;

void write_file(const std::string &path, const std::string &text) {
    FILE *const fh = fopen(path.c_str(), "w");
    assert(fh != nullptr);
    fputs(text.c_str(), fh);
    fclose(fh);
}

/// The link's capture record as `nxs up` writes it, the fake port's log named for the test library's receiver.
void record(const char *const link) {
    write_file(g_dir + "/state/nxs/capture/" + PORT + "-" + link,
               "bus=" + g_dir + "/i2c-7\nwidth=8\nheight=4\nfps_num=50\nfps_den=1\npaced=1\nframe_count=15\n"
               "frames_depth=2\nport_log=" + g_port.path() + "\n");
}

/// Link `link`'s capture file: the port's gate, its camera's stream row, the other link's camera it parks and
/// the lanes' rest.
std::string capture_file(const char *const link, const char *const settle_ms = SETTLE_MS) {
    using nxs_gst::FakePort;

    const bool a = strcmp(link, "A") == 0;
    const std::string path = g_dir + "/capture-" + PORT + "-" + link;
    write_file(path, std::string("port=") + PORT + "\nlink=" + link + "\ncamera=test,cam\nformat=mono8\nframes="
                     + NXS_TESTFRAMES_PATH + "\nresource=0\nbus=" + g_dir + "/i2c-7\ngraph=" + g_dir
                     + "/graph-cam9.nxs\nimages=" + g_dir + "\noutput_off=" + std::to_string(FakePort::GATE_OFF)
                     + "\noutput_on=" + std::to_string(FakePort::GATE_ON) + "\nstream_block="
                     + std::to_string(a ? FakePort::CAMERA : FakePort::CAMERA_B) + "\nstream_entry="
                     + std::to_string(FakePort::APPLY) + "\nstream_row=" + std::to_string(FakePort::STREAM_ROW)
                     + "\npark0_link=" + (a ? "B" : "A") + "\npark0_block="
                     + std::to_string(a ? FakePort::CAMERA_B : FakePort::CAMERA) + "\npark0_row="
                     + std::to_string(FakePort::STREAM_ROW) + "\nsettle_ms=" + settle_ms + "\n");

    return path;
}

/// Each line of the fake port's log.
std::vector<std::string> lines() {
    std::vector<std::string> out;
    const std::string log = g_port.log();
    size_t at = 0;
    while (at < log.size()) {
        const size_t end = log.find('\n', at);
        out.push_back(log.substr(at, end - at));
        at = end + 1;
    }

    return out;
}

/// Append `line` to the fake port's log, as the test's own mark of a step no switch writes.
void log_line(const std::string &line) {
    FILE *const fh = fopen(g_port.path().c_str(), "a");
    assert(fh != nullptr);
    fputs((line + "\n").c_str(), fh);
    fclose(fh);
}

/// The hold of an open session until the parent closes `hold_fd`, as a consumer's frame loop: at each wait it
/// reads whether the port's start asks the link to rejoin, then closes the session, says `<link> closed` in the
/// port's log and opens it again. 0 while the session stands, else the reopen's errno.
int hold_session(const std::string &file, const char *const link, nxs_frames *&session, const int hold_fd) {
    while (true) {
        pollfd p{.fd = hold_fd, .events = POLLIN, .revents = 0};
        // The parent's close of its end is the hold's end.
        if (poll(&p, 1, 1) == 1) {
            return 0;
        }
        if (!nxs::cam::rejoin_asked(PORT, link)) {
            continue;
        }
        nxs_frames_close(session);
        log_line(std::string(link) + " closed");
        int err = 0;
        char said[1024]{};
        session = nxs_frames_open_link(file.c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said));
        if (session == nullptr) {
            return err;
        }
    }
}

/// The link's session opened through the call, kept open until `hold_fd` closes where it names one
/// (`hold_session`): 0 for an open session, else the call's errno, which the process exits with.
int open_link(const char *const link, const int ready_fd, const int hold_fd, const char *const settle_ms = SETTLE_MS) {
    int err = 0;
    char said[1024]{};
    const std::string file = capture_file(link, settle_ms);
    nxs_frames *session = nxs_frames_open_link(file.c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said));
    if (ready_fd >= 0) {
        const char got = session != nullptr ? '1' : '0';
        assert(write(ready_fd, &got, 1) == 1);
    }
    if (session != nullptr && hold_fd >= 0) {
        err = hold_session(file, link, session, hold_fd);
    }
    nxs_frames_close(session);

    return session != nullptr ? 0 : err;
}

/// A child process that opens `link` and exits with `open_link`'s answer.
pid_t start_child(const char *const link) {
    const pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        _exit(open_link(link, -1, -1));
    }

    return child;
}

int exit_of(const pid_t child) {
    int status = 0;
    assert(waitpid(child, &status, 0) == child);

    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

void test_a_lone_open_parks_every_camera_and_opens_behind_the_closed_gate() {
    // `nxs up` leaves the gate open and every camera streaming: a plain open refuses there.
    g_port.reset(g_dir + "/port-cam9.log");
    int err = 0;
    nxs_capture captured{};
    assert(nxs_capture_of(PORT, "A", &captured) == 0);
    assert(nxs_frames_open(&captured, NXS_FRAME_MONO8, &err) == nullptr && err == ETIMEDOUT);
    // The count's open, in a child of its own as the count runs.
    g_port.reset(g_dir + "/port-cam9.log");
    assert(exit_of(start_child("A")) == 0);
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ncamera B 0\ngate 0\nopen\ngate 1\nstream 1\n");
}

/// A child that holds the port's bus lock for `hold_ms`, as another program's close of the port or its root's
/// read does: the child's pid, once it holds the lock.
pid_t bus_holder(const unsigned hold_ms) {
    int ready[2]{};
    assert(pipe(ready) == 0);
    const pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        close(ready[0]);
        int err = 0;
        nxs_bus *const bus = nxs_bus_open((g_dir + "/i2c-7").c_str(), &err);
        const char got = bus != nullptr && nxs_bus_lock(bus, 0) == 0 ? '1' : '0';
        assert(write(ready[1], &got, 1) == 1);
        usleep(hold_ms * 1000);
        // The handle's close ends its hold.
        nxs_bus_close(bus);
        _exit(0);
    }
    close(ready[1]);
    char got = 0;
    assert(read(ready[0], &got, 1) == 1 && got == '1');
    close(ready[0]);

    return child;
}

void test_a_lone_open_waits_out_another_programs_hold_of_the_bus() {
    // Another program holds the bus past one wait of its lock: the start waits again and opens.
    g_port.reset(g_dir + "/port-cam9.log");
    const pid_t holder = bus_holder(2000);
    assert(exit_of(start_child("A")) == 0);
    assert(exit_of(holder) == 0);
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ncamera B 0\ngate 0\nopen\ngate 1\nstream 1\n");
}

void test_a_lone_open_whose_bus_stays_held_past_the_starts_wait_names_the_bus() {
    g_port.reset(g_dir + "/port-cam9.log");
    const pid_t holder = bus_holder(60000);
    int err = 0;
    char said[1024]{};
    assert(nxs_frames_open_link(capture_file("A").c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said)) == nullptr);
    assert(err == EBUSY && g_port.log() == "gate 1\nstream 1\n");
    assert(std::string(said) == "the port's bus stayed held past the start's wait (the bus is held by another "
                                "program)\n");
    assert(kill(holder, SIGKILL) == 0);
    assert(exit_of(holder) == -1);
}

void test_two_links_that_open_at_once_share_one_closing_of_the_gate_and_start_so_again() {
    // Each round is the port's camera nodes started together: at the first start and after a link's rejoin,
    // whose due work ends every consumer of the root first.
    for (int round = 0; round < 2; round++) {
        g_port.reset(g_dir + "/port-cam9.log");
        const pid_t a = start_child("A");
        const pid_t b = start_child("B");
        assert(exit_of(a) == 0 && exit_of(b) == 0);
        const std::vector<std::string> log = lines();
        assert(std::count(log.begin(), log.end(), "gate 0") == 1);
        assert(std::count(log.begin(), log.end(), "gate 1") == 2);
        assert(std::count(log.begin(), log.end(), "open") == 2);
        assert(std::count(log.begin(), log.end(), "refused") == 0);
        // Both open behind the one closing, the gate opens after both, then each camera starts.
        const auto closed = std::find(log.begin(), log.end(), "gate 0");
        const auto opened = std::find(closed, log.end(), "gate 1");
        assert(std::count(closed, opened, std::string("open")) == 2);
        assert(log.size() == static_cast<size_t>(opened - log.begin()) + 3);
        assert(std::count(opened, log.end(), std::string("stream 1")) == 1);
        assert(std::count(opened, log.end(), std::string("camera B 1")) == 1);
    }
}

/// Link `link` opened from its capture file `file` on a thread that notes the hold of the bus the process that
/// started it took, as each link's thread of the delivery count notes its parent's: the call's answer in `rc`.
void noted_open(const std::string &file, int &rc) {
    const std::string bus = g_dir + "/i2c-7";
    nxs_bus_note_held(bus.c_str(), 1);
    int err = 0;
    char said[1024]{};
    nxs_frames *const session = nxs_frames_open_link(file.c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said));
    rc = session != nullptr ? 0 : err;
    nxs_frames_close(session);
    nxs_bus_note_held(bus.c_str(), 0);
}

void test_two_links_that_open_at_once_in_threads_under_a_noted_hold_share_one_closing_of_the_gate() {
    // The delivery count opens every link of a port in one child, each on a thread of its own under the hold of
    // the bring-up's step: no thread takes the bus's lock, and the start's reads, writes and switches still
    // exclude each other.
    const std::string a = capture_file("A");
    const std::string b = capture_file("B");
    for (int round = 0; round < 3; round++) {
        g_port.reset(g_dir + "/port-cam9.log");
        int rc_a = -1;
        int rc_b = -1;
        std::thread first(noted_open, std::cref(a), std::ref(rc_a));
        std::thread second(noted_open, std::cref(b), std::ref(rc_b));
        first.join();
        second.join();
        assert(rc_a == 0 && rc_b == 0);
        const std::vector<std::string> log = lines();
        assert(std::count(log.begin(), log.end(), "gate 0") == 1);
        assert(std::count(log.begin(), log.end(), "open") == 2);
        const auto closed = std::find(log.begin(), log.end(), "gate 0");
        const auto opened = std::find(closed, log.end(), "gate 1");
        assert(std::count(closed, opened, std::string("open")) == 2);
        assert(std::count(opened, log.end(), std::string("stream 1")) == 1);
        assert(std::count(opened, log.end(), std::string("camera B 1")) == 1);
    }
}

/// A child process that opens `link` with the lanes' rest `settle_ms` and holds its session until the parent
/// closes `hold_end`: the child's pid. `ready_end` receives the end its open's answer comes on, and `hold_end`
/// the parent's end of the hold.
pid_t start_holding(const char *const link, const char *const settle_ms, int &ready_end, int &hold_end) {
    int ready[2]{};
    int hold[2]{};
    assert(pipe(ready) == 0 && pipe(hold) == 0);
    const pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        close(ready[0]);
        close(hold[1]);
        _exit(open_link(link, ready[1], hold[0], settle_ms));
    }
    close(ready[1]);
    close(hold[0]);
    ready_end = ready[0];
    hold_end = hold[1];

    return child;
}

/// Wait for the open of a child `start_holding` started, which holds its session.
void await_open(const int ready_end) {
    char got = 0;
    assert(read(ready_end, &got, 1) == 1 && got == '1');
    close(ready_end);
}

/// A child process that opens `link` and holds its session until the parent closes `hold_end`, once its open
/// answered: the child's pid, and `hold_end` receives the parent's end of the hold.
pid_t holding_child(const char *const link, int &hold_end) {
    int ready_end = -1;
    const pid_t child = start_holding(link, SETTLE_MS, ready_end, hold_end);
    await_open(ready_end);

    return child;
}

/// Wait until the port's log reads the gate opened after it closed: the line's index.
size_t await_gate_opened() {
    for (int i = 0; i < LOG_READS; i++) {
        const std::vector<std::string> log = lines();
        const auto opened = std::find(std::find(log.begin(), log.end(), "gate 0"), log.end(), "gate 1");
        if (opened != log.end()) {
            return static_cast<size_t>(opened - log.begin());
        }
        usleep(1000);
    }
    assert(false);

    return 0;
}

/// The refusal of `link`'s open in this process, which leaves the port as it read.
std::string refused_open(const char *const link) {
    const std::string before = g_port.log();
    int err = 0;
    char said[1024]{};
    assert(nxs_frames_open_link(capture_file(link).c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said)) == nullptr);
    assert(err == EBUSY && g_port.log() == before);

    return said;
}

/// The refusal's line beside the stream `streams` names, `cam9/B, a session of the port's start, pid 812`.
std::string beside(const std::string &streams) {
    return "on this host a port's links start together, and the port already streams (" + streams + "): run the "
           "port's camera nodes under nxsd, or end the other session first\n";
}

/// How the refusal names link `link` of another process `pid` the port's start opened.
std::string start_session(const char *const link, const pid_t pid) {
    return std::string(PORT) + "/" + link + ", a session of the port's start, pid " + std::to_string(pid);
}

/// The lines of the port's log from line `from` on, once it holds `count` of them: each camera starts in its own
/// process once the gate opened.
std::vector<std::string> lines_from(const size_t from, const size_t count) {
    for (int i = 0; i < LOG_READS; i++) {
        if (const std::vector<std::string> log = lines(); log.size() >= from + count) {
            return {log.begin() + static_cast<std::ptrdiff_t>(from), log.end()};
        }
        usleep(1000);
    }
    assert(false);

    return {};
}

/// The lines of a rejoin: the leaver's close, two parks, the gate's close, two opens, its open and two starts.
constexpr size_t REJOIN_LINES = 9;

/// Lines `at` and `at + 1` of `got`, in either order, are `first` and `second`.
bool pair_at(const std::vector<std::string> &got, const size_t at, const std::string &first,
             const std::string &second) {
    return (got[at] == first && got[at + 1] == second) || (got[at] == second && got[at + 1] == first);
}

/// Whether `got` is the rejoin of a start beside link `leaver`'s stream: the leaver's close, both cameras parked,
/// the gate closed, both links open, the gate opened, then both cameras started.
bool rejoined(const std::vector<std::string> &got, const char *const leaver) {
    return got.size() == REJOIN_LINES && got[0] == std::string(leaver) + " closed"
           && pair_at(got, 1, "stream 0", "camera B 0") && got[3] == "gate 0" && got[4] == "open" && got[5] == "open"
           && got[6] == "gate 1" && pair_at(got, 7, "stream 1", "camera B 1");
}

void test_a_link_that_opens_while_another_processs_link_streams_rejoins_the_port() {
    // A node that ends alone and starts again beside its sibling: the sibling leaves and the port starts whole.
    g_port.reset(g_dir + "/port-cam9.log");
    int hold = -1;
    const pid_t b = holding_child("B", hold);
    const size_t streamed = lines().size();
    // Link A's start in a process of its own, as a node's restart: a session of a process that runs stands in
    // the mark after its close.
    assert(exit_of(start_child("A")) == 0);
    assert(rejoined(lines_from(streamed, REJOIN_LINES), "B"));
    close(hold);
    assert(exit_of(b) == 0);
}

void test_a_link_that_left_for_a_rejoin_opens_behind_its_closing_on_lanes_with_no_rest() {
    // With no rest the closer finds the join's wait over at its close: the link that left is a member it waits for.
    g_port.reset(g_dir + "/port-cam9.log");
    int ready = -1;
    int hold = -1;
    const pid_t b = start_holding("B", "1", ready, hold);
    await_open(ready);
    const size_t streamed = lines().size();
    const pid_t a = fork();
    assert(a >= 0);
    if (a == 0) {
        _exit(open_link("A", -1, -1, "1"));
    }
    assert(exit_of(a) == 0);
    assert(rejoined(lines_from(streamed, REJOIN_LINES), "B"));
    close(hold);
    assert(exit_of(b) == 0);
}

void test_a_link_that_opens_while_another_process_streams_the_same_link_is_refused_before_any_switch() {
    // A pipeline streams link A alone, and nxsd's node of link A starts beside it: closing the port would park
    // camera A and close the gate under the pipeline's running channel.
    g_port.reset(g_dir + "/port-cam9.log");
    int hold = -1;
    const pid_t a = holding_child("A", hold);
    assert(refused_open("A") == beside(start_session("A", a)));
    close(hold);
    assert(exit_of(a) == 0);
}

/// A session of link `link` this process opens and holds.
nxs_frames *own_session(const char *const link) {
    int err = 0;
    char said[1024]{};
    nxs_frames *const session
            = nxs_frames_open_link(capture_file(link).c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said));
    assert(session != nullptr && err == 0 && said[0] == '\0');

    return session;
}

void test_a_closed_session_holds_no_other_programs_start_off_while_its_program_lives() {
    // This process is the program that shows a closed stream and stays. Another starts either link.
    for (const char *const next: {"B", "A"}) {
        g_port.reset(g_dir + "/port-cam9.log");
        nxs_frames_close(own_session("A"));
        const uint64_t since_ns = nxs::cam::boot_clock_ns();
        assert(exit_of(start_child(next)) == 0);
        assert(nxs::cam::boot_clock_ns() - since_ns < nxs::cam::START_WAIT_NS / 2);
    }
}

void test_a_close_beside_a_held_bus_ends_within_one_wait() {
    g_port.reset(g_dir + "/port-cam9.log");
    nxs_frames *const a = own_session("A");
    const pid_t holder = bus_holder(60000);
    const uint64_t since_ns = nxs::cam::boot_clock_ns();
    nxs_frames_close(a);
    assert(nxs::cam::boot_clock_ns() - since_ns < 2 * nxs::cam::BUS_WAIT_MS * nxs::cam::NS_PER_MS);
    assert(kill(holder, SIGKILL) == 0);
    assert(exit_of(holder) == -1);
    // The mark still names the closed session. This program knows better, so its own next start goes on.
    nxs_frames_close(own_session("B"));
}

void test_a_program_that_closes_and_opens_its_links_in_threads_is_refused_nothing() {
    // Each thread closes and opens a link of its own, as a program that restarts both its cameras does. The closes
    // begin before either open, and another program takes the bus now and then.
    const std::string files[] = {capture_file("A"), capture_file("B")};
    nxs_frames *sessions[2]{};
    std::atomic<int> refused{0};
    const auto on_both = [&](const auto &work) {
        std::thread other([&] { work(1); });
        work(0);
        other.join();
    };
    const auto open = [&](const int i) {
        int err = 0;
        char said[1024]{};
        sessions[i] = nxs_frames_open_link(files[i].c_str(), NXS_FRAME_MONO8, &err, said, sizeof(said));
        if (sessions[i] == nullptr) {
            fprintf(stderr, "link %c was refused (%d): %s\n", 'A' + i, err, said);
            refused++;
        }
    };
    for (int round = 0; round < 12; round++) {
        g_port.reset(g_dir + "/port-cam9.log");
        on_both(open);
        const pid_t holder = round % 2 == 1 ? bus_holder(30) : -1;
        std::atomic<int> closing{0};
        on_both([&](const int i) {
            closing++;
            nxs_frames_close(sessions[i]);
            while (closing.load() < 2) {
                usleep(20);
            }
            open(i);
        });
        assert(holder < 0 || exit_of(holder) == 0);
        nxs_frames_close(sessions[0]);
        nxs_frames_close(sessions[1]);
    }
    assert(refused == 0);
}

/// `n` bytes of `fd`, each a child's word.
std::string words_of(const int fd, const size_t n) {
    std::string out;
    char got = 0;
    while (out.size() < n && read(fd, &got, 1) == 1) {
        out.push_back(got);
    }

    return out;
}

/// The pipes of children that start together: each says its record on `recorded`, waits for the parent's close
/// of `go`, says its open on `ready` and holds its session until the parent's close of `hold`.
struct Together {
    int recorded[2];
    int go[2];
    int ready[2];
    int hold[2];
};

/// A child that writes `link`'s session record as `nxssrc` does before its port's start, then opens `link` once
/// the parent lets every child go (`Together`).
pid_t recorded_child(const char *const link, const Together &t) {
    const pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        close(t.recorded[0]);
        close(t.go[1]);
        close(t.ready[0]);
        close(t.hold[1]);
        char at[nxs::cam::AT_LEN]{};
        assert(nxs::cam::write_session_record(PORT, link, nxs::cam::SESSION_GSTREAMER, at) == 0);
        assert(write(t.recorded[1], "r", 1) == 1);
        char end = 0;
        assert(read(t.go[0], &end, 1) == 0);
        const int rc = open_link(link, t.ready[1], t.hold[0]);
        nxs::cam::remove_session_record(PORT, link, at);
        _exit(rc);
    }

    return child;
}

void test_two_pipelines_whose_records_stand_before_their_starts_share_one_closing_of_the_gate() {
    // Each `nxssrc` writes its link's session record before it enters the port's start.
    g_port.reset(g_dir + "/port-cam9.log");
    Together t{};
    assert(pipe(t.recorded) == 0 && pipe(t.go) == 0 && pipe(t.ready) == 0 && pipe(t.hold) == 0);
    const pid_t a = recorded_child("A", t);
    const pid_t b = recorded_child("B", t);
    close(t.recorded[1]);
    close(t.go[0]);
    close(t.ready[1]);
    close(t.hold[0]);
    assert(words_of(t.recorded[0], 2) == "rr");
    close(t.go[1]);
    assert(words_of(t.ready[0], 2) == "11");
    const std::vector<std::string> log = lines();
    assert(std::count(log.begin(), log.end(), "gate 0") == 1);
    assert(std::count(log.begin(), log.end(), "open") == 2);
    // A start beside them names a pipeline by its record.
    assert(refused_open("A").find(", a GStreamer pipeline, pid ") != std::string::npos);
    close(t.hold[1]);
    assert(exit_of(a) == 0 && exit_of(b) == 0);
    close(t.recorded[0]);
    close(t.ready[0]);
}

void test_a_start_that_comes_while_the_closer_opens_the_gate_waits_for_it_then_rejoins_the_port() {
    // The closer found every joined open ended and opens the gate. A start then has no closing to join: its open
    // would meet lanes the open gate and the closer's camera drive. It waits for the closer's start to end.
    g_port.reset(g_dir + "/port-cam9.log");
    int ready = -1;
    int hold = -1;
    const pid_t a = start_holding("A", SLOW_SETTLE_MS, ready, hold);
    const size_t opened = await_gate_opened();
    const pid_t b = fork();
    assert(b >= 0);
    if (b == 0) {
        _exit(open_link("B", -1, -1, SLOW_SETTLE_MS));
    }
    assert(exit_of(b) == 0);
    await_open(ready);
    // Link B switched nothing until camera A started, then link A left and the port started whole.
    const std::vector<std::string> log = lines_from(opened, 2 + REJOIN_LINES);
    assert(log.size() == 2 + REJOIN_LINES && log[1] == "stream 1");
    assert(rejoined({log.begin() + 2, log.end()}, "A"));
    close(hold);
    assert(exit_of(a) == 0);
}

} // namespace

extern "C" {

// The executor's calls of the port's start, on the fake port.
int nxs_graph_run(nxs_bus *, const uint8_t *, size_t, const nxs_graph_env *, nxs_context *, const uint8_t schedule,
                  uint8_t, nxs_graph_report *const report) {
    return report->rc = g_port.run(schedule, *report);
}

int nxs_graph_set(nxs_bus *, const uint8_t *, size_t, const nxs_graph_env *, const uint8_t block, const uint8_t entry,
                  const uint8_t param, const uint32_t value, nxs_graph_report *const report) {
    return report->rc = g_port.set(block, entry, param, value, *report);
}

} // extern "C"

int main() {
    // A bus's name holds the path of the test's stand-in bus, which a capture record takes under /dev alone.
    char dir[] = "/dev/shm/nxs-ps-XXXXXX";
    assert(mkdtemp(dir) != nullptr);
    g_dir = dir;
    assert(setenv("XDG_STATE_HOME", (g_dir + "/state").c_str(), 1) == 0);
    assert(system(("mkdir -p " + g_dir + "/state/nxs/capture").c_str()) == 0);
    write_file(g_dir + "/graph-cam9.nxs", "graph image");
    write_file(g_dir + "/i2c-7", "");
    g_port.reset(g_dir + "/port-cam9.log");
    record("A");
    record("B");
    assert(nxs_frames_load(NXS_TESTFRAMES_PATH, nullptr) == 0);

    test_a_lone_open_parks_every_camera_and_opens_behind_the_closed_gate();
    test_a_lone_open_waits_out_another_programs_hold_of_the_bus();
    test_a_lone_open_whose_bus_stays_held_past_the_starts_wait_names_the_bus();
    test_two_links_that_open_at_once_share_one_closing_of_the_gate_and_start_so_again();
    test_a_link_that_opens_while_another_processs_link_streams_rejoins_the_port();
    for (int round = 0; round < 20; round++) {
        test_a_link_that_left_for_a_rejoin_opens_behind_its_closing_on_lanes_with_no_rest();
    }
    test_a_link_that_opens_while_another_process_streams_the_same_link_is_refused_before_any_switch();
    test_two_pipelines_whose_records_stand_before_their_starts_share_one_closing_of_the_gate();
    test_a_closed_session_holds_no_other_programs_start_off_while_its_program_lives();
    test_a_close_beside_a_held_bus_ends_within_one_wait();
    test_a_program_that_closes_and_opens_its_links_in_threads_is_refused_nothing();
    test_a_start_that_comes_while_the_closer_opens_the_gate_waits_for_it_then_rejoins_the_port();
    test_two_links_that_open_at_once_in_threads_under_a_noted_hold_share_one_closing_of_the_gate();

    printf("test_port_start: all passed\n");

    return 0;
}
