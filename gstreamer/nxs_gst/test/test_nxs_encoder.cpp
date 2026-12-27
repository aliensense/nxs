// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

// The encoder program (`nxs-encoder`) on `nxssrc` over a served link, whose
// owner is the test's (`FakeOwner`), its output's listener bound where
// libnxs's attach looks. The program serves its pipeline's last buffers as
// the stream it is named, whatever element made them, so the test pipeline
// ends in the link's own caps, which a build machine with no encoder holds:
// a copy seat reads each frame whole at the bytes its FRAME names, with its
// camera frame's stamp and exposure, also behind an element that moves the
// presentation times and the segment together as x264enc does (`nxsminpts`,
// the test's own); a buffer whose presentation time no buffer of `nxssrc`
// carried is not served and is said once; an encoded frame names its camera
// frame's realtime stamp and number, so a camera frame the encoder did not
// take is a gap in the numbers; a device seat is
// refused with the line that names a copy seat; and a frame past its slot is
// not served and the program says one line with both numbers. Under a
// holder the program reports open once its pipeline plays, then the buffers
// it served once a second. On a link nobody serves, `nxssrc` opens the link
// alone, and each frame names the session's own frame at its realtime stamp.
// The elements this machine's GStreamer holds are said first.

#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <string>
#include <vector>

#include <gst/gst.h>

#include <redbrain/nxs/ConsumerSession.h>

#include <frames_port/FramesReport.h>

#include "FakePort.h"

