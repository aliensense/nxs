// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

// nxssrc in a pipeline over the test frame library, which hands paced
// frames of known stamps: the caps from the link's capture file and record,
// each buffer's PTS the frame's stamp under the link's law on the pipeline's
// clock, the frame's own stamp in the reference timestamp meta, the frame's
// rows packed to the caps' strides for every sink, EOS
// at the stream's end, the refusals at start, and the report of the taker of
// a passive node's control events on the bus. The taker is the test's fake,
// which the element's calls bind to in place of the camera library's. The
// session is on record while it runs, and a link another live process holds
// is refused. Downstream's caps choose the memory: one that names a device
// memory gets each frame's dmabuf, or the descriptor of the device memory the
// frame library names (the test library names a kind of its own), and the
// frame is the buffer's until the pipeline drops it; any other gets a copy.
// A silent first session restarts the port's output once where its
// capture file names a restart, and a session that takes frames from its open
// beside another link's restarts nothing. Where the file names a lone start,
// the session opens behind the port's gate, its camera parked, and a port
// another process streams the link on is refused before any switch. A link
// that starts beside another link's stream has that session rejoin the port, once the pipeline gave
// back every frame it carries: one that holds a carried frame stays, and the start is refused. The gate and the
// camera are the test's fake port, which the element's executor calls bind
// to on Linux, where a bus the file names opens.

#include <assert.h>
#include <dlfcn.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <gst/allocators/allocators.h>
#include <gst/gst.h>
#include <gst/video/video.h>

#include <redbrain/nxs/FrameConsumer.h>
#include <redbrain/nxs/PortStart.h>

#include "FakeEvents.h"
#include "FakePort.h"

namespace {

constexpr const char *PORT = "cam9";
/// A port whose Context no owner ever wrote.
constexpr const char *UNOWNED = "cam8";
/// The bus whose lock the test's mark of the port's verdict takes.
constexpr const char *BUS = "/dev/i2c-nxs-gst-test";
constexpr uint64_t PERIOD_NS = 20000000ULL;
constexpr uint32_t FRAMES = 15;
constexpr uint64_t READOUT_NS = 1000000ULL;
/// The longest quiet on a pipeline's bus: past a lone start's wait for a link it asked to rejoin (`START_WAIT_NS`).
constexpr GstClockTime END_WAIT = 20 * GST_SECOND;
/// The bracket's error and the scheduler's: a PTS within this of the stamp's own reckoning.
constexpr int64_t SLACK_NS = 200000;
constexpr int64_t NS_PER_S = 1000000000LL;
/// The device memory kind the test frame library names where a record asks it to.
constexpr const char *KIND = "TESTFRAMES";
/// The caps feature of the test library's kind, and of a plain dmabuf.
constexpr const char *KIND_MEMORY = "memory:TESTFRAMES";
constexpr const char *DMABUF = "memory:DMABuf";

/// The descriptor the test frame library hands for each frame of a named memory kind.
struct Descriptor {
    uint64_t index;
    int32_t fd;
    uint32_t format;
};

/**
 * @brief   One buffer as the probe saw it: PTS, duration, index, reference
 *          timestamp, bytes, its video meta's stride and chroma offset (0 for none),
 *          its memories, the dmabuf of its first (-1 for none) and whether
 *          that one is read-only.
 */
struct Seen {
    GstClockTime pts;
    GstClockTime duration;
    uint64_t offset;
    uint64_t stamp;
    std::string stamp_caps;
    std::vector<uint8_t> bytes;
    gint stride;
    gsize chroma_offset;
    guint memories;
    int dmabuf;
    bool readonly;
};

/**
 * @brief   What a pipeline's run left: its buffers, its caps, its end, what
 *          it said, the pipeline's clock, the latency its source answers at
 *          the end and the buffers seen at each latency message it posted.
 */
struct Run {
    std::vector<Seen> buffers;
    std::string caps;
    std::string caps_last;
    bool eos;
    std::string error;
    std::vector<std::string> said;
    std::string record;
    std::string record_after;
    std::string record_last;
    std::string claim;
    std::string claim_after;
    GstClockTime base;
    int64_t clock_offset_ns;
    GstClockTime latency;
    std::vector<size_t> latency_at;
};

nxs_gst::FakeEvents g_events;
nxs_gst::FakePort g_port;
#ifdef __linux__
nxs_gst::FakeOwner g_owner;
#endif

std::string g_dir;
std::vector<std::string> g_lines;
/// Each source prints its line from its own streaming thread: two sources in one pipeline print at once.
std::mutex g_lines_lock;
/// The session record the probe reads at the first buffer and at the last, none where empty.
std::string g_watched;
/// The claim whose holder the probe reads at the first buffer, none where empty.
std::string g_claimed;
/// The buffers the probe keeps a reference to, the first `g_keep` it sees, until the element warns.
guint g_keep = 0;
std::vector<GstBuffer *> g_kept;
/// Whether the buffers kept outlive the run, until the next run's first buffer, after its record is read.
bool g_carry = false;
/// The buffers a pipeline's second source, `src2`, handed on in its run.
std::atomic<size_t> g_second{0};
/// The buffer at which the probe replaces the record `g_retime_path` with `g_retime_text`, by rename; 0 for none.
size_t g_retime_at = 0;
std::string g_retime_path;
std::string g_retime_text;
/// Whether the probe forks a child that never execs at the run's first buffer, and that child's pid.
bool g_fork = false;
pid_t g_forked = 0;

int64_t monotonic_ns() {
    timespec ts{};
    clock_gettime(CLOCK_MONOTONIC, &ts);

    return static_cast<int64_t>(ts.tv_sec) * NS_PER_S + ts.tv_nsec;
}

void write_file(const std::string &path, const std::string &text) {
    const std::string dir = path.substr(0, path.rfind('/'));
    assert(g_mkdir_with_parents(dir.c_str(), 0755) == 0);
    FILE *const fh = fopen(path.c_str(), "w");
    assert(fh != nullptr);
    assert(fputs(text.c_str(), fh) >= 0);
    fclose(fh);
}

/**
 * @brief   The link's record as `nxs up` leaves it, with the test library's
 *          pace keys.
 * @param   port     The port.
 * @param   link     The link.
 * @param   passive  Name the head's image and node, as a host that gives the
 *                   head a passive node writes them.
 * @param   frames   The frames before the stream ends.
 * @param   more     Keys after the record's own.
 */
void record(const char *const port, const char *const link, const bool passive = false,
            const uint32_t frames = FRAMES, const std::string &more = "") {
    write_file(g_dir + "/state/nxs/capture/" + port + "-" + link,
               "width=8\nheight=4\nfps_num=50\nfps_den=1\npaced=1\nframe_count=" + std::to_string(frames)
               + "\nframes_depth=2\ntriggered=1\nreadout_delay_ns=" + std::to_string(READOUT_NS) + "\n"
               + (passive ? "image=/lib/nxs/head.img\nsubdev=/dev/v4l-subdev3\n" : "") + more);
}

/// The link's capture file as `nxs compose` writes it, `more` its keys after the link's own.
std::string capture_file(const char *const port, const char *const link, const char *const format = "mono8",
                         const std::string &more = "") {
    const std::string path = g_dir + "/capture-" + port + "-" + link;
    write_file(path, std::string("port=") + port + "\nlink=" + link + "\ncamera=test,cam\nformat=" + format
                     + "\nframes=" + NXS_TESTFRAMES_PATH + "\nresource=0\n" + more);

    return path;
}

/// The port's verdict in its Context, as the owner marks it.
void mark(const uint8_t verdict) {
    int err = 0;
    nxs_context *const ctx = nxs_context_open(PORT, &err);
    assert(ctx != nullptr);
    assert(nxs_port_mark(ctx, BUS, verdict) == 0);
    nxs_context_close(ctx);
}

/// The reference timestamp `buffer` carries, and the name of its caps.
void reference_stamp(GstBuffer *const buffer, Seen &seen) {
    gpointer state = nullptr;
    const GstMetaInfo *const kind = gst_reference_timestamp_meta_get_info();
    while (GstMeta *const meta = gst_buffer_iterate_meta(buffer, &state)) {
        if (meta->info == kind) {
            const auto *const stamp = reinterpret_cast<GstReferenceTimestampMeta *>(meta);
            seen.stamp = stamp->timestamp;
            seen.stamp_caps = gst_structure_get_name(gst_caps_get_structure(stamp->reference, 0));
        }
    }
}

/// The buffer's memories, the dmabuf of its first and the layout its video meta states.
void memory_of(GstBuffer *const buffer, Seen &seen) {
    seen.memories = gst_buffer_n_memory(buffer);
    GstMemory *const memory = gst_buffer_peek_memory(buffer, 0);
    seen.readonly = GST_MEMORY_IS_READONLY(memory);
    if (gst_is_dmabuf_memory(memory)) {
        seen.dmabuf = gst_dmabuf_memory_get_fd(memory);
    }
    if (const GstVideoMeta *const video = gst_buffer_get_video_meta(buffer); video != nullptr) {
        seen.stride = video->stride[0];
        seen.chroma_offset = video->n_planes > 1 ? video->offset[1] : 0;
    }
}

/// The buffers the probe kept, given back to the pipeline.
void drop_kept() {
    for (GstBuffer *const buffer: g_kept) {
        gst_buffer_unref(buffer);
    }
    g_kept.clear();
    g_keep = 0;
}

/// The line of the process that holds the claim `name`, empty where it is free.
std::string claim_line(const std::string &name) {
    char holder[NXS_CLAIM_LINE_LEN]{};
    const int claim = nxs_claim_take(name.c_str(), "probe", holder, sizeof(holder));
    if (claim >= 0) {
        assert(nxs_claim_release(claim) == 0);
        return "";
    }
    assert(claim == -EBUSY);

    return holder;
}

/**
 * @brief   A process that holds the test port's claim of `link` until the
 *          test ends it, in the line `<head> (pid N)` of its own pid, as a
 *          camera node's start takes it.
 */
pid_t claimant(const char *const link, const std::string &head) {
    int ready[2];
    assert(pipe(ready) == 0);
    const pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        // The claimant holds no output of the test's, so a failed assert's run ends without it.
        close(STDOUT_FILENO);
        close(STDERR_FILENO);
        close(ready[0]);
        // An empty head writes no line, as a taker does between its truncate and its write.
        const std::string line = head.empty() ? "" : head + " (pid " + std::to_string(getpid()) + ")";
        char holder[NXS_CLAIM_LINE_LEN]{};
        if (nxs_claim_take((std::string(PORT) + "-" + link).c_str(), line.c_str(), holder, sizeof(holder)) < 0
            || write(ready[1], "1", 1) != 1) {
            _exit(1);
        }
        while (true) {
            pause();
        }
    }
    close(ready[1]);
    char taken = 0;
    assert(read(ready[0], &taken, 1) == 1);
    close(ready[0]);

    return pid;
}

/// The session record the probe watches, empty where none stands.
std::string watched_record() {
    gchar *text = nullptr;
    std::string record = g_file_get_contents(g_watched.c_str(), &text, nullptr, nullptr) ? text : "";
    g_free(text);

    return record;
}

