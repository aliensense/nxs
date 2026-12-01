// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

/**
 * @file
 * @brief   `nxs-encoder --frames-fd N <node> <output> <h264|mjpeg> <pipeline>`:
 *          the encoder program, a GStreamer pipeline that ends in the
 *          encoder's frames output.
 *
 * @details The program's start (`aliensense_nxs_gstreamer.program`) settles
 *          the row, binds the output's socket and hands the listener down
 *          by `--frames-fd`. The pipeline is `nxssrc` on the link and the
 *          row's chain; the program ends it in an `appsink` and serves each
 *          encoded frame it pulls (`EncodedOutput`). A frame's stamps,
 *          exposure and number are its camera frame's: the program notes
 *          each buffer that leaves `nxssrc` with its origin by its running
 *          time through the source's segment (`StampRing`), and an encoded
 *          buffer takes the entry of its own running time through the sink's
 *          segment. A buffer with no entry is not served, is counted and is
 *          said once. An encoder
 *          may drop a buffer's metas, and one with a minimum presentation
 *          time (x264enc) moves the presentation times and its segment
 *          together, so the running time is what a frame keeps. Under a
 *          holder it reports open once the pipeline plays, then the frames
 *          it served once a second (`FramesReport`), and a failed start
 *          reports its error. It exits 0
 *          at the stream's end and on
 *          SIGINT or SIGTERM, 1 for a pipeline that does not parse, start or
 *          run, or a frames port that does not start, 2 for a command line
 *          it does not read.
 */

#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>

#include <gst/gst.h>

#include <frames_port/FramesReport.h>

#include "EncodedOutput.h"
#include "FrameOrigin.h"
#include "StampCaps.h"
#include "StampRing.h"