namespace {

constexpr const char *NODE = "enc";
constexpr const char *OUTPUT = "encoded";
/// The served link: its port, its link, and the bus whose lock the mark of the port's verdict takes.
constexpr const char *PORT = "cam9";
constexpr const char *LINK = "A";
constexpr const char *BUS = "/dev/i2c-nxs-gst-test";
/// The owner's pace: 50 frames a second, 128 frames an act, each stating the capture stack's exposure.
constexpr uint64_t PERIOD_NS = 20000000ULL;
constexpr uint32_t FRAMES = 128;
constexpr uint64_t EXPOSURE_NS = 4000000ULL;
/// How long one wait for a frame or a line lasts.
constexpr uint64_t WAIT_NS = 2000000000ULL;
constexpr int WAIT_MS = 5000;
constexpr int BACKLOG = 16;
/// The waits a seat gives the program's start.
constexpr int STARTS = 8;
/// The elements the tests run, and the ones the shipped hosts' CPU rows name, which the test says it holds or lacks.
constexpr const char *RUN[] = {"nxssrc", "videorate", "nxsminpts"};
constexpr const char *SAID[] = {"jpegenc", "x264enc", "openh264enc", "h264parse", "videoconvert"};
/// 8 by 4 frames: mono8's are 32 bytes, rgb8's 96; the NV12 image is 48 bytes, so the slot is 64.
constexpr uint32_t WIDTH = 8;
constexpr uint32_t HEIGHT = 4;
constexpr size_t MONO8_BYTES = 32;
/// A rate under the link's 50 fps: videorate stamps its own presentation times.
constexpr const char *RESTAMPED = " ! videorate ! video/x-raw,framerate=10/1";
/// The test's element that moves the presentation times and the segment together, as x264enc does.
constexpr const char *MOVED = " ! nxsminpts";
/// 50 ms on each buffer, over two of the owner's periods: the pipeline cannot take every camera frame.
constexpr const char *SLOW = " ! identity sleep-time=50000";

/// The program as the test started it: its process, its output and the listener it was handed.
struct Program {
    pid_t pid;
    int out;
    int listener;
    std::string path;
};

std::string g_dir;
std::string g_store;
nxs_gst::FakeOwner g_owner;

void write_file(const std::string &path, const std::string &text) {
    const std::string dir = path.substr(0, path.rfind('/'));
    assert(g_mkdir_with_parents(dir.c_str(), 0755) == 0);
    FILE *const fh = fopen(path.c_str(), "w");
    assert(fh != nullptr);
    assert(fputs(text.c_str(), fh) >= 0);
    fclose(fh);
}

/// The link up as `nxs up` leaves it, free-running: its record, and its port's verdict in its Context.
void link_up() {
    write_file(g_store + "/capture/" + PORT + "-" + LINK,
               "width=8\nheight=4\nfps_num=50\nfps_den=1\npaced=1\nframes_depth=2\ntriggered=0\n");
    int err = 0;
    nxs_context *const ctx = nxs_context_open(PORT, &err);
    assert(ctx != nullptr);
    assert(nxs_port_mark(ctx, BUS, NXS_CONTEXT_UP) == 0);
    nxs_context_close(ctx);
}

/// The pipeline's source on the link: its capture file as `nxs compose` writes it, in `format`.
std::string link_source(const char *const format) {
    const std::string path = g_dir + "/capture-" + PORT + "-" + LINK + "-" + format;
    write_file(path, std::string("port=") + PORT + "\nlink=" + LINK + "\ncamera=test,cam\nformat=" + format
                     + "\nframes=" + NXS_TESTFRAMES_PATH + "\nresource=0\n");

    return "nxssrc capture=" + path;
}

/// The link's owner serves one act of `format` frames to one copy seat.
void serve(const uint32_t format) {
    g_owner.expose(EXPOSURE_NS);
    assert(g_owner.start(g_store + "/frames/" + PORT + "-" + LINK, std::string(PORT) + "/" + LINK, PERIOD_NS,
                         {{.format = format, .width = WIDTH, .height = HEIGHT, .frames = FRAMES, .seats = 1,
                           .gap_ns = 0, .device_seats = 0}})
           == 0);
}

/// The output's socket path: `<state store>/frames/<node>-<output>`.
std::string socket_path() {
    const std::string frames = g_store + "/frames";
    assert(g_mkdir_with_parents(frames.c_str(), 0700) == 0);

    return frames + "/" + NODE + "-" + OUTPUT;
}

/// Start the program on `pipeline`, handed a listener bound as its start binds one, and `holder` as its holder's
/// descriptor where it is one.
Program start(const std::string &pipeline, const int holder = -1) {
    Program program{.pid = -1, .out = -1, .listener = socket(AF_UNIX, SOCK_SEQPACKET, 0), .path = socket_path()};
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    snprintf(address.sun_path, sizeof(address.sun_path), "%s", program.path.c_str());
    unlink(address.sun_path);
    assert(program.listener >= 0);
    assert(bind(program.listener, reinterpret_cast<sockaddr *>(&address), sizeof(address)) == 0);
    assert(listen(program.listener, BACKLOG) == 0);
    int lines[2];
    assert(pipe(lines) == 0);
    program.pid = fork();
    if (program.pid == 0) {
        dup2(lines[1], STDOUT_FILENO);
        close(lines[0]);
        close(lines[1]);
        if (holder >= 0) {
            setenv(NXS_CONSUMER_FD, std::to_string(holder).c_str(), 1);
        }
        const std::string fd = std::to_string(program.listener);
        execl(NXS_ENCODER_PATH, "nxs-encoder", "--frames-fd", fd.c_str(), NODE, OUTPUT, "mjpeg", pipeline.c_str(),
              nullptr);
        _exit(127);
    }
    close(lines[1]);
    program.out = lines[0];

    return program;
}

/// The program's output read until it holds `part` or ends, `text` holding what was read before.
void read_until(const Program &program, const char *const part, std::string &text) {
    pollfd ready{.fd = program.out, .events = POLLIN, .revents = 0};
    while ((part == nullptr || text.find(part) == std::string::npos) && poll(&ready, 1, WAIT_MS) == 1) {
        char chunk[256];
        const ssize_t n = read(program.out, chunk, sizeof(chunk));
        if (n <= 0) {
            break;
        }
        text.append(chunk, static_cast<size_t>(n));
    }
}

/// The line of `text` that holds `part`, empty where none does.
std::string line_of(const std::string &text, const char *const part) {
    const size_t at = text.find(part);
    if (at == std::string::npos) {
        return "";
    }
    const size_t from = text.rfind('\n', at);
    const size_t to = text.find('\n', at);

    return text.substr(from == std::string::npos ? 0 : from + 1, to == std::string::npos ? to : to - from - 1);
}

/// The program's lines until one holds `part`, that line; empty where none comes within the wait.
std::string said(const Program &program, const char *const part) {
    std::string text;
    read_until(program, part, text);

    return line_of(text, part);
}

/// End the program as a signal does, then its link's owner: its exit status, and the lines it said meanwhile.
int stop(Program &program, std::string &rest) {
    kill(program.pid, SIGTERM);
    int status = 0;
    assert(waitpid(program.pid, &status, 0) == program.pid);
    read_until(program, nullptr, rest);
    close(program.out);
    close(program.listener);
    unlink(program.path.c_str());
    g_owner.stop();

    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

int stop(Program &program) {
    std::string rest;

    return stop(program, rest);
}

/// The first answer of a seat's wait past the program's start, which reads GStreamer's registry first.
int first(nxs_frames *const frames, nxs_frame &frame) {
    int rc = -ETIMEDOUT;
    for (int wait = 0; wait < STARTS && rc == -ETIMEDOUT; wait++) {
        rc = nxs_frames_next(frames, WAIT_NS, &frame);
    }

    return rc;
}

nxs_frames *attach(const uint32_t memory) {
    int err = 0;
    nxs_frames *const frames = nxs_frames_attach(NODE, OUTPUT, memory, &err);
    assert(frames != nullptr && err == 0);

    return frames;
}

/// Whether `image` is the owner's frame `frame` encodes: each byte is that frame's index, at the stamp it was served.
bool owners_frame(const std::vector<uint8_t> &image, const nxs_frame &frame) {
    for (const uint8_t byte: image) {
        if (byte != image[0]) {
            return false;
        }
    }

    return frame.timestamp_ns == g_owner.stamp_of(image[0]);
}

/// How often `part` stands in `text`.
size_t count_of(const std::string &text, const char *const part) {
    size_t count = 0;
    for (size_t at = text.find(part); at != std::string::npos; at = text.find(part, at + 1)) {
        count++;
    }

    return count;
}

/// A copy seat on the program over `pipeline` reads three frames whole, each the owner's at its stamp and exposure.
void reads_each_frame_whole(const std::string &pipeline) {
    serve(NXS_FRAME_MONO8);
    Program program = start(pipeline);
    nxs_frames *const frames = attach(NXS_FRAMES_COPIES);
    nxs_frame frame{};
    assert(first(frames, frame) == -ESTALE);
    for (int i = 0; i < 3; i++) {
        assert(nxs_frames_next(frames, WAIT_NS, &frame) == 0);
        assert(frame.format == NXS_FRAME_MJPEG && frame.width == WIDTH && frame.height == HEIGHT && frame.fd == -1);
        size_t bytes = 0;
        assert(nxs_frame_bytes(frames, &frame, &bytes) == 0 && bytes == MONO8_BYTES);
        std::vector<uint8_t> image(bytes);
        assert(nxs_frame_copy(frames, &frame, image.data(), image.size() - 1) == -EINVAL);
        assert(nxs_frame_copy(frames, &frame, image.data(), image.size()) == 0);
        // Every byte of the owner's frame is its index: the copy is that frame, at its stamp and exposure.
        assert(owners_frame(image, frame));
        assert(frame.exposure_ns == EXPOSURE_NS);
        assert(nxs_frame_release(frames, &frame) == 0);
    }
    nxs_frames_close(frames);
    assert(said(program, "frames served at") == "enc/encoded: frames served at " + program.path +
                                                 " (mjpeg 8x4, 8 seats)");
    assert(stop(program) == 0);
}

void test_a_copy_seat_reads_each_frame_whole_with_its_camera_frames_stamp_and_exposure() {
    reads_each_frame_whole(link_source("mono8"));
    printf("test_a_copy_seat_reads_each_frame_whole_with_its_camera_frames_stamp_and_exposure: PASSED\n");
}

void test_a_frame_an_element_moves_with_its_segment_keeps_its_camera_frames_stamp() {
    reads_each_frame_whole(link_source("mono8") + MOVED);
    printf("test_a_frame_an_element_moves_with_its_segment_keeps_its_camera_frames_stamp: PASSED\n");
}

void test_a_frame_no_buffer_of_nxssrc_carried_the_presentation_time_of_is_not_served_and_said_once() {
    serve(NXS_FRAME_MONO8);
    Program program = start(link_source("mono8") + RESTAMPED);
    nxs_frames *const frames = attach(NXS_FRAMES_COPIES);
    constexpr const char *UNSTAMPED = "carries a presentation time no buffer of nxssrc carried";
    std::string text;
    read_until(program, UNSTAMPED, text);
    assert(line_of(text, UNSTAMPED) == "enc: an encoded frame carries a presentation time no buffer of nxssrc "
                                       "carried, so it and every other such frame are not served");
    nxs_frames_close(frames);
    assert(stop(program, text) == 0);
    assert(count_of(text, UNSTAMPED) == 1 && line_of(text, "carried no camera frame's stamp") != "");
    printf("test_a_frame_no_buffer_of_nxssrc_carried_the_presentation_time_of_is_not_served_and_said_once: "
           "PASSED\n");
}

void test_an_encoded_frame_names_its_camera_frames_realtime_stamp_and_number_and_a_frame_not_taken_is_a_gap() {
    serve(NXS_FRAME_MONO8);
    Program program = start(link_source("mono8") + SLOW);
    nxs_frames *const frames = attach(NXS_FRAMES_COPIES);
    nxs_frame frame{};
    assert(first(frames, frame) == -ESTALE);
    uint64_t last = 0;
    for (int i = 0; i < 3; i++) {
        assert(nxs_frames_next(frames, WAIT_NS, &frame) == 0);
        std::vector<uint8_t> image(MONO8_BYTES);
        assert(nxs_frame_copy(frames, &frame, image.data(), image.size()) == 0 && owners_frame(image, frame));
        int64_t realtime_ns = 0;
        uint64_t number = 0;
        assert(nxs_frame_origin_of(frames, &frame, &realtime_ns, &number) == 0);
        // The owner's frame `image[0]`, at the realtime stamp its FRAME named, to the nanosecond.
        assert(number == image[0] && realtime_ns == g_owner.realtime_of(number) && realtime_ns != 0);
        // The pipeline takes one buffer in 50 ms of the owner's 20: the camera frames between are a gap.
        assert(i == 0 || number >= last + 2);
        last = number;
        assert(nxs_frame_release(frames, &frame) == 0);
    }
    assert(nxs_frame_origin_of(frames, &frame, nullptr, &last) == -EINVAL);
    nxs_frames_close(frames);
    assert(stop(program) == 0);
    printf("test_an_encoded_frame_names_its_camera_frames_realtime_stamp_and_number_and_a_frame_not_taken_is_a_gap: "
           "PASSED\n");
}

void test_a_device_seat_is_refused_with_the_line_that_names_a_copy_seat() {
    serve(NXS_FRAME_MONO8);
    Program program = start(link_source("mono8"));
    nxs_frames *const frames = attach(NXS_FRAMES_DEVICE);
    nxs_frame frame{};
    assert(first(frames, frame) == -ENOTSUP);
    nxs_refusal why{};
    nxs_frames_last_refusal(&why);
    assert(strstr(why.reason, "take a copy seat") != nullptr);
    nxs_frames_close(frames);
    assert(stop(program) == 0);
    printf("test_a_device_seat_is_refused_with_the_line_that_names_a_copy_seat: PASSED\n");
}

void test_a_frame_past_its_slot_is_not_served_and_said_once_with_both_numbers() {
    serve(NXS_FRAME_RGB8);
    Program program = start(link_source("rgb8"));
    nxs_frames *const frames = attach(NXS_FRAMES_COPIES);
    const std::string line = said(program, "passes its slot's");
    assert(line == "enc/encoded: an encoded frame of 96 bytes passes its slot's 64 bytes, and no frame past its "
                   "slot is served");
    // No frame reaches the seat: its wait ends with none, or with the owner's end.
    nxs_frame frame{};
    int rc = -ESTALE;
    while (rc == -ESTALE) {
        rc = nxs_frames_next(frames, WAIT_NS, &frame);
    }
    assert(rc == -ETIMEDOUT || rc == -EPIPE);
    nxs_frames_close(frames);
    assert(stop(program) == 0);
    printf("test_a_frame_past_its_slot_is_not_served_and_said_once_with_both_numbers: PASSED\n");
}

/// The next report on the holder's end `fd` within the wait, false where none came whole.
bool next_report(const int fd, nxs_consumer_report_record &out) {
    pollfd ready{.fd = fd, .events = POLLIN, .revents = 0};

    return poll(&ready, 1, WAIT_MS) == 1 && recv(fd, &out, sizeof(out), MSG_WAITALL) == sizeof(out);
}

void test_under_a_holder_the_program_reports_open_once_its_pipeline_plays_then_the_buffers_it_served() {
    serve(NXS_FRAME_MONO8);
    int pair[2];
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, pair) == 0);
    Program program = start(link_source("mono8"), pair[1]);
    close(pair[1]);
    nxs_frames *const frames = attach(NXS_FRAMES_COPIES);
    nxs_frame frame{};
    assert(first(frames, frame) == -ESTALE);
    nxs_consumer_report_record report{};
    assert(next_report(pair[0], report) && memcmp(report.magic, "NXCR", 4) == 0);
    assert(report.open == 1 && report.error == 0 && report.count == 0);
    // The owner serves 50 frames a second: the first count a period later has moved.
    assert(next_report(pair[0], report) && report.open == 1 && report.count > 0);
    nxs_frames_close(frames);
    assert(stop(program) == 0);
    close(pair[0]);
    printf("test_under_a_holder_the_program_reports_open_once_its_pipeline_plays_then_the_buffers_it_served: "
           "PASSED\n");
}