GstPadProbeReturn on_buffer(GstPad *const pad, GstPadProbeInfo *const info, gpointer const data) {
    auto &run = *static_cast<Run *>(data);
    GstBuffer *const buffer = GST_PAD_PROBE_INFO_BUFFER(info);
    Seen seen{.pts = GST_BUFFER_PTS(buffer), .duration = GST_BUFFER_DURATION(buffer),
              .offset = GST_BUFFER_OFFSET(buffer), .stamp = 0, .stamp_caps = "",
              .bytes = std::vector<uint8_t>(gst_buffer_get_size(buffer)), .stride = 0, .chroma_offset = 0,
              .memories = 0, .dmabuf = -1, .readonly = false};
    assert(gst_buffer_extract(buffer, 0, seen.bytes.data(), seen.bytes.size()) == seen.bytes.size());
    memory_of(buffer, seen);
    reference_stamp(buffer, seen);
    if (g_kept.size() < g_keep) {
        g_kept.push_back(gst_buffer_ref(buffer));
    }
    run.buffers.push_back(seen);
    if (g_retime_at != 0 && run.buffers.size() == g_retime_at) {
        // The record's writers replace it whole, as `nxs set fps=` does.
        write_file(g_retime_path + ".new", g_retime_text);
        assert(rename((g_retime_path + ".new").c_str(), g_retime_path.c_str()) == 0);
    }
    if (!g_watched.empty()) {
        run.record_last = watched_record();
    }
    if (run.buffers.size() == 1 && !g_claimed.empty()) {
        run.claim = claim_line(g_claimed);
    }
    if (run.buffers.size() == 1 && g_fork) {
        g_fork = false;
        g_forked = fork();
        assert(g_forked >= 0);
        if (g_forked == 0) {
            // The child holds no output of the test's and runs nothing of the pipeline's.
            close(STDOUT_FILENO);
            close(STDERR_FILENO);
            while (true) {
                pause();
            }
        }
    }
    if (run.buffers.size() == 1 && !g_watched.empty()) {
        run.record = watched_record();
        if (g_carry && g_keep == 0) {
            g_carry = false;
            drop_kept();
            run.record_after = watched_record();
            run.claim_after = g_claimed.empty() ? "" : claim_line(g_claimed);
        }
    }
    if (GstCaps *const caps = gst_pad_get_current_caps(pad); caps != nullptr) {
        gchar *const text = gst_caps_to_string(caps);
        run.caps = run.caps.empty() ? text : run.caps;
        run.caps_last = text;
        g_free(text);
        gst_caps_unref(caps);
    }

    return GST_PAD_PROBE_OK;
}

/// One buffer of a pipeline's second source, counted.
GstPadProbeReturn on_second(GstPad *, GstPadProbeInfo *, gpointer) {
    g_second++;

    return GST_PAD_PROBE_OK;
}

/// The source's allocation query with the video meta in it as it leaves: a sink that reads strides.
GstPadProbeReturn reads_strides(GstPad *, GstPadProbeInfo *const info, gpointer) {
    if (GstQuery *const query = GST_PAD_PROBE_INFO_QUERY(info); GST_QUERY_TYPE(query) == GST_QUERY_ALLOCATION) {
        gst_query_add_allocation_meta(query, GST_VIDEO_META_API_TYPE, nullptr);
    }

    return GST_PAD_PROBE_OK;
}

/// The pipeline's clock against the monotonic one, read as the element reads it, and its base time.
void read_clock(GstElement *const pipeline, Run &out) {
    GstClock *const clock = gst_pipeline_get_clock(GST_PIPELINE(pipeline));
    out.clock_offset_ns = nxs::cam::clock_offset(
        monotonic_ns, [clock] { return static_cast<int64_t>(gst_clock_get_time(clock)); }).offset_ns;
    gst_object_unref(clock);
    out.base = gst_element_get_base_time(pipeline);
}

/// A warning's text, and an info's as `gst-launch-1.0` prints it: `INFO: `, then its debug text's last line.
std::string said(GstMessage *const message) {
    if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_INFO) {
        gchar *debug = nullptr;
        gst_message_parse_info(message, nullptr, &debug);
        const std::string text = debug != nullptr ? debug : "";
        g_free(debug);

        return "INFO: " + text.substr(text.rfind('\n') + 1);
    }
    GError *text = nullptr;
    gst_message_parse_warning(message, &text, nullptr);
    std::string line = text->message;
    g_error_free(text);

    return line;
}

/// The pipeline's end, EOS or the error's message, each message within `quiet`, and what it said: a warning drops the kept buffers.
void wait_end(GstElement *const pipeline, Run &out, const GstClockTime quiet) {
    GstBus *const bus = gst_element_get_bus(pipeline);
    const auto kinds = static_cast<GstMessageType>(GST_MESSAGE_EOS | GST_MESSAGE_ERROR | GST_MESSAGE_WARNING
                                                   | GST_MESSAGE_INFO);
    GstMessage *message = nullptr;
    while ((message = gst_bus_timed_pop_filtered(bus, quiet, kinds)) != nullptr) {
        const GstMessageType kind = GST_MESSAGE_TYPE(message);
        if (kind == GST_MESSAGE_EOS) {
            out.eos = true;
        } else if (kind == GST_MESSAGE_ERROR) {
            GError *failed = nullptr;
            gst_message_parse_error(message, &failed, nullptr);
            out.error = failed->message;
            g_error_free(failed);
        } else {
            out.said.push_back(said(message));
            drop_kept();
        }
        gst_message_unref(message);
        if (kind == GST_MESSAGE_EOS || kind == GST_MESSAGE_ERROR) {
            break;
        }
    }
    gst_object_unref(bus);
}

/// The buffers the probe has seen as the source posts a latency message, from the thread that posts it.
GstBusSyncReply on_latency(GstBus *, GstMessage *const message, gpointer const data) {
    if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_LATENCY && strcmp(GST_MESSAGE_SRC_NAME(message), "src") == 0) {
        auto &run = *static_cast<Run *>(data);
        run.latency_at.push_back(run.buffers.size());
    }

    return GST_BUS_PASS;
}

/// The latency the source answers, its minimum: GST_CLOCK_TIME_NONE where the query is not answered.
GstClockTime latency_of(GstElement *const src) {
    GstQuery *const query = gst_query_new_latency();
    GstClockTime latency = GST_CLOCK_TIME_NONE;
    if (gst_element_query(src, query)) {
        gst_query_parse_latency(query, nullptr, &latency, nullptr);
    }
    gst_query_unref(query);

    return latency;
}

/**
 * @brief   Run `launch`, its source named `src`, until EOS, an error or
 *          `quiet` with no message: with `strides` downstream reads video metas.
 */
Run run(const std::string &launch, const bool strides = false, const GstClockTime quiet = END_WAIT) {
    Run out{.buffers = {}, .caps = "", .caps_last = "", .eos = false, .error = "", .said = {}, .record = "",
            .record_after = "", .record_last = "", .claim = "", .claim_after = "", .base = 0, .clock_offset_ns = 0,
            .latency = GST_CLOCK_TIME_NONE, .latency_at = {}};
    GError *error = nullptr;
    GstElement *const pipeline = gst_parse_launch(launch.c_str(), &error);
    assert(pipeline != nullptr && error == nullptr);
    GstElement *const src = gst_bin_get_by_name(GST_BIN(pipeline), "src");
    assert(src != nullptr);
    GstPad *const pad = gst_element_get_static_pad(src, "src");
    assert(gst_pad_add_probe(pad, GST_PAD_PROBE_TYPE_BUFFER, on_buffer, &out, nullptr) != 0);
    if (strides) {
        const auto query = static_cast<GstPadProbeType>(GST_PAD_PROBE_TYPE_QUERY_DOWNSTREAM | GST_PAD_PROBE_TYPE_PUSH);
        assert(gst_pad_add_probe(pad, query, reads_strides, nullptr, nullptr) != 0);
    }
    gst_object_unref(pad);
    if (GstElement *const second = gst_bin_get_by_name(GST_BIN(pipeline), "src2"); second != nullptr) {
        g_second = 0;
        GstPad *const second_pad = gst_element_get_static_pad(second, "src");
        assert(gst_pad_add_probe(second_pad, GST_PAD_PROBE_TYPE_BUFFER, on_second, nullptr, nullptr) != 0);
        gst_object_unref(second_pad);
        gst_object_unref(second);
    }
    GstBus *const bus = gst_element_get_bus(pipeline);
    gst_bus_set_sync_handler(bus, on_latency, &out, nullptr);
    if (gst_element_set_state(pipeline, GST_STATE_PLAYING) != GST_STATE_CHANGE_FAILURE) {
        read_clock(pipeline, out);
    }
    wait_end(pipeline, out, quiet);
    out.latency = latency_of(src);
    if (g_carry) {
        g_keep = 0;
    } else {
        drop_kept();
    }
    assert(gst_element_set_state(pipeline, GST_STATE_NULL) == GST_STATE_CHANGE_SUCCESS);
    gst_bus_set_sync_handler(bus, nullptr, nullptr, nullptr);
    gst_object_unref(bus);
    gst_object_unref(src);
    gst_object_unref(pipeline);

    return out;
}

void collect_line(const gchar *const text) {
    const std::lock_guard<std::mutex> lock(g_lines_lock);
    g_lines.emplace_back(text);
}

bool holds(const std::string &text, const char *const part) {
    return text.find(part) != std::string::npos;
}

/// A downstream that lists the device memory `feature` first and system memory after it, as `nvvidconv` does.
std::string lists(const char *const feature) {
    return std::string(" ! capsfilter caps=\"video/x-raw(") + feature + "); video/x-raw\"";
}

/// A caps filter of the memory `feature` alone, which forces it.
std::string only(const char *const feature) {
    return std::string(" ! capsfilter caps=video/x-raw(") + feature + ")";
}

void test_the_element_has_no_copies_property() {
    // Downstream's caps choose the memory: `copies` is GStreamer's own refusal of a property no element has.
    GstElementFactory *const factory = gst_element_factory_find("nxssrc");
    assert(factory != nullptr);
    GstElement *const element = gst_element_factory_create(factory, nullptr);
    assert(element != nullptr && g_object_class_find_property(G_OBJECT_GET_CLASS(element), "copies") == nullptr);
    gst_object_unref(element);
    gst_object_unref(factory);
    GError *error = nullptr;
    GstElement *const pipeline = gst_parse_launch("nxssrc copies=0 ! fakesink", &error);
    assert(error != nullptr && g_error_matches(error, GST_PARSE_ERROR, GST_PARSE_ERROR_NO_SUCH_PROPERTY));
    g_error_free(error);
    if (pipeline != nullptr) {
        gst_object_unref(pipeline);
    }
}

void test_the_element_is_nxssrc_of_the_plugin_nxs() {
    GstElementFactory *const factory = gst_element_factory_find("nxssrc");
    assert(factory != nullptr);
    GstPluginFeature *const feature = GST_PLUGIN_FEATURE(factory);
    assert(strcmp(gst_plugin_feature_get_plugin_name(feature), "nxs") == 0);
    gst_object_unref(factory);
}

void test_the_caps_name_the_links_format_geometry_and_rate() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_lines.clear();
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.error.empty());
    assert(out.caps.find("video/x-raw") == 0 && holds(out.caps, "format=(string)GRAY8"));
    assert(holds(out.caps, "width=(int)8") && holds(out.caps, "height=(int)4"));
    assert(holds(out.caps, "framerate=(fraction)50/1"));
    // The one line at the stream's start.
    assert(g_lines.size() == 1 && g_lines[0] == "src: cam9/A test,cam 8x4 GRAY8 50 fps, stamps hardware\n");
    const Run rgb = run("nxssrc name=src capture=" + capture_file(PORT, "A", "rgb8") + " ! fakesink");
    assert(rgb.eos && holds(rgb.caps, "format=(string)RGB"));
}

void test_a_rate_the_record_takes_mid_stream_moves_the_caps_and_the_buffer_durations() {
    // A rate set on a running link rewrites the record and keeps the session: the caps follow the record.
    const std::string path = g_dir + "/state/nxs/capture/" + PORT + "-A";
    const std::string keys = "width=8\nheight=4\npaced=1\nframe_count=12\nframes_depth=2\n";
    write_file(path, "fps_num=30\nfps_den=1\n" + keys);
    mark(NXS_CONTEXT_UP);
    constexpr size_t RETIMED = 3;
    g_retime_at = RETIMED;
    g_retime_path = path;
    g_retime_text = "fps_num=50\nfps_den=1\n" + keys;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_retime_at = 0;
    assert(out.eos && out.error.empty());
    assert(holds(out.caps, "framerate=(fraction)30/1") && holds(out.caps_last, "framerate=(fraction)50/1"));
    assert(out.buffers.front().duration == GST_SECOND / 30 && out.buffers.back().duration == GST_SECOND / 50);
    // Every frame after the rewrite goes out: the one the new caps wait on is handed on first.
    for (size_t i = 1; i < out.buffers.size(); i++) {
        assert(out.buffers[i].offset == out.buffers[i - 1].offset + 1);
    }
    // The latency is the new period, raised only by a lag measured again, and a message says it moved.
    assert(out.latency >= GST_SECOND / 50 && out.latency < GST_SECOND / 30);
    assert(std::any_of(out.latency_at.begin(), out.latency_at.end(),
                       [](const size_t seen) { return seen >= RETIMED; }));
}