namespace nxs_gst {

namespace {

/// The option that names the listener, as the start writes it.
constexpr const char *FRAMES_FD = "--frames-fd";
/// The arguments after the program's name: the option, its listener, the node, the output, the stream, the pipeline.
constexpr int ARGUMENTS = 6;
constexpr int EXIT_FAILED = 1;
constexpr int EXIT_USAGE = 2;
/// The sink the program ends the pipeline in, by its name, and the element whose buffers carry the camera stamps.
constexpr const char *SINK = "encoded";
constexpr const char *LINK_SOURCE = "nxssrc";
/// One wait for a frame: short, so a signal or the bus's message ends the loop at once.
constexpr GstClockTime WAIT_NS = 100000000ULL;
/// Nanoseconds in a microsecond, GLib's monotonic clock's unit.
constexpr int64_t NS_PER_US = 1000;

volatile sig_atomic_t g_stopping = 0;

void on_signal(const int) {
    g_stopping = 1;
}

/// One line on the output, whole: the loop and the frames port's thread both say lines.
void say_line(const std::string &line) {
    flockfile(stdout);
    fprintf(stdout, "%s\n", line.c_str());
    fflush(stdout);
    funlockfile(stdout);
}

/// The command line as the program reads it, `format` 0 where it does not read.
struct Command {
    int listener;
    const char *node;
    const char *output;
    uint32_t format;
    const char *pipeline;
};

/// The encoded stream's format a name gives, the owner side's names.
bool stream_of(const char *const name, uint32_t &format) {
    for (const nxs::owner::StreamName &stream: nxs::owner::ENCODED_STREAMS) {
        if (strcmp(stream.name, name) == 0) {
            format = stream.format;
            return true;
        }
    }

    return false;
}

/// The command line read, or false for one the program does not read.
bool read_command(const int argc, char **const argv, Command &out) {
    if (argc != ARGUMENTS + 1 || strcmp(argv[1], FRAMES_FD) != 0) {
        return false;
    }
    char *end = nullptr;
    const long listener = strtol(argv[2], &end, 10);
    out = {.listener = static_cast<int>(listener), .node = argv[3], .output = argv[4], .format = 0,
           .pipeline = argv[6]};

    return end != argv[2] && *end == '\0' && listener >= 0 && stream_of(argv[5], out.format);
}

/// The ring of the camera stamps the source's buffers carried, and the caps of `nxssrc`'s stamp meta.
struct SourceStamps {
    GstCaps *caps;
    StampRing *ring;
};

/// A buffer's running time through `segment`, false where the segment is no time segment or the buffer has none.
bool running_time(const GstSegment *const segment, GstBuffer *const buffer, uint64_t &out) {
    if (segment == nullptr || segment->format != GST_FORMAT_TIME || buffer == nullptr ||
        !GST_BUFFER_PTS_IS_VALID(buffer)) {
        return false;
    }
    out = gst_segment_to_running_time(segment, GST_FORMAT_TIME, GST_BUFFER_PTS(buffer));

    return GST_CLOCK_TIME_IS_VALID(out);
}

/// The pad probe on the source: each buffer's running time through the pad's segment noted with its camera stamps.
GstPadProbeReturn note_stamp(GstPad *const pad, GstPadProbeInfo *const info, const gpointer data) {
    const auto &stamps = *static_cast<const SourceStamps *>(data);
    GstBuffer *const buffer = GST_PAD_PROBE_INFO_BUFFER(info);
    const GstReferenceTimestampMeta *const meta = gst_buffer_get_reference_timestamp_meta(buffer, stamps.caps);
    GstEvent *const event = gst_pad_get_sticky_event(pad, GST_EVENT_SEGMENT, 0);
    if (event == nullptr) {
        return GST_PAD_PROBE_OK;
    }
    const GstSegment *segment = nullptr;
    gst_event_parse_segment(event, &segment);
    CameraStamp stamp{.timestamp_ns = 0, .exposure_ns = 0, .realtime_ns = 0, .number = 0};
    if (uint64_t running = 0; meta != nullptr && origin_of(buffer, stamp.realtime_ns, stamp.number)
                              && running_time(segment, buffer, running)) {
        stamp.timestamp_ns = meta->timestamp;
        stamp.exposure_ns = GST_CLOCK_TIME_IS_VALID(meta->duration) ? meta->duration : 0;
        stamps.ring->note(running, stamp);
    }
    gst_event_unref(event);

    return GST_PAD_PROBE_OK;
}

gint is_link_source(const gconstpointer value, const gconstpointer) {
    GstElement *const element = GST_ELEMENT(g_value_get_object(static_cast<const GValue *>(value)));
    GstElementFactory *const factory = gst_element_get_factory(element);

    return factory != nullptr && strcmp(GST_OBJECT_NAME(factory), LINK_SOURCE) == 0 ? 0 : 1;
}

/// The pad of the pipeline's `nxssrc`, a new reference; nullptr where the pipeline holds none.
GstPad *link_source_pad(GstElement *const pipeline) {
    GstIterator *const sources = gst_bin_iterate_sources(GST_BIN(pipeline));
    GValue found = G_VALUE_INIT;
    const gboolean held = gst_iterator_find_custom(sources, is_link_source, &found, nullptr);
    gst_iterator_free(sources);
    if (!held) {
        return nullptr;
    }
    GstPad *const pad = gst_element_get_static_pad(GST_ELEMENT(g_value_get_object(&found)), "src");
    g_value_unset(&found);

    return pad;
}

/// Why a pulled sample was not served.
enum class Unserved { NONE, UNSIZED, UNSTAMPED };

/// Serve one pulled sample: its size from its caps, its camera stamp by its running time, its buffer mapped.
Unserved serve_sample(GstSample *const sample, StampRing &stamps, EncodedOutput &output) {
    GstBuffer *const buffer = gst_sample_get_buffer(sample);
    const GstStructure *const caps = gst_caps_get_structure(gst_sample_get_caps(sample), 0);
    gint width = 0;
    gint height = 0;
    if (!gst_structure_get_int(caps, "width", &width) || !gst_structure_get_int(caps, "height", &height)) {
        return Unserved::UNSIZED;
    }
    CameraStamp stamp{};
    if (uint64_t running = 0;
        !running_time(gst_sample_get_segment(sample), buffer, running) || !stamps.find(running, stamp)) {
        return Unserved::UNSTAMPED;
    }
    if (GstMapInfo map{}; gst_buffer_map(buffer, &map, GST_MAP_READ)) {
        output.serve({.image = std::span<const uint8_t>(map.data, map.size), .width = static_cast<uint32_t>(width),
                      .height = static_cast<uint32_t>(height), .timestamp_ns = stamp.timestamp_ns,
                      .exposure_ns = stamp.exposure_ns,
                      .origin = {.realtime_ns = stamp.realtime_ns, .number = stamp.number}});
        gst_buffer_unmap(buffer, &map);
    }

    return Unserved::NONE;
}

/// The samples not served: whether one had caps that name no size, and the count with no camera stamp.
struct Unserving {
    bool unsized;
    uint64_t unstamped;
};

/// Count one sample not served, and say its reason the first time.
void count(const Unserved why, const std::string &node, Unserving &unserving) {
    if (why == Unserved::UNSIZED && !unserving.unsized) {
        unserving.unsized = true;
        say_line(node + ": the encoder's caps name no width and height, so no frame is served");
    }
    if (why == Unserved::UNSTAMPED && unserving.unstamped++ == 0) {
        say_line(node + ": an encoded frame carries a presentation time no buffer of " + LINK_SOURCE +
                 " carried, so it and every other such frame are not served");
    }
}

/// The pipeline's end on its bus: 0 at the stream's end or none yet, 1 for an error, which it says.
int ended(GstBus *const bus, const std::string &node, bool &done) {
    GstMessage *const message =
            gst_bus_pop_filtered(bus, static_cast<GstMessageType>(GST_MESSAGE_ERROR | GST_MESSAGE_EOS));
    if (message == nullptr) {
        return 0;
    }
    done = true;
    int rc = 0;
    if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_ERROR) {
        GError *error = nullptr;
        gst_message_parse_error(message, &error, nullptr);
        say_line(node + ": the pipeline ended: " + (error != nullptr ? error->message : "an error"));
        g_clear_error(&error);
        rc = EXIT_FAILED;
    }
    gst_message_unref(message);