int64_t realtime_now_ns() {
    timespec ts{};
    clock_gettime(CLOCK_REALTIME, &ts);

    return static_cast<int64_t>(ts.tv_sec) * 1000000000LL + ts.tv_nsec;
}

void test_a_link_nobody_serves_is_opened_alone_and_each_frame_names_the_sessions_own_frame() {
    // No owner serves the link: nxssrc opens it alone on the test frame library, which paces frames as a camera does.
    Program program = start(link_source("mono8"));
    nxs_frames *const frames = attach(NXS_FRAMES_COPIES);
    nxs_frame frame{};
    assert(first(frames, frame) == -ESTALE);
    uint64_t last = 0;
    for (int i = 0; i < 3; i++) {
        assert(nxs_frames_next(frames, WAIT_NS, &frame) == 0 && frame.format == NXS_FRAME_MJPEG);
        int64_t realtime_ns = 0;
        uint64_t number = 0;
        assert(nxs_frame_origin_of(frames, &frame, &realtime_ns, &number) == 0);
        // The session's own frame, stamped on the realtime clock as a camera node publishes it: within the wait.
        const int64_t now = realtime_now_ns();
        assert(realtime_ns <= now && now - realtime_ns < static_cast<int64_t>(WAIT_NS));
        assert(i == 0 || number > last);
        last = number;
        assert(nxs_frame_release(frames, &frame) == 0);
    }
    nxs_frames_close(frames);
    assert(stop(program) == 0);
    printf("test_a_link_nobody_serves_is_opened_alone_and_each_frame_names_the_sessions_own_frame: PASSED\n");
}