void test_each_buffer_carries_its_frames_stamp_and_its_pts_on_the_pipeline_clock() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink sync=false");
    assert(out.eos && !out.buffers.empty());
    // A frame taken before the pipeline ran holds no running time: at most the first is left out,
    // the rest come in order to the stream's last.
    assert(out.buffers.front().offset <= 1 && out.buffers.back().offset == FRAMES - 1);
    for (size_t i = 0; i < out.buffers.size(); i++) {
        const Seen &seen = out.buffers[i];
        assert(seen.stamp_caps == "timestamp/x-nxs-frame");
        assert(i == 0 || seen.offset == out.buffers[i - 1].offset + 1);
        assert(i == 0 || seen.stamp == out.buffers[i - 1].stamp + PERIOD_NS);
        // The PTS is the frame's stamp under the triggered law, the readout taken off, on the pipeline's clock.
        const int64_t expected = static_cast<int64_t>(seen.stamp - READOUT_NS) + out.clock_offset_ns
                                 - static_cast<int64_t>(out.base);
        assert(llabs(static_cast<int64_t>(seen.pts) - expected) < SLACK_NS);
    }
}

void test_a_frame_at_a_padded_pitch_reaches_a_sink_in_the_caps_strides() {
    // The test library's NV12 rows run 16 bytes past their pixels; fakesink reads no video meta.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + " ! fakesink");
    assert(out.eos && holds(out.caps, "format=(string)NV12"));
    const Seen &first = out.buffers.front();
    // 8x4 luma rows, then 2 rows of 4 (U, V) pairs: luma row + column, chroma (column, row).
    assert(first.stride == 0 && first.bytes.size() == 8 * 4 + 8 * 2);
    assert(first.bytes[2 * 8 + 3] == 2 + 3 && first.bytes[3 * 8 + 7] == 3 + 7);
    assert(first.bytes[32 + 1 * 8 + 4] == 4 && first.bytes[32 + 1 * 8 + 5] == 1);
}

void test_a_sink_that_reads_strides_takes_the_frame_in_the_caps_strides() {
    // A sink that says it reads a video meta may ignore it: the rows are packed to the caps' strides all the same.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    for (const char *const format: {"nv12", "mono8"}) {
        const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", format) + " ! fakesink", true);
        assert(out.eos);
        const Seen &first = out.buffers.front();
        const bool nv12 = strcmp(format, "nv12") == 0;
        assert(first.stride == 0 && first.bytes.size() == (nv12 ? 8 * 4 + 8 * 2 : 8 * 4));
        assert(first.bytes[2 * 8 + 3] == 2 + 3 && first.bytes[3 * 8 + 7] == 3 + 7);
        assert(!nv12 || (first.bytes[32 + 1 * 8 + 4] == 4 && first.bytes[32 + 1 * 8 + 5] == 1));
    }
}

void test_rgb_rows_off_the_caps_stride_reach_the_sink_in_it() {
    // Six RGB pixels make 18 bytes a row, and the caps' stride rounds it to 20.
    write_file(g_dir + "/state/nxs/capture/" + PORT + "-W",
               "width=6\nheight=4\nfps_num=50\nfps_den=1\npaced=1\nframe_count=3\n");
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "W", "rgb8") + " ! fakesink", true);
    assert(out.eos && holds(out.caps, "width=(int)6"));
    const Seen &first = out.buffers.front();
    assert(first.stride == 0 && first.bytes.size() == 20 * 4);
    // Pixel (row 3, column 5) of the RGBA picture (row, column, row + column, 0xAA), its alpha dropped.
    const uint8_t *const px = &first.bytes[3 * 20 + 5 * 3];
    assert(px[0] == 3 && px[1] == 5 && px[2] == 8);
}

void test_a_sink_that_keeps_its_last_sample_takes_every_frame_of_a_long_stream() {
    // The session's depth is 2: a frame the element held past its buffer would stall the stream.
    constexpr uint32_t LONG = 100;
    record(PORT, "A", false, LONG);
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A")
                        + " ! fakesink enable-last-sample=true sync=false");
    assert(out.eos && out.error.empty() && out.buffers.back().offset == LONG - 1);
    assert(out.buffers.size() >= LONG - 1);
}

/// The frames a run lost before its first buffer after a gap, by the buffers' offsets, and in all.
struct Lost {
    uint64_t first;
    uint64_t total;
};

Lost lost_of(const Run &out) {
    Lost lost{.first = 0, .total = 0};
    for (size_t i = 1; i < out.buffers.size(); i++) {
        const uint64_t gap = out.buffers[i].offset - out.buffers[i - 1].offset - 1;
        if (lost.first == 0) {
            lost.first = gap;
        }
        lost.total += gap;
    }

    return lost;
}

/// The warning at link cam9/A's first gap of `lost` frames, which names both causes of a gap.
std::string gap_line(const uint64_t lost) {
    return "cam9/A: a gap of " + std::to_string(lost) + " in the frames' numbers: downstream is slower than the link, "
           "or the capture did not hand those frames out";
}

/// The lines of a run that say a gap in the frames' numbers.
std::vector<std::string> said_gap(const Run &out) {
    std::vector<std::string> lines;
    for (const std::string &line: out.said) {
        if (holds(line, "in the frames' numbers")) {
            lines.push_back(line);
        }
    }

    return lines;
}

void test_a_sink_slower_than_the_link_loses_frames_said_once_with_the_first_count() {
    // 10 s at 50 fps from a session that hands the newest frame come, as one that takes its frames on its own thread.
    constexpr uint32_t TEN_S = 500;
    record(PORT, "A", false, TEN_S, "newest=1\n");
    mark(NXS_CONTEXT_UP);
    // The sink takes six frame periods a buffer at least behind a default queue, which holds a second of frames, as
    // a CPU compositor does. Over the n frames from the first buffer to the last the element hands on at most n / 6
    // + 1 plus the queue's 51, whatever the host's speed: more than half are lost once n passes 200, which the
    // 500-frame stream gives to any start shorter than six of its ten seconds.
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A")
                        + " ! queue ! identity sleep-time=120000 ! fakesink sync=false", false, 30 * GST_SECOND);
    assert(out.eos && out.error.empty() && out.buffers.back().offset < TEN_S);
    // The frames lost are the gaps in the buffers' offsets, the frames' numbers.
    const Lost lost = lost_of(out);
    const uint64_t spanned = out.buffers.back().offset - out.buffers.front().offset + 1;
    assert(spanned > 200 && lost.first != 0 && lost.total > spanned / 2);
    // One warning, at the first loss, with that loss's count.
    const std::vector<std::string> warned = said_gap(out);
    if (warned.size() == 1 && warned[0] != gap_line(lost.first)) {
        fprintf(stderr, "warned: %s\n", warned[0].c_str());
    }
    assert(warned.size() == 1);
    assert(warned[0] == gap_line(lost.first));
}

void test_a_link_the_context_holds_down_hands_on_no_frame() {
    record(PORT, "A");
    mark(NXS_CONTEXT_PARKED);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.buffers.empty());
    mark(NXS_CONTEXT_UP);
}

void test_a_port_no_owner_keeps_a_context_for_streams() {
    // A host with no nxsd and no `nxs up` owner beside it: nothing judges the link.
    record(UNOWNED, "A");
    const Run out = run("nxssrc name=src capture=" + capture_file(UNOWNED, "A") + " ! fakesink");
    assert(out.eos && out.buffers.back().offset == FRAMES - 1);
}

void test_port_and_link_find_the_capture_file_of_the_generation_the_host_runs() {
    // A provisioned host's generations are its own, never the test's.
    if (nxs::cam::has_shared_store()) {
        return;
    }
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const std::string file = g_dir + "/state/nxs/generations/current/capture/" + PORT + "-A";
    write_file(file, std::string("port=") + PORT + "\nlink=A\nformat=mono8\nframes=" + NXS_TESTFRAMES_PATH
                     + "\nresource=0\n");
    const Run out = run(std::string("nxssrc name=src port=") + PORT + " link=A ! fakesink");
    assert(out.eos && out.buffers.back().offset == FRAMES - 1);
    const Run absent = run(std::string("nxssrc name=src port=") + PORT + " link=B ! fakesink");
    assert(!absent.eos && holds(absent.error, "no capture file: nxs compose writes one per camera link"));
}

void test_the_format_property_opens_the_session_in_another_image() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const Run nv12 = run("nxssrc name=src format=nv12 capture=" + capture_file(PORT, "A", "rgb8") + " ! fakesink");
    assert(nv12.eos && holds(nv12.caps, "format=(string)NV12"));
    const Run unknown = run("nxssrc name=src format=yuyv capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(unknown.error == "nxssrc's format is mono8, rgb8, nv12 or rgba8, not yuyv");
    // rgba8 names a served link's device buffers: the property takes it, and a lone open refuses it.
    const Run rgba = run("nxssrc name=src format=rgba8 capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(rgba.error.find("cam9/A: the session did not open (") == 0);
}

void test_the_template_offers_rgba_in_device_memory_and_in_a_dmabuf() {
    // A served colour link's device buffers are RGBA: a Jetson's NVMM, a plain host's dmabuf.
    GstElementFactory *const factory = gst_element_factory_find("nxssrc");
    assert(factory != nullptr);
    // The element's one pad, `src`.
    const GList *const pads = gst_element_factory_get_static_pad_templates(factory);
    assert(pads != nullptr && pads->next == nullptr);
    GstCaps *const offered = gst_static_caps_get(&static_cast<GstStaticPadTemplate *>(pads->data)->static_caps);
    for (const char *const memory: {"memory:NVMM", "memory:DMABuf"}) {
        GstCaps *const rgba = gst_caps_from_string((std::string("video/x-raw(") + memory + "), format=RGBA").c_str());
        assert(gst_caps_can_intersect(offered, rgba));
        gst_caps_unref(rgba);
    }
    gst_caps_unref(offered);
    gst_object_unref(factory);
}

void test_the_refusals_at_start_name_their_reason() {
    record(PORT, "A");
    const Run unnamed = run("nxssrc name=src ! fakesink");
    assert(unnamed.error == "nxssrc takes port and link, or capture");
    // A link never brought up has no record, and the port's bring-up writes one.
    const Run down = run("nxssrc name=src capture=" + capture_file(PORT, "C") + " ! fakesink");
    assert(down.error == "cam9/C: no capture record: the link is not up\n  - nxs up cam9");
    // A mosaic is no image a raw video caps carries.
    const Run mosaic = run("nxssrc name=src capture=" + capture_file(PORT, "A", "bayer_rggb8") + " ! fakesink");
    assert(mosaic.error == "cam9/A: nxssrc hands on mono8, rgb8 and nv12, and the link's image is bayer_rggb8");
}

/// The taker's report in `state`, `error` behind it.
nxs_camera_events_report report_of(const uint8_t state, const int32_t error = 0) {
    return {.state = state, .reserved = {}, .error = error, .commits = 0, .faults = 0};
}

void test_a_record_with_no_passive_node_takes_nothing_and_says_nothing() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.said.empty());
    assert(g_events.opened() == 1 && g_events.closed() == 0);
}