    return rc;
}

/// The monotonic time in nanoseconds, the report's periods'.
int64_t monotonic_ns() {
    return g_get_monotonic_time() * NS_PER_US;
}

/// Pull and serve the sink's frames until the stream's end, an error or a signal, counting the ones not served and
/// reporting the ones served.
int pump(GstElement *const pipeline, GstElement *const sink, const std::string &node, StampRing &stamps,
         EncodedOutput &output, Unserving &unserving, nxs::owner::FramesReport &report) {
    GstBus *const bus = gst_element_get_bus(pipeline);
    bool done = false;
    int rc = 0;
    while (!done && g_stopping == 0) {
        GstSample *sample = nullptr;
        g_signal_emit_by_name(sink, "try-pull-sample", WAIT_NS, &sample);
        if (sample != nullptr) {
            const Unserved why = serve_sample(sample, stamps, output);
            if (why == Unserved::NONE) {
                report.frame();
            }
            count(why, node, unserving);
            gst_sample_unref(sample);
        }
        // By hand no holder reads the report, and the program runs on all the same.
        (void) report.due(monotonic_ns());
        rc = ended(bus, node, done);
    }
    gst_object_unref(bus);

    return rc;
}

/// Play the parsed pipeline into the output, its source's buffers noted and its play reported; the frames not served
/// said at its end.
int play(GstElement *const pipeline, const std::string &node, EncodedOutput &output,
         nxs::owner::FramesReport &report) {
    GstPad *const source = link_source_pad(pipeline);
    if (source == nullptr) {
        say_line(node + ": the pipeline holds no " + LINK_SOURCE + ", whose buffers carry the camera frames' stamps");
        // By hand no holder reads the report.
        (void) report.failed(-EINVAL);
        return EXIT_FAILED;
    }
    StampRing ring;
    // The probe's data, which GStreamer hands back as a plain pointer, lives until the pipeline stops below.
    SourceStamps stamps{.caps = gst_caps_new_empty_simple(STAMP_CAPS), .ring = &ring};
    gst_pad_add_probe(source, GST_PAD_PROBE_TYPE_BUFFER, note_stamp, &stamps, nullptr);
    gst_object_unref(source);
    GstElement *const sink = gst_bin_get_by_name(GST_BIN(pipeline), SINK);
    Unserving unserving{.unsized = false, .unstamped = 0};
    int rc = EXIT_FAILED;
    if (gst_element_set_state(pipeline, GST_STATE_PLAYING) == GST_STATE_CHANGE_FAILURE) {
        say_line(node + ": the pipeline did not start");
        // By hand no holder reads the report.
        (void) report.failed(-EIO);
    } else {
        // By hand no holder reads the report, and the program runs on all the same.
        (void) report.opened(monotonic_ns());
        rc = pump(pipeline, sink, node, ring, output, unserving, report);
    }
    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(sink);
    gst_caps_unref(stamps.caps);
    if (unserving.unstamped > 0) {
        say_line(node + ": " + std::to_string(unserving.unstamped) +
                 " frames carried no camera frame's stamp and were not served");
    }

    return rc;
}

/// Run the command's pipeline into its output.
int run(const Command &command) {
    const std::string node = command.node;
    EncodedOutput output(command.node, command.output, command.format, command.listener, say_line);
    // The report to the program's holder, which its start hands down; by hand no holder reads it.
    nxs::owner::FramesReport report;
    if (const int rc = output.start(); rc != 0) {
        say_line(node + ": the frames port did not start (" + strerror(-rc) + ")");
        (void) report.failed(static_cast<int16_t>(rc));
        return EXIT_FAILED;
    }
    GError *error = nullptr;
    const std::string description = std::string(command.pipeline) + " ! appsink name=" + SINK + " sync=false";
    GstElement *const pipeline = gst_parse_launch(description.c_str(), &error);
    if (pipeline == nullptr || error != nullptr) {
        say_line(node + ": the pipeline does not parse: " + (error != nullptr ? error->message : description));
        g_clear_error(&error);
        if (pipeline != nullptr) {
            gst_object_unref(pipeline);
        }
        (void) report.failed(-EINVAL);
        return EXIT_FAILED;
    }
    const int rc = play(pipeline, node, output, report);
    gst_object_unref(pipeline);
    if (output.dropped() > 0) {
        say_line(node + ": " + std::to_string(output.dropped()) + " frames passed their slot and were not served");
    }

    return rc;
}

} // namespace

} // namespace nxs_gst

int main(const int argc, char **const argv) {
    nxs_gst::Command command{};
    if (!nxs_gst::read_command(argc, argv, command)) {
        fprintf(stderr, "usage: nxs-encoder --frames-fd N <node> <output> <h264|mjpeg> <pipeline>\n");
        return nxs_gst::EXIT_USAGE;
    }
    gst_init(nullptr, nullptr);
    nxs_gst::register_origin_meta();
    signal(SIGINT, nxs_gst::on_signal);
    signal(SIGTERM, nxs_gst::on_signal);

    return nxs_gst::run(command);
}