/// Whether this machine's GStreamer holds the element `name`.
bool holds(const char *const name) {
    GstElementFactory *const factory = gst_element_factory_find(name);
    if (factory == nullptr) {
        return false;
    }
    gst_object_unref(factory);

    return true;
}

} // namespace

int main(int argc, char **argv) {
    char dir[] = "/tmp/nxs-encoder-test-XXXXXX";
    assert(g_mkdtemp(dir) != nullptr);
    g_dir = dir;
    // The link's record, its port's Context and both sockets in a store of the test's own.
    assert(setenv("XDG_STATE_HOME", (g_dir + "/state").c_str(), 1) == 0);
    // The tool's holder makes the run directory, the operator's alone, before any claim.
    assert(g_mkdir_with_parents((g_dir + "/state/nxs/run").c_str(), 0700) == 0);
    char store[256]{};
    assert(nxs::cam::state_store_dir(store, sizeof(store)) == 0);
    g_store = store;
    gst_init(&argc, &argv);
    for (const char *const name: SAID) {
        printf("test_nxs_encoder: this machine's GStreamer %s %s\n", holds(name) ? "holds" : "lacks", name);
    }
    // nxssrc and nxsminpts are this build's; videorate is GStreamer's base plugins', which the element's build needs.
    for (const char *const name: RUN) {
        assert(holds(name));
    }
    link_up();
    test_a_copy_seat_reads_each_frame_whole_with_its_camera_frames_stamp_and_exposure();
    test_a_frame_an_element_moves_with_its_segment_keeps_its_camera_frames_stamp();
    test_a_frame_no_buffer_of_nxssrc_carried_the_presentation_time_of_is_not_served_and_said_once();
    test_an_encoded_frame_names_its_camera_frames_realtime_stamp_and_number_and_a_frame_not_taken_is_a_gap();
    test_a_device_seat_is_refused_with_the_line_that_names_a_copy_seat();
    test_a_frame_past_its_slot_is_not_served_and_said_once_with_both_numbers();
    test_under_a_holder_the_program_reports_open_once_its_pipeline_plays_then_the_buffers_it_served();
    test_a_link_nobody_serves_is_opened_alone_and_each_frame_names_the_sessions_own_frame();
    printf("nxs-encoder: all tests passed\n");

    return 0;
}