void test_a_passive_nodes_controls_are_followed_beside_the_session_and_said_on_the_bus() {
    record(PORT, "A", true);
    mark(NXS_CONTEXT_UP);
    // No pass has ended at the first frames, then the camera follows, then a commit faults.
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_NONE), report_of(NXS_EVENTS_FOLLOWED),
                                                 report_of(NXS_EVENTS_FOLLOWED), report_of(NXS_EVENTS_FAULT, EIO)});
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.buffers.back().offset == FRAMES - 1);
    assert(holds(g_events.record(), "subdev=/dev/v4l-subdev3"));
    // Each change once, in the camera node's words; the taker ends with the session.
    assert(out.said.size() == 2 && out.said[0] == "INFO: camera controls: followed");
    assert(out.said[1] == "camera controls: not followed: the last commit faulted (EIO)");
    assert(g_events.opened() == 1 && g_events.closed() == 1);
}

void test_the_session_record_carries_the_controls_line_its_taker_said_last() {
    // `set` asks the link's record whether its holder commits what the node's controls hold.
    record(PORT, "A", true);
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    g_watched = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_watched.clear();
    const std::string followed = "\ncontrols=camera controls: followed\n";
    assert(out.eos && out.record_last.find("pid=" + std::to_string(getpid()) + "\nkind=gstreamer\nat=") == 0);
    assert(out.record_last.size() > followed.size()
           && out.record_last.compare(out.record_last.size() - followed.size(), followed.size(), followed) == 0);
}

void test_an_unconfigured_camera_names_the_command_that_configures_it() {
    record(PORT, "A", true);
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_INERT)});
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.said.size() == 1);
    assert(out.said[0] == "camera controls: not followed: the camera is not configured\n  - nxs up cam9");
}

void test_a_taker_that_does_not_open_says_why_and_the_frames_stream() {
    record(PORT, "A", true);
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_RECORD, ENOENT), {});
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.buffers.back().offset == FRAMES - 1);
    assert(out.said.size() == 1 && out.said[0] == "camera controls: not followed: the record does not open (ENOENT)");
    assert(g_events.closed() == 0);
}

void test_the_session_is_on_record_while_the_pipeline_runs() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const std::string path = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    g_watched = path;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(out.eos && out.record.find("pid=" + std::to_string(getpid()) + "\nkind=gstreamer\nat=") == 0);
    // The record goes once the session closed.
    assert(access(path.c_str(), F_OK) != 0);
    // A run's buffer held past its end holds its session: the next run's record is its own, and stands as the
    // first session closes on the buffer's drop.
    const std::string held = "nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + lists(DMABUF)
                             + " ! fakesink enable-last-sample=false";
    g_events.script(report_of(NXS_EVENTS_NONE), {});
    g_keep = 1;
    g_carry = true;
    // The two sessions share the link's claim: it stands as the first closes, and frees at the second's close.
    g_claimed = std::string(PORT) + "-A";
    const Run first = run(held, true);
    const Run second = run(held, true);
    g_watched.clear();
    g_claimed.clear();
    assert(first.eos && second.eos && !second.record.empty() && second.record_after == second.record);
    assert(second.record != first.record && access(path.c_str(), F_OK) != 0);
    assert(second.claim_after == "nxssrc (pid " + std::to_string(getpid()) + ")");
    assert(claim_line(std::string(PORT) + "-A").empty());
}

void test_a_lone_session_holds_its_links_claim_until_it_closes() {
    // `nxs up` and a set beside the image processor's loop read the claim: a pipeline that opens the link itself is
    // named there, in the words of the claim's refusal.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const std::string claim = std::string(PORT) + "-A";
    g_claimed = claim;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_claimed.clear();
    assert(out.eos && out.error.empty() && out.claim == "nxssrc (pid " + std::to_string(getpid()) + ")");
    assert(claim_line(claim).empty());
}

void test_a_child_forked_while_the_claim_is_held_leaves_it_free_at_the_pipelines_end() {
    // A child forked without exec shares the claim's open file, whose lock outlives the parent's close.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_fork = true;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    const std::string line = claim_line(std::string(PORT) + "-A");
    assert(g_forked > 0 && kill(g_forked, SIGKILL) == 0 && waitpid(g_forked, nullptr, 0) == g_forked);
    g_forked = 0;
    assert(out.eos && out.error.empty() && line.empty());
}

/// The links one process claims at once, as `LinkClaim.cpp` holds them.
constexpr int CLAIMED_LINKS = 16;

void test_a_link_past_the_ones_a_process_claims_is_refused_in_the_manuals_line() {
    mark(NXS_CONTEXT_UP);
    std::vector<GstElement *> open;
    for (int i = 0; i < CLAIMED_LINKS; i++) {
        const std::string link = "L" + std::to_string(i);
        record(PORT, link.c_str());
        GError *error = nullptr;
        GstElement *const pipeline = gst_parse_launch(
                ("nxssrc name=src capture=" + capture_file(PORT, link.c_str()) + " ! fakesink").c_str(), &error);
        assert(pipeline != nullptr && error == nullptr);
        assert(gst_element_set_state(pipeline, GST_STATE_PAUSED) != GST_STATE_CHANGE_FAILURE);
        open.push_back(pipeline);
    }
    record(PORT, "A");
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    const std::string first = claim_line(std::string(PORT) + "-L0");
    for (GstElement *const pipeline: open) {
        assert(gst_element_set_state(pipeline, GST_STATE_NULL) == GST_STATE_CHANGE_SUCCESS);
        gst_object_unref(pipeline);
    }
    assert(out.error == "cam9/A: the link's claim did not take (No space left on device)");
    assert(first == "nxssrc (pid " + std::to_string(getpid()) + ")");
    assert(claim_line(std::string(PORT) + "-L0").empty());
}

void test_a_lone_open_beside_a_claim_another_process_holds_is_refused_naming_it() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    char holder[NXS_CLAIM_LINE_LEN]{};
    const int held = nxs_claim_take((std::string(PORT) + "-A").c_str(), "viewer (pid 77)", holder, sizeof(holder));
    assert(held >= 0);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(nxs_claim_release(held) == 0);
    assert(out.error == "cam9/A is held by viewer (pid 77): stop it, then run this again");
    assert(out.buffers.empty());
    // A holder that wrote no line yet is named in the words every reader of a claim says.
    const pid_t silent = claimant("A", "");
    const Run unnamed = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(kill(silent, SIGKILL) == 0 && waitpid(silent, nullptr, 0) == silent);
    assert(unnamed.error == "cam9/A is held by a process that wrote no line: stop it, then run this again");
}

void test_a_lone_open_where_the_claims_are_another_users_names_who_runs_it() {
    // The store's claims are the operator's alone: another user's pipeline cannot take a link's claim.
    if (getuid() == 0) {
        return;
    }
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const std::string claims = g_dir + "/state/nxs/run/claims";
    unlink((claims + "/" + PORT + "-A").c_str());
    assert(chmod(claims.c_str(), 0500) == 0);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(chmod(claims.c_str(), 0700) == 0);
    assert(out.error == "cam9/A: the store's claims are another user's: run the pipeline as the user who runs nxs");
}

void test_a_silent_first_session_restarts_the_ports_output_once_then_names_the_bring_up() {
    // The file names the port's output restart through a runner library no host has. A session that delivers never
    // runs it. One whose first frame is a minute off says the failed restart once with its reason, and its second
    // silence ends it with the step.
    write_file(g_dir + "/graph-cam9.nxs", "graph image");
    const std::string runner = g_dir + "/libnxs-absent.so";
    const std::string restart = std::string("bus=") + BUS + "\ngraph=" + g_dir + "/graph-cam9.nxs\nimages=" + g_dir
                                + "\nrunner0=" + runner + "\noutput_off=1\noutput_on=0\nrestart_ms=200\n";
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {});
    g_lines.clear();
    const Run delivered = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", restart) + " ! fakesink");
    assert(delivered.eos && delivered.error.empty() && delivered.said.empty());
    assert(g_lines.size() == 1 && g_lines[0] == "src: cam9/A test,cam 8x4 GRAY8 50 fps, stamps hardware\n");
    // A file of the host's wait with no schedules, a gate no consumer runs, restarts nothing, and the line says so.
    run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", "restart_ms=200\n") + " ! fakesink");
    assert(g_lines.size() == 2 && g_lines[1] == "src: cam9/A test,cam 8x4 GRAY8 50 fps, stamps hardware, no output "
                                                "restart\n");
    write_file(g_dir + "/state/nxs/capture/" + PORT + "-A", "width=8\nheight=4\nfps_num=50\nfps_den=1\npaced=1\n"
                                                           "first_ms=60000\n");
    const int64_t opened = monotonic_ns();
    const Run silent = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", restart) + " ! fakesink");
    assert(silent.buffers.empty() && silent.said.size() == 1 && monotonic_ns() - opened < 2 * NS_PER_S);
    assert(silent.said[0] == "cam9/A: no frame in 200 ms, and the port's output did not restart under the session ("
                             + runner + ": No such file or directory loading it into libnxs)");
    assert(silent.error == "cam9/A: the session takes no frame from the port's running output\n  - nxs up cam9");
}

void test_a_slow_link_s_first_frame_after_the_restart_goes_out() {
    // A 2 fps link: its port's output, once restarted, hands the session its first frame some periods later. On the
    // rig that came 1.1 s after the gate opened, past a second wait of the first wait's 1000 ms.
    write_file(g_dir + "/graph-cam9.nxs", "graph image");
    const std::string restart = std::string("bus=") + BUS + "\ngraph=" + g_dir + "/graph-cam9.nxs\nimages=" + g_dir
                                + "\nrunner0=" + g_dir + "/libnxs-absent.so\noutput_off=1\noutput_on=0\nrestart_ms=200\n";
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {});
    write_file(g_dir + "/state/nxs/capture/" + PORT + "-A",
               "width=8\nheight=4\nfps_num=2\nfps_den=1\npaced=1\nfirst_ms=300\nframe_count=2\n");
    const Run slow = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", restart) + " ! fakesink");
    assert(slow.eos && slow.error.empty() && slow.buffers.size() == 2);
}

void test_a_source_that_opens_beside_a_delivering_link_and_takes_frames_rolls_nothing() {
    // A roll would be said: the file's restart runs through a runner library no host has. Both links deliver from
    // their open, so neither session waits its first frame's wait out.
    const std::string restart = std::string("bus=") + BUS + "\ngraph=" + g_dir + "/graph-cam9.nxs\nimages=" + g_dir
                                + "\nrunner0=" + g_dir + "/libnxs-absent.so\noutput_off=1\noutput_on=0\nrestart_ms=200\n";
    write_file(g_dir + "/graph-cam9.nxs", "graph image");
    record(PORT, "A");
    record(PORT, "B");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {});
    const Run both = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", restart) + " ! fakesink "
                         + "nxssrc capture=" + capture_file(PORT, "B", "mono8", restart) + " ! fakesink");
    assert(both.eos && both.error.empty() && both.said.empty() && both.buffers.size() == FRAMES);
}

/// A capture file's lone start: the port's gate and link A's camera on the fake port, a bus the test's file stands for
/// at a path as short as a bus's name holds, whose lock file is its own, and the lanes' rest `settle_ms`.
std::string lone_keys(const char *const settle_ms = "1") {
    write_file(g_dir + "/graph-cam9.nxs", "graph image");
    write_file(g_dir + "/i2c-7", "");
    using nxs_gst::FakePort;

    return "bus=" + g_dir + "/i2c-7\ngraph=" + g_dir + "/graph-cam9.nxs\nimages=" + g_dir + "\noutput_off="
           + std::to_string(FakePort::GATE_OFF) + "\noutput_on=" + std::to_string(FakePort::GATE_ON)
           + "\nstream_block=" + std::to_string(FakePort::CAMERA) + "\nstream_entry="
           + std::to_string(FakePort::APPLY) + "\nstream_row=" + std::to_string(FakePort::STREAM_ROW)
           + "\nsettle_ms=" + settle_ms + "\n";
}

#ifdef __linux__
void test_a_lone_session_opens_behind_the_gate_where_the_receiver_wants_the_lanes_at_rest() {
    // `nxs up` leaves the camera streaming and the gate open, and the test library refuses an open under running
    // lanes with ETIMEDOUT, as the Modalix receiver's stop-state poll does.
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", true, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", lone_keys("100")) + " ! fakesink");
    assert(out.error.empty() && out.eos && out.buffers.back().offset == FRAMES - 1);
    assert(out.said.size() == 1 && out.said[0] == "INFO: camera controls: followed");
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ngate 0\nopen\ngate 1\nstream 1\n");
}

void test_a_refused_lone_open_opens_the_gate_again_and_leaves_the_camera_parked() {
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", true, FRAMES, "port_log=" + g_port.path() + "\nrefusal=raw-capture: Operation not supported\n");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", lone_keys("100")) + " ! fakesink");
    assert(out.error == "cam9/A: the session did not open (raw-capture: Operation not supported)");
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ngate 0\nrefused\ngate 1\n");
}

/// The capture file's other camera of the port: link B's on the fake port.
std::string park_keys() {
    using nxs_gst::FakePort;

    return "park0_link=B\npark0_block=" + std::to_string(FakePort::CAMERA_B) + "\npark0_row="
           + std::to_string(FakePort::STREAM_ROW) + "\n";
}

void test_a_lone_session_parks_every_camera_of_its_port_and_starts_its_own_alone() {
    // `nxs up` leaves every camera of the port streaming, and a camera streaming into a channel nobody captures
    // overflows the receiver: link B's camera parks before the gate closes and stays parked.
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", true, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    const std::string capture = capture_file(PORT, "A", "mono8", lone_keys() + park_keys());
    const Run out = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(out.error.empty() && out.eos && out.buffers.size() == FRAMES);
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ncamera B 0\ngate 0\nopen\ngate 1\nstream 1\n");
    // Another link's park is a soft step, as each head's park of `down` is: a link whose NXS Pod is unplugged
    // answers no write and streams nothing, so its failed park is one warning and the session opens.
    g_port.reset(g_dir + "/port-cam9.log");
    g_port.refuse("camera B 0");
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    const Run unparked = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(unparked.error.empty() && unparked.eos && unparked.buffers.size() == FRAMES);
    assert(std::count(unparked.said.begin(), unparked.said.end(),
                      "cam9/A: the camera of cam9/B did not park (no answer), going on") == 1);
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ngate 0\nopen\ngate 1\nstream 1\n");
}

void test_two_lone_sources_of_one_pipeline_both_hand_on_their_frames() {
    // GStreamer starts a pipeline's sources one after the other in one thread. Each opens in its own streaming
    // thread once the pipeline plays, so both open within the join's wait, ten rests, and share one start.
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", false, FRAMES, "port_log=" + g_port.path() + "\n");
    record(PORT, "B", false, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    const Run both = run("nxssrc name=src capture=" + capture_file(PORT, "A", "mono8", lone_keys("100"))
                         + " ! fakesink nxssrc name=src2 capture="
                         + capture_file(PORT, "B", "mono8", lone_keys("100")) + " ! fakesink");
    assert(both.error.empty() && both.eos);
    assert(both.buffers.size() == FRAMES && g_second.load() == FRAMES);
    assert(std::none_of(both.said.begin(), both.said.end(), [](const std::string &line) {
        return holds(line, "rejoin");
    }));
    const std::string log = g_port.log();
    assert(log.find("gate 0") == log.rfind("gate 0") && log.find("open\nopen\n") != std::string::npos);
}

void test_two_pipelines_of_one_port_started_a_second_apart_both_hand_on_their_frames() {
    // The later pipeline's start has the earlier one's session rejoin the port: it closes, opens again inside one
    // start of the whole port, and its frames run on from a new session.
    constexpr uint32_t LONG = 100;
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", false, LONG, "port_log=" + g_port.path() + "\n");
    record(PORT, "B", false, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    const std::string a = capture_file(PORT, "A", "mono8", lone_keys());
    const std::string b = capture_file(PORT, "B", "mono8", lone_keys());
    Run earlier{};
    std::thread first([&] { earlier = run("nxssrc name=src capture=" + a + " ! fakesink"); });
    usleep(1000000);
    const Run later = run("nxssrc name=src capture=" + b + " ! fakesink");
    first.join();
    assert(later.error.empty() && later.eos && later.buffers.size() == FRAMES);
    assert(earlier.error.empty() && earlier.eos && earlier.buffers.size() > LONG);
    assert(std::count(earlier.said.begin(), earlier.said.end(),
                      "INFO: cam9/A: the port's start asks the link to rejoin: the session opens again") == 1);
}

/// The most test library sessions open at once since the last read (`testframes_most_open`).
uint32_t most_sessions_open() {
    void *const library = dlopen(NXS_TESTFRAMES_PATH, RTLD_NOW | RTLD_LOCAL);
    assert(library != nullptr);
    using Most = uint32_t (*)();
    const auto most = reinterpret_cast<Most>(reinterpret_cast<uintptr_t>(dlsym(library, "testframes_most_open")));
    assert(most != nullptr);
    const uint32_t count = most();
    dlclose(library);

    return count;
}

void test_a_pipeline_that_gives_its_carried_frames_back_rejoins_with_one_session_of_its_link() {
    // The earlier pipeline carries each frame's own buffer to a sink that keeps none: its session closes once the
    // frames came back, before the new one opens.
    constexpr uint32_t LONG = 100;
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", false, LONG, "port_log=" + g_port.path() + "\n");
    record(PORT, "B", false, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    const std::string a = capture_file(PORT, "A", "nv12", lone_keys());
    const std::string b = capture_file(PORT, "B", "mono8", lone_keys());
    static_cast<void>(most_sessions_open());
    Run earlier{};
    std::thread first([&] {
        earlier = run("nxssrc name=src capture=" + a + only(DMABUF) + " ! fakesink enable-last-sample=false", true);
    });
    usleep(1000000);
    const Run later = run("nxssrc name=src capture=" + b + " ! fakesink");
    first.join();
    assert(later.error.empty() && later.eos && later.buffers.size() == FRAMES);
    assert(earlier.error.empty() && earlier.eos && earlier.buffers.size() > LONG && earlier.buffers[0].dmabuf >= 0);
    assert(std::count(earlier.said.begin(), earlier.said.end(),
                      "INFO: cam9/A: the port's start asks the link to rejoin: the session opens again") == 1);
    // Link A's session and link B's, never two of link A.
    assert(most_sessions_open() == 2);
}

void test_a_pipeline_that_holds_a_carried_frame_keeps_its_session_and_the_start_beside_it_is_refused() {
    // The earlier pipeline's sink keeps its last buffer, the session's own: the session cannot close under it, so
    // the link never leaves. The later start waits out its 10 s, refuses beside it, and opens no session.
    constexpr uint32_t LONG = 750;
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", false, LONG, "port_log=" + g_port.path() + "\n");
    record(PORT, "B", false, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    const std::string a = capture_file(PORT, "A", "nv12", lone_keys());
    const std::string b = capture_file(PORT, "B", "mono8", lone_keys());
    static_cast<void>(most_sessions_open());
    Run earlier{};
    std::thread first([&] {
        earlier = run("nxssrc name=src capture=" + a + only(DMABUF) + " ! fakesink enable-last-sample=true", true);
    });
    usleep(1000000);
    const Run later = run("nxssrc name=src capture=" + b + " ! fakesink");
    first.join();
    const uint32_t most = most_sessions_open();
    if (most != 1) {
        fprintf(stderr, "%u sessions open at once; the later start: %s\n", most, later.error.c_str());
    }
    assert(most == 1);
    assert(holds(later.error, "cam9/B: on this host a port's links start together, and the port already streams "
                              "(cam9/A, "));
    assert(earlier.error.empty() && earlier.eos && earlier.buffers.size() == LONG);
    assert(std::none_of(earlier.said.begin(), earlier.said.end(), [](const std::string &line) {
        return holds(line, "rejoin");
    }));
}

void test_a_lone_start_whose_switch_fails_ends_in_the_switchs_words() {
    // Each switch the bus refuses ends the start where it stood: the camera stays parked once it parked, and a
    // session that opened closes.
    record(PORT, "A", true, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    const std::string capture = capture_file(PORT, "A", "mono8", lone_keys());
    struct Refused {
        const char *line;
        const char *error;
        const char *log;
    };
    const Refused cases[] = {
        {.line = "stream 0", .error = "cam9/A: the camera did not park (no answer)", .log = "gate 1\nstream 1\n"},
        {.line = "gate 0", .error = "cam9/A: the output gate did not close (no answer)",
         .log = "gate 1\nstream 1\nstream 0\n"},
        {.line = "gate 1", .error = "cam9/A: the output gate did not open (no answer)",
         .log = "gate 1\nstream 1\nstream 0\ngate 0\nopen\n"},
        {.line = "stream 1", .error = "cam9/A: the camera did not start (no answer)",
         .log = "gate 1\nstream 1\nstream 0\ngate 0\nopen\ngate 1\n"},
    };
    for (const Refused &refused: cases) {
        g_port.reset(g_dir + "/port-cam9.log");
        g_port.refuse(refused.line);
        const Run out = run("nxssrc name=src capture=" + capture + " ! fakesink");
        assert(out.error == refused.error && out.buffers.empty());
        assert(g_port.log() == refused.log);
    }
    // A refused open whose gate does not open again says so beside the open's own refusal.
    g_port.reset(g_dir + "/port-cam9.log");
    g_port.refuse("gate 1");
    record(PORT, "A", true, FRAMES, "port_log=" + g_port.path() + "\nrefusal=raw-capture: Operation not supported\n");
    const Run closed = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(closed.error == "cam9/A: the session did not open (raw-capture: Operation not supported)");
    assert(closed.said.size() == 1 && closed.said[0] == "cam9/A: the output gate did not open (no answer)");
}
#endif

/// The port's start mark naming process `pid`'s session of link `link`, opened behind the gate its start opened.
void start_mark_of(const pid_t pid, const char *const link) {
    nxs::cam::MarkProcess process{.pid = static_cast<uint64_t>(pid), .started = {}, .boot = {}};
    nxs::cam::start_ticks(pid, process.started, sizeof(process.started));
    nxs::cam::this_boot_text(process.boot);
    nxs::cam::StartMark mark{};
    mark.closer = process;
    mark.gate = nxs::cam::Gate::OPEN;
    mark.members[0] = nxs::cam::StartMember{.link = {}, .process = process, .state = nxs::cam::Joined::OPENED};
    snprintf(mark.members[0].link, sizeof(mark.members[0].link), "%s", link);
    assert(nxs::cam::write_start_mark(PORT, mark) == 0);
}

void test_a_lone_open_beside_a_streaming_link_is_refused_with_no_switch() {
    // A gate switched under a running channel stalls both channels: the refusal comes before any write.
    g_port.reset(g_dir + "/port-cam9.log");
    record(PORT, "A", true, FRAMES, "port_log=" + g_port.path() + "\n");
    mark(NXS_CONTEXT_UP);
    const pid_t other = fork();
    assert(other >= 0);
    if (other == 0) {
        // The stand-in holds no output of the test's, so a failed assert's run ends without it.
        close(STDOUT_FILENO);
        close(STDERR_FILENO);
        while (true) {
            pause();
        }
    }
    const std::string pid = std::to_string(other);
    // The stand-in streams link B through the port's start: a camera node's start holds the link's claim, and a
    // record names any other holder's kind.
    start_mark_of(other, "B");
    const pid_t start = claimant("B", "the capture session of nxsd's camera node");
    const std::string capture = capture_file(PORT, "A", "mono8", lone_keys());
    const Run noded = run("nxssrc name=src capture=" + capture + " ! fakesink");
    const std::string way_out = ": run the port's camera nodes under nxsd, or end the other session first";
    assert(noded.error == "cam9/A: on this host a port's links start together, and the port already streams (cam9/B, "
                          "nxsd's camera node, pid " + pid + ")" + way_out);
    assert(kill(start, SIGKILL) == 0 && waitpid(start, nullptr, 0) == start);
    // A node `nxs-camera` started is named by its starter.
    const pid_t camera = claimant("B", "the capture session of nxs-camera's camera node");
    const Run cameraed = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(kill(camera, SIGKILL) == 0 && waitpid(camera, nullptr, 0) == camera);
    assert(cameraed.error == "cam9/A: on this host a port's links start together, and the port already streams "
                             "(cam9/B, nxs-camera's camera node, pid " + pid + ")" + way_out);
    const std::string viewer = g_dir + "/state/nxs/viewers/" + PORT + "-B";
    write_file(viewer, "pid=" + pid + "\nkind=gstreamer\nat=1\n");
    const Run piped = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(piped.error == "cam9/A: on this host a port's links start together, and the port already streams (cam9/B, "
                          "a GStreamer pipeline, pid " + pid + ")" + way_out);
    write_file(viewer, "pid=" + pid + "\nkind=frames\nat=1\n");
    const Run framed = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(framed.error == "cam9/A: on this host a port's links start together, and the port already streams (cam9/B, "
                           "a Python frame source, pid " + pid + ")" + way_out);
    assert(g_port.log() == "gate 1\nstream 1\n");
    // A record of a process that ended holds nothing: a crash's viewer record lets the lone start run.
    assert(kill(other, SIGKILL) == 0 && waitpid(other, nullptr, 0) == other);
#ifdef __linux__
    write_file(viewer, "pid=" + pid + "\nkind=gstreamer\nat=1\n");
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    const Run stale = run("nxssrc name=src capture=" + capture + " ! fakesink");
    assert(stale.error.empty() && stale.eos && stale.buffers.size() == FRAMES);
    assert(g_port.log() == "gate 1\nstream 1\nstream 0\ngate 0\nopen\ngate 1\nstream 1\n");
#endif
    assert(unlink(viewer.c_str()) == 0);
}

void test_a_link_another_live_process_holds_is_refused_in_one_line_naming_it() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const pid_t other = fork();
    assert(other >= 0);
    if (other == 0) {
        // The stand-in holds no output of the test's, so a failed assert's run ends without it.
        close(STDOUT_FILENO);
        close(STDERR_FILENO);
        while (true) {
            pause();
        }
    }
    const std::string pid = std::to_string(other);
    const std::string viewer = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    write_file(viewer, "pid=" + pid + "\nkind=capture\nat=1\n");
    const Run counted = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(counted.error == "cam9/A: the tool's capture (pid " + pid + ") holds the link's capture session");
    assert(unlink(viewer.c_str()) == 0);
    // A camera node's start holds the link's claim, whose line names the node.
    const pid_t start = claimant("A", "the capture session of nxsd's camera node");
    const Run noded = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(noded.error == "cam9/A: nxsd's camera node (pid " + std::to_string(start) + ") holds the link's capture "
                          "session");
    // A process that ended holds nothing.
    assert(kill(start, SIGKILL) == 0 && waitpid(start, nullptr, 0) == start);
    assert(kill(other, SIGKILL) == 0 && waitpid(other, nullptr, 0) == other);
    const Run freed = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    assert(freed.eos && freed.error.empty());
}

void test_a_downstream_that_takes_any_caps_gets_one_copy() {
    // fakesink takes any caps: a frame whose memory the library names is copied all the same.
    record(PORT, "A", false, FRAMES, std::string("memory=") + KIND + "\n");
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + " ! fakesink", true);
    assert(out.eos && out.error.empty() && out.buffers.back().offset == FRAMES - 1);
    assert(out.caps.find("video/x-raw,") == 0 && holds(out.caps, "format=(string)NV12"));
    for (const Seen &seen: out.buffers) {
        assert(seen.memories == 1 && seen.dmabuf < 0 && seen.stride == 0 && seen.bytes.size() == 8 * 4 + 8 * 2);
    }
}

void test_a_downstream_that_lists_dmabufs_takes_each_frames_dmabuf_with_its_planes_in_a_video_meta() {
    // A session of two buffers: the stream flows only as each buffer comes back.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + lists(DMABUF) + " ! fakesink",
                        true);
    assert(out.eos && out.error.empty() && out.buffers.back().offset == FRAMES - 1);
    assert(out.caps.find("video/x-raw(memory:DMABuf)") == 0 && holds(out.caps, "format=(string)NV12"));
    std::vector<int> fds;
    for (const Seen &seen: out.buffers) {
        assert(seen.memories == 1 && seen.dmabuf >= 0);
        if (std::find(fds.begin(), fds.end(), seen.dmabuf) == fds.end()) {
            fds.push_back(seen.dmabuf);
        }
        // The frame's whole dmabuf: luma rows of 24 bytes, row 0's padding its index, the chroma at its plane offset.
        assert(seen.stride == 8 + 16 && seen.chroma_offset == 128);
        assert(seen.bytes[2 * 24 + 3] == 2 + 3 && seen.bytes[23] == static_cast<uint8_t>(seen.offset));
        assert(seen.bytes[128 + 1 * 24 + 4] == 4 && seen.bytes[128 + 1 * 24 + 5] == 1);
        assert(seen.stamp_caps == "timestamp/x-nxs-frame");
    }
    assert(fds.size() == 2);
}

void test_a_frame_is_the_buffers_until_the_pipeline_drops_it() {
    // The probe keeps the session's two frames: the element waits and says why, and the stream goes on once
    // they come back.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {});
    g_keep = 2;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + lists(DMABUF)
                        + " ! fakesink sync=false", true);
    assert(out.eos && out.error.empty() && out.buffers.back().offset == FRAMES - 1);
    assert(out.said.size() == 1 && out.said[0] == "cam9/A: downstream holds every frame of the session's depth");
}

void test_device_memory_a_frame_cannot_ride_falls_to_a_copy_unless_downstream_takes_none() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    // The test library's RGB8 frames come out of an RGBA buffer: a downstream that takes a copy too gets one.
    const Run rgb = run("nxssrc name=src capture=" + capture_file(PORT, "A", "rgb8") + lists(DMABUF) + " ! fakesink",
                        true);
    assert(rgb.eos && rgb.error.empty() && rgb.caps.find("video/x-raw,") == 0 && holds(rgb.caps, "format=(string)RGB"));
    const Run forced = run("nxssrc name=src capture=" + capture_file(PORT, "A", "rgb8") + only(DMABUF) + " ! fakesink",
                           true);
    assert(forced.error == "cam9/A: the frame library's buffer holds no rgb8 image to hand on, and downstream takes no "
                           "copy");
    assert(forced.buffers.empty());
    // A session's dmabufs are no other device memory: a downstream that lists one gets a copy, one of it alone ends.
    const Run other = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + lists("memory:NVMM")
                          + " ! fakesink", true);
    assert(other.eos && other.error.empty() && other.caps.find("video/x-raw,") == 0);
    const Run nvmm = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + only("memory:NVMM")
                         + " ! fakesink", true);
    assert(nvmm.error == "cam9/A: downstream takes no memory:DMABuf buffer and no copy" && nvmm.buffers.empty());
    // fakesink reads no strides, and the frame's rows run past its pixels.
    const Run flat = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + lists(DMABUF) + " ! fakesink");
    assert(flat.error == "cam9/A: downstream reads no video meta, and the frame's rows run past its pixels: put "
                         "video/x-raw after nxssrc for a copy");
}

void test_a_downstream_that_lists_the_named_memory_takes_each_frames_descriptor() {
    // The test library names its frames' memory, and downstream lists it first as nvvidconv lists NVMM: the buffer's
    // one memory is the frame's descriptor, which the frame holds until the pipeline drops the buffer.
    record(PORT, "A", false, FRAMES, std::string("memory=") + KIND + "\n");
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {});
    g_keep = 2;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + lists(KIND_MEMORY)
                        + " ! fakesink sync=false");
    assert(out.eos && out.error.empty() && out.buffers.back().offset == FRAMES - 1);
    assert(out.caps.find(std::string("video/x-raw(memory:") + KIND + ")") == 0);
    assert(holds(out.caps, "format=(string)NV12") && holds(out.caps, "width=(int)8"));
    assert(out.said.size() == 1 && out.said[0] == "cam9/A: downstream holds every frame of the session's depth");
    for (const Seen &seen: out.buffers) {
        assert(seen.memories == 1 && seen.dmabuf < 0 && seen.readonly && seen.stride == 0);
        assert(seen.bytes.size() == sizeof(Descriptor) && seen.stamp_caps == "timestamp/x-nxs-frame");
        Descriptor descriptor{};
        memcpy(&descriptor, seen.bytes.data(), sizeof(descriptor));
        assert(descriptor.index == seen.offset && descriptor.fd >= 0 && descriptor.format == NXS_FRAME_NV12);
    }
}

void test_a_caps_filter_chooses_the_dmabuf_or_a_copy_of_a_frame_whose_memory_is_named() {
    record(PORT, "A", false, FRAMES, std::string("memory=") + KIND + "\n");
    mark(NXS_CONTEXT_UP);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12") + only(DMABUF) + " ! fakesink",
                        true);
    assert(out.eos && out.caps.find("video/x-raw(memory:DMABuf)") == 0);
    assert(out.buffers.back().offset == FRAMES - 1 && out.buffers.back().dmabuf >= 0);
    // A caps filter of system memory takes a copy, though the session serves its device memory.
    const Run copied = run("nxssrc name=src capture=" + capture_file(PORT, "A", "nv12")
                           + " ! capsfilter caps=video/x-raw ! fakesink", true);
    assert(copied.eos && copied.error.empty() && copied.caps.find("video/x-raw,") == 0);
    assert(copied.buffers.back().offset == FRAMES - 1 && copied.buffers.back().dmabuf < 0);
}

#ifdef __linux__
using Act = nxs_gst::FakeOwner::Act;

/// The link's owner serves `acts` on link A's frames socket; false on a provisioned host, whose store is its own.
bool serve(const std::vector<Act> &acts) {
    if (nxs::cam::has_shared_store()) {
        return false;
    }
    const std::string path = g_dir + "/state/nxs/frames/" + PORT + "-A";
    assert(g_owner.start(path, std::string(PORT) + "/A", PERIOD_NS, acts) == 0);

    return true;
}

/// Whether every byte of each buffer is its frame's index, as the test's owner writes each frame.
bool owners_frames(const Run &out) {
    return std::all_of(out.buffers.begin(), out.buffers.end(), [](const Seen &seen) {
        return std::all_of(seen.bytes.begin(), seen.bytes.end(),
                           [&seen](const uint8_t byte) { return byte == static_cast<uint8_t>(seen.offset); });
    });
}

void test_two_sources_attach_to_a_served_link_and_take_its_owners_frames() {
    // The owner holds the link's session: an attached source opens none, writes no record and takes no control event.
    record(PORT, "A", true);
    mark(NXS_CONTEXT_UP);
    g_events.script(report_of(NXS_EVENTS_NONE), {report_of(NXS_EVENTS_FOLLOWED)});
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 2, .gap_ns = 0,
                 .device_seats = 0}})) {
        return;
    }
    g_watched = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    const std::string capture = capture_file(PORT, "A");
    const Run both = run("nxssrc name=src capture=" + capture + " ! fakesink nxssrc capture=" + capture
                         + " ! fakesink");
    g_watched.clear();
    g_owner.stop();
    assert(both.eos && both.error.empty() && g_owner.attached() == 2);
    assert(holds(both.caps, "format=(string)GRAY8") && holds(both.caps, "width=(int)8"));
    assert(!both.buffers.empty() && owners_frames(both) && both.record.empty());
    assert(g_events.opened() == 0);
    // Each source says the owner's end once, and the stream ends.
    assert(both.said.size() == 2 && both.said[0] == "cam9/A: the link's owner ended" && both.said[1] == both.said[0]);
}

void test_a_source_attached_to_a_served_link_takes_no_claim_and_its_owners_claim_refuses_none() {
    // The owner's start holds the link's claim: a seat on its frames opens no session, so it takes none.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1, .gap_ns = 0,
                 .device_seats = 0}})) {
        return;
    }
    const std::string claim = std::string(PORT) + "-A";
    const std::string line = "the capture session of nxsd's camera node (pid 2210)";
    char holder[NXS_CLAIM_LINE_LEN]{};
    const int held = nxs_claim_take(claim.c_str(), line.c_str(), holder, sizeof(holder));
    assert(held >= 0);
    g_claimed = claim;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_claimed.clear();
    g_owner.stop();
    assert(nxs_claim_release(held) == 0);
    assert(out.eos && out.error.empty() && !out.buffers.empty() && owners_frames(out) && out.claim == line);
}

/// Whether the next claim taken binds the test's owner of link A right after it (`nxs_claim_take` below).
bool g_bind_at_claim = false;

/// The test's owner of link A bound, as a starter binds between a lone open's claim and its second look.
void bind_at_claim() {
    if (g_bind_at_claim) {
        g_bind_at_claim = false;
        assert(serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1,
                       .gap_ns = 0, .device_seats = 0}}));
    }
}

void test_a_lone_open_whose_second_look_finds_an_owner_attaches_and_gives_its_claim_back() {
    if (nxs::cam::has_shared_store()) {
        return;
    }
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_bind_at_claim = true;
    g_claimed = std::string(PORT) + "-A";
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_claimed.clear();
    g_owner.stop();
    assert(!g_bind_at_claim && g_owner.attached() == 1);
    assert(out.eos && out.error.empty() && !out.buffers.empty() && owners_frames(out) && out.claim.empty());
}

void test_an_attached_source_waits_through_its_owners_restart_and_takes_the_new_size() {
    // The owner restarts with another size: the source says it waits, then takes the new stream in new caps.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1, .gap_ns = 0,
                 .device_seats = 0},
                {.format = NXS_FRAME_MONO8, .width = 16, .height = 8, .frames = FRAMES, .seats = 1,
                 .gap_ns = 2500000000ULL, .device_seats = 0}})) {
        return;
    }
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_owner.stop();
    assert(out.eos && out.error.empty() && g_owner.attached() == 2 && owners_frames(out));
    assert(holds(out.caps, "width=(int)8") && holds(out.caps_last, "width=(int)16"));
    assert(out.buffers.front().bytes.size() == 8 * 4 && out.buffers.back().bytes.size() == 16 * 8);
    assert(out.said.size() == 3 && out.said[0] == "INFO: cam9/A: the link's owner serves no frame now: waiting");
    assert(out.said[1].find("INFO: cam9/A: frames again after ") == 0);
    assert(out.said[2] == "cam9/A: the link's owner ended");
}

void test_an_attached_source_follows_a_rate_the_record_takes_mid_stream() {
    // The owner keeps its session through a rate set and the record is rewritten: an attached seat follows it too.
    const std::string path = g_dir + "/state/nxs/capture/" + PORT + "-A";
    const std::string keys = "width=8\nheight=4\npaced=1\nframe_count=12\nframes_depth=2\n";
    write_file(path, "fps_num=30\nfps_den=1\n" + keys);
    mark(NXS_CONTEXT_UP);
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1, .gap_ns = 0,
                 .device_seats = 0}})) {
        return;
    }
    constexpr size_t RETIMED = 3;
    g_retime_at = RETIMED;
    g_retime_path = path;
    g_retime_text = "fps_num=50\nfps_den=1\n" + keys;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_retime_at = 0;
    g_owner.stop();
    assert(out.eos && out.error.empty() && g_owner.attached() == 1 && owners_frames(out));
    assert(out.buffers.size() > RETIMED);
    assert(holds(out.caps, "framerate=(fraction)30/1") && holds(out.caps_last, "framerate=(fraction)50/1"));
    assert(out.buffers.front().duration == GST_SECOND / 30 && out.buffers.back().duration == GST_SECOND / 50);
    for (size_t i = 1; i < out.buffers.size(); i++) {
        assert(out.buffers[i].offset == out.buffers[i - 1].offset + 1);
    }
    assert(out.latency >= GST_SECOND / 50 && out.latency < GST_SECOND / 30);
    assert(std::any_of(out.latency_at.begin(), out.latency_at.end(),
                       [](const size_t seen) { return seen >= RETIMED; }));
}

void test_a_new_size_downstream_does_not_take_ends_the_stream_in_one_line() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1, .gap_ns = 0,
                 .device_seats = 0},
                {.format = NXS_FRAME_MONO8, .width = 16, .height = 8, .frames = FRAMES, .seats = 1,
                 .gap_ns = 200000000ULL, .device_seats = 0}})) {
        return;
    }
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A")
                        + " ! capsfilter caps=video/x-raw,width=8,height=4 ! fakesink");
    g_owner.stop();
    assert(out.error == "cam9/A: the link's frames are now mono8 16x8, which downstream does not take");
}

void test_a_format_other_than_the_owners_is_refused() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1, .gap_ns = 0,
                 .device_seats = 0}})) {
        return;
    }
    const Run out = run("nxssrc name=src format=rgb8 capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_owner.stop();
    assert(out.error == "cam9/A: the link's frames are mono8, not rgb8: convert in the pipeline");
}

void test_an_attach_beside_a_lone_holder_names_it_and_the_step_that_serves_every_consumer() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve({{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1, .gap_ns = 0,
                 .device_seats = 0}})) {
        return;
    }
    const pid_t other = fork();
    assert(other >= 0);
    if (other == 0) {
        while (true) {
            pause();
        }
    }
    const std::string pid = std::to_string(other);
    const std::string viewer = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    write_file(viewer, "pid=" + pid + "\nkind=gstreamer\nat=1\n");
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_owner.stop();
    assert(kill(other, SIGKILL) == 0 && waitpid(other, nullptr, 0) == other);
    assert(unlink(viewer.c_str()) == 0);
    assert(out.error == "cam9/A: a GStreamer pipeline (pid " + pid + ") holds the link's capture session alone\n"
                        "  - end it: the link's owner, where the declaration draws one, then serves every consumer "
                        "(nxs-camera cam9 A where nxsd is stopped)");
    assert(g_owner.attached() == 0);
}

/// The exit status of an owner process whose socket did not bind.
constexpr int OWNER_FAILED = 255;

/**
 * @brief   The link's owner in a process of its own: it binds the link's
 *          socket `late_ns` after the fork, as a row's start does once its
 *          interpreter is up, and plays one act of the test's frames.
 * @return  The owner's pid, whose exit status is the seats that took its stream.
 */
pid_t owner_process(const uint64_t late_ns) {
    const pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        timespec late{.tv_sec = static_cast<time_t>(late_ns / NS_PER_S),
                      .tv_nsec = static_cast<long>(late_ns % NS_PER_S)};
        nanosleep(&late, nullptr);
        nxs_gst::FakeOwner owner;
        if (owner.start(g_dir + "/state/nxs/frames/" + PORT + "-A", std::string(PORT) + "/A", PERIOD_NS,
                        {{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = FRAMES, .seats = 1,
                          .gap_ns = 0, .device_seats = 0}}) != 0) {
            _exit(OWNER_FAILED);
        }
        owner.stop();
        _exit(static_cast<int>(owner.attached()));
    }

    return pid;
}

/// The seats the owner process `pid` served, once it ended.
int seats_of(const pid_t pid) {
    int status = 0;
    assert(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) != OWNER_FAILED);

    return WEXITSTATUS(status);
}

/// The time a row's start takes before it binds the link's socket, short of the element's first wait.
constexpr uint64_t OWNER_LATE_NS = 300000000ULL;

void test_a_source_started_beside_its_links_owner_opens_the_link_alone_before_the_owner_binds() {
    // The owner binds once its start is up: a source started in the same instant finds nobody and opens the camera.
    if (nxs::cam::has_shared_store()) {
        return;
    }
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_watched = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    const pid_t owner = owner_process(OWNER_LATE_NS);
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_watched.clear();
    assert(out.eos && out.record.find("pid=" + std::to_string(getpid()) + "\nkind=gstreamer\n") == 0);
    assert(seats_of(owner) == 0);
}

void test_an_owned_source_waits_for_its_links_owner_and_attaches_opening_nothing() {
    // The link has an owner's row: the source says once that it waits, attaches when the socket stands, and opens no
    // session of its own.
    if (nxs::cam::has_shared_store()) {
        return;
    }
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    g_watched = g_dir + "/state/nxs/viewers/" + PORT + "-A";
    const pid_t owner = owner_process(OWNER_LATE_NS);
    const Run out = run("nxssrc name=src owned=true capture=" + capture_file(PORT, "A") + " ! fakesink");
    g_watched.clear();
    assert(seats_of(owner) == 1);
    assert(out.eos && out.error.empty() && !out.buffers.empty() && owners_frames(out) && out.record.empty());
    assert(out.said.size() == 2 && out.said[0] == "INFO: cam9/A: the link's owner does not serve it yet: waiting");
    assert(out.said[1] == "cam9/A: the link's owner ended");
}

/// One act of `format`, its device buffers plain dmabufs, `device_seats` of them, its first frame after `seats` seats.
std::vector<Act> owner_of(const uint32_t format, const uint32_t device_seats, const uint32_t seats = 1) {
    return {{.format = format, .width = 8, .height = 4, .frames = FRAMES, .seats = seats, .gap_ns = 0,
             .device_seats = device_seats}};
}

void test_a_downstream_that_takes_any_caps_takes_a_copy_seat_beside_device_buffers() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve(owner_of(NXS_FRAME_MONO8, 4))) {
        return;
    }
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A") + " ! fakesink", true);
    g_owner.stop();
    assert(out.eos && out.error.empty() && g_owner.attached() == 1);
    assert(out.caps.find("video/x-raw,") == 0 && !out.buffers.empty() && owners_frames(out));
    for (const Seen &seen: out.buffers) {
        assert(seen.dmabuf < 0 && seen.stride == 0);
    }
}

void test_a_downstream_that_lists_device_memory_takes_a_device_seat_of_a_served_link() {
    // The owner's device buffer is a plain dmabuf of a colour link's RGBA ring: memory:DMABuf, its planes in a meta.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve(owner_of(NXS_FRAME_RGBA8, 4))) {
        return;
    }
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "rgb8") + lists(DMABUF)
                        + " ! fakesink enable-last-sample=false sync=false", true);
    g_owner.stop();
    assert(out.eos && out.error.empty() && g_owner.attached() == 1);
    assert(out.caps.find("video/x-raw(memory:DMABuf)") == 0 && holds(out.caps, "format=(string)RGBA"));
    assert(!out.buffers.empty() && owners_frames(out));
    for (const Seen &seen: out.buffers) {
        assert(seen.memories == 1 && seen.dmabuf >= 0 && seen.readonly && seen.bytes.size() == 8 * 4 * 4);
    }
}

void test_a_sink_that_keeps_its_last_sample_takes_every_frame_of_a_device_seat() {
    // The sink keeps one frame and the source has the next in flight: a device seat's two.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve(owner_of(NXS_FRAME_RGBA8, 4))) {
        return;
    }
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "rgb8") + only(DMABUF)
                        + " ! fakesink enable-last-sample=true sync=false", true);
    g_owner.stop();
    assert(out.eos && out.error.empty() && owners_frames(out));
    // Every frame from the first the seat asked for to the owner's last, none skipped.
    assert(out.buffers.size() >= FRAMES - 1 && out.buffers.back().offset == FRAMES - 1);
    for (size_t i = 1; i < out.buffers.size(); i++) {
        assert(out.buffers[i].offset == out.buffers[i - 1].offset + 1);
    }
    assert(out.said == std::vector<std::string>{"cam9/A: the link's owner ended"});
}

void test_a_device_seat_whose_frames_downstream_holds_says_the_seat_holds_two() {
    // The probe keeps the first two frames: the source waits, says why once its wait passes 2 s, and takes frames
    // again once the probe lets them go.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    constexpr uint32_t LONG = 150;
    if (!serve({{.format = NXS_FRAME_RGBA8, .width = 8, .height = 4, .frames = LONG, .seats = 1, .gap_ns = 0,
                 .device_seats = 4}})) {
        return;
    }
    g_keep = 2;
    const Run out = run("nxssrc name=src capture=" + capture_file(PORT, "A", "rgb8") + only(DMABUF)
                        + " ! fakesink enable-last-sample=false sync=false", true);
    g_owner.stop();
    assert(out.eos && out.error.empty() && out.buffers.size() > 2);
    assert(out.said.size() == 3 && out.said[0] == "cam9/A: downstream holds both frames an attached seat may hold");
    // The frames that landed in the wait passed the seat: a second of them at least, at the owner's period.
    assert(out.buffers[2].offset - out.buffers[1].offset >= static_cast<uint64_t>(NS_PER_S) / PERIOD_NS);
    // They are lost, and said once with their count.
    const std::vector<std::string> warned = said_gap(out);
    assert(warned.size() == 1);
    assert(warned[0] == gap_line(lost_of(out).first));
}

void test_device_memory_beside_an_owner_with_none_is_a_copy_unless_a_caps_filter_forces_it() {
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    // The owner serves long enough for the source to attach, and ends once the test stops it.
    const std::vector<Act> copies{{.format = NXS_FRAME_MONO8, .width = 8, .height = 4, .frames = 100, .seats = 0,
                                   .gap_ns = 0, .device_seats = 0}};
    if (!serve(copies)) {
        return;
    }
    const Run forced = run("nxssrc name=src capture=" + capture_file(PORT, "A") + only(DMABUF) + " ! fakesink", true);
    g_owner.stop();
    assert(forced.error == "cam9/A: the link's owner serves no device buffer: take a copy seat");
    assert(forced.buffers.empty());
    // The pad offers no device memory such an owner does not serve: a downstream that lists it takes a copy seat,
    // and the element says so once.
    assert(serve(copies));
    const Run listed = run("nxssrc name=src capture=" + capture_file(PORT, "A") + lists(DMABUF) + " ! fakesink", true);
    g_owner.stop();
    assert(listed.eos && listed.error.empty() && listed.caps.find("video/x-raw,") == 0);
    assert(!listed.buffers.empty() && owners_frames(listed) && listed.buffers.back().dmabuf < 0);
    assert(listed.said.size() == 2);
    assert(listed.said[0] == "INFO: cam9/A: the link's owner serves no device buffer: a copy seat instead");
    assert(listed.said[1] == "cam9/A: the link's owner ended");
}

void test_device_memory_with_no_device_seat_left_takes_a_copy_seat_unless_a_caps_filter_forces_it() {
    // One device seat and two sources that list device memory: the second takes a copy seat and says so once.
    record(PORT, "A");
    mark(NXS_CONTEXT_UP);
    if (!serve(owner_of(NXS_FRAME_MONO8, 1, 2))) {
        return;
    }
    const std::string capture = capture_file(PORT, "A");
    const std::string sink = " ! fakesink enable-last-sample=false sync=false";
    const Run both = run("nxssrc name=src capture=" + capture + lists(DMABUF) + sink + " nxssrc capture=" + capture
                         + lists(DMABUF) + sink, true);
    g_owner.stop();
    assert(both.eos && both.error.empty() && g_owner.attached() == 2 && owners_frames(both));
    const std::string fell = "INFO: cam9/A: every device seat of the link's frames is taken: a copy seat instead";
    assert(std::count(both.said.begin(), both.said.end(), fell) == 1);
    assert(std::count(both.said.begin(), both.said.end(), "cam9/A: the link's owner ended") == 2);
    // A caps filter of device memory takes no copy seat: the second ends with the owner's line.
    if (!serve(owner_of(NXS_FRAME_MONO8, 1))) {
        return;
    }
    const Run forced = run("nxssrc name=src capture=" + capture + only(DMABUF) + sink + " nxssrc capture=" + capture
                           + only(DMABUF) + sink, true);
    g_owner.stop();
    assert(forced.error == "cam9/A: every device seat of the link's frames is taken (1): take a copy seat, or end a "
                          "consumer");
}
#endif

} // namespace

/// The camera library's taker of a node's control events, as the test's fake answers it.
extern "C" {

nxs_camera_events *nxs_camera_events_open(const nxs_capture *const record, nxs_camera_events_report *const why) {
    return g_events.open(*record, *why);
}

int nxs_camera_events_status(const nxs_camera_events *, nxs_camera_events_report *const out) {
    g_events.status(*out);

    return 0;
}

void nxs_camera_events_close(nxs_camera_events *const events) {
    if (events != nullptr) {
        g_events.close(events);
    }
}

#ifdef __linux__
// The executor's calls of a lone start, on the fake port.
int nxs_graph_run(nxs_bus *, const uint8_t *, size_t, const nxs_graph_env *, nxs_context *, const uint8_t schedule,
                  uint8_t, nxs_graph_report *const report) {
    return report->rc = g_port.run(schedule, *report);
}

int nxs_graph_set(nxs_bus *, const uint8_t *, size_t, const nxs_graph_env *, const uint8_t block, const uint8_t entry,
                  const uint8_t param, const uint32_t value, nxs_graph_report *const report) {
    return report->rc = g_port.set(block, entry, param, value, *report);
}

// libnxs's claim take, which binds the test's owner right after it where the test asks (`bind_at_claim`).
int nxs_claim_take(const char *const name, const char *const line, char *const holder, const size_t holder_len) {
    using Take = int (*)(const char *, const char *, char *, size_t);
    static const auto take = reinterpret_cast<Take>(reinterpret_cast<uintptr_t>(dlsym(RTLD_NEXT, "nxs_claim_take")));
    const int fd = take(name, line, holder, holder_len);
    if (fd >= 0) {
        bind_at_claim();
    }

    return fd;
}
#endif

} // extern "C"

int main(int argc, char **argv) {
    char dir[] = "/tmp/nxs-gst-test-XXXXXX";
    assert(g_mkdtemp(dir) != nullptr);
    g_dir = dir;
    // The link's record and its port's Context in a store of the test's own.
    assert(setenv("XDG_STATE_HOME", (g_dir + "/state").c_str(), 1) == 0);
    // The tool's holder makes the run directory, the operator's alone, before any claim.
    assert(g_mkdir_with_parents((g_dir + "/state/nxs/run").c_str(), 0700) == 0);
    gst_init(&argc, &argv);
    g_set_print_handler(collect_line);

    test_the_element_is_nxssrc_of_the_plugin_nxs();
    test_the_element_has_no_copies_property();
    test_the_caps_name_the_links_format_geometry_and_rate();
    test_each_buffer_carries_its_frames_stamp_and_its_pts_on_the_pipeline_clock();
    test_a_rate_the_record_takes_mid_stream_moves_the_caps_and_the_buffer_durations();
    test_a_frame_at_a_padded_pitch_reaches_a_sink_in_the_caps_strides();
    test_a_sink_that_reads_strides_takes_the_frame_in_the_caps_strides();
    test_rgb_rows_off_the_caps_stride_reach_the_sink_in_it();
    test_a_sink_that_keeps_its_last_sample_takes_every_frame_of_a_long_stream();
    test_a_sink_slower_than_the_link_loses_frames_said_once_with_the_first_count();
    test_a_link_the_context_holds_down_hands_on_no_frame();
    test_a_port_no_owner_keeps_a_context_for_streams();
    test_port_and_link_find_the_capture_file_of_the_generation_the_host_runs();
    test_the_format_property_opens_the_session_in_another_image();
    test_the_template_offers_rgba_in_device_memory_and_in_a_dmabuf();
    test_the_refusals_at_start_name_their_reason();
    test_a_record_with_no_passive_node_takes_nothing_and_says_nothing();
    test_a_passive_nodes_controls_are_followed_beside_the_session_and_said_on_the_bus();
    test_the_session_record_carries_the_controls_line_its_taker_said_last();
    test_an_unconfigured_camera_names_the_command_that_configures_it();
    test_a_taker_that_does_not_open_says_why_and_the_frames_stream();
    test_the_session_is_on_record_while_the_pipeline_runs();
    test_a_lone_session_holds_its_links_claim_until_it_closes();
    test_a_child_forked_while_the_claim_is_held_leaves_it_free_at_the_pipelines_end();
    test_a_link_past_the_ones_a_process_claims_is_refused_in_the_manuals_line();
    test_a_lone_open_beside_a_claim_another_process_holds_is_refused_naming_it();
    test_a_lone_open_where_the_claims_are_another_users_names_who_runs_it();
    test_a_link_another_live_process_holds_is_refused_in_one_line_naming_it();
#ifdef __linux__
    test_a_lone_session_opens_behind_the_gate_where_the_receiver_wants_the_lanes_at_rest();
    test_a_refused_lone_open_opens_the_gate_again_and_leaves_the_camera_parked();
    test_a_lone_session_parks_every_camera_of_its_port_and_starts_its_own_alone();
    test_a_lone_start_whose_switch_fails_ends_in_the_switchs_words();
    test_two_lone_sources_of_one_pipeline_both_hand_on_their_frames();
    test_two_pipelines_of_one_port_started_a_second_apart_both_hand_on_their_frames();
    test_a_pipeline_that_gives_its_carried_frames_back_rejoins_with_one_session_of_its_link();
    test_a_pipeline_that_holds_a_carried_frame_keeps_its_session_and_the_start_beside_it_is_refused();
#endif
    test_a_lone_open_beside_a_streaming_link_is_refused_with_no_switch();
    test_a_silent_first_session_restarts_the_ports_output_once_then_names_the_bring_up();
    test_a_slow_link_s_first_frame_after_the_restart_goes_out();
    test_a_source_that_opens_beside_a_delivering_link_and_takes_frames_rolls_nothing();
    test_a_downstream_that_takes_any_caps_gets_one_copy();
    test_a_downstream_that_lists_dmabufs_takes_each_frames_dmabuf_with_its_planes_in_a_video_meta();
    test_a_frame_is_the_buffers_until_the_pipeline_drops_it();
    test_device_memory_a_frame_cannot_ride_falls_to_a_copy_unless_downstream_takes_none();
    test_a_downstream_that_lists_the_named_memory_takes_each_frames_descriptor();
    test_a_caps_filter_chooses_the_dmabuf_or_a_copy_of_a_frame_whose_memory_is_named();
#ifdef __linux__
    test_two_sources_attach_to_a_served_link_and_take_its_owners_frames();
    test_a_source_attached_to_a_served_link_takes_no_claim_and_its_owners_claim_refuses_none();
    test_a_lone_open_whose_second_look_finds_an_owner_attaches_and_gives_its_claim_back();
    test_an_attached_source_waits_through_its_owners_restart_and_takes_the_new_size();
    test_an_attached_source_follows_a_rate_the_record_takes_mid_stream();
    test_a_new_size_downstream_does_not_take_ends_the_stream_in_one_line();
    test_a_format_other_than_the_owners_is_refused();
    test_an_attach_beside_a_lone_holder_names_it_and_the_step_that_serves_every_consumer();
    test_a_source_started_beside_its_links_owner_opens_the_link_alone_before_the_owner_binds();
    test_an_owned_source_waits_for_its_links_owner_and_attaches_opening_nothing();
    test_a_downstream_that_takes_any_caps_takes_a_copy_seat_beside_device_buffers();
    test_a_downstream_that_lists_device_memory_takes_a_device_seat_of_a_served_link();
    test_a_sink_that_keeps_its_last_sample_takes_every_frame_of_a_device_seat();
    test_a_device_seat_whose_frames_downstream_holds_says_the_seat_holds_two();
    test_device_memory_beside_an_owner_with_none_is_a_copy_unless_a_caps_filter_forces_it();
    test_device_memory_with_no_device_seat_left_takes_a_copy_seat_unless_a_caps_filter_forces_it();
#endif

    g_set_print_handler(nullptr);
    printf("nxssrc: all tests passed\n");

    return 0;
}
