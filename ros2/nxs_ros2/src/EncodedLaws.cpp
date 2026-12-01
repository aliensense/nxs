// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/EncodedLaws.h"

#include <errno.h>
#include <string.h>

#include <algorithm>
#include <vector>

namespace nxs_ros2 {

namespace {

constexpr const char *USAGE = "usage: encoded_node <node> <output> --link <port>/<link> [--topic-base nxs]";
/// An H.264 unit's type in the low bits of its header byte, and the type of a key frame's slice.
constexpr uint8_t NAL_TYPE_MASK = 0x1F;
constexpr uint8_t NAL_IDR = 5;
/// The start code before each unit of an access unit, its last three bytes.
constexpr uint8_t START_CODE[] = {0, 0, 1};

/**
 * @brief   One stream as the loop reads it: whether its topic waits to be
 *          advertised, the encoder's number of its last frame, the gaps
 *          counted since the last report, and whether an H.264 stream waits
 *          for its next key frame since a gap.
 */
struct StreamState {
    bool fresh;
    bool numbered;
    uint64_t last;
    uint64_t gaps;
    bool keyless;
    int64_t reported;
};

/**
 * @brief   A frame's number in the encoder's own count read against the
 *          last: a gap is counted, and an H.264 stream then waits for a key
 *          frame. A camera frame the encoder never took leaves no gap in
 *          that count, and the stream it wrote has no break there.
 */
void number(StreamState &stream, const nxs_frame &frame) {
    if (stream.numbered && frame.index != stream.last + 1) {
        stream.gaps++;
        stream.keyless = frame.format == NXS_FRAME_H264;
    }
    stream.numbered = true;
    stream.last = frame.index;
}

/// The gaps counted since the last report, said once a report's period has passed.
void report(StreamState &stream, EncodedSinkI &sink, const int64_t now_ns) {
    if (now_ns - stream.reported < REPORT_NS) {
        return;
    }
    if (stream.gaps > 0) {
        sink.log("gaps in the frame numbers: " + std::to_string(stream.gaps));
    }
    stream.gaps = 0;
    stream.reported = now_ns;
}

/// The line of the session's end: the owner's line where the session names one.
int ended(EncodedSourceI &source, EncodedSinkI &sink, const int rc) {
    if (rc == -EPIPE) {
        sink.log("nobody serves the output any more");
        return 1;
    }
    const std::string why = source.refusal();
    sink.log("the session ended (" + (why.empty() ? std::string(strerror(-rc)) : why) + ")");

    return 1;
}

/// A held frame's image copied into the message's buffer and published, none while the stream waits for a key frame.
int deliver(EncodedSourceI &source, EncodedSinkI &sink, const nxs_frame &frame, const int64_t stamp,
            StreamState &stream) {
    size_t bytes = 0;
    if (const int rc = source.bytes(frame, bytes); rc != 0) {
        return rc;
    }
    const std::span<uint8_t> image = sink.buffer(bytes).first(bytes);
    if (const int rc = source.copy(frame, image); rc != 0) {
        return rc;
    }
    if (stream.keyless && !h264_key_frame(image)) {
        return 0;
    }
    stream.keyless = false;

    return sink.publish(stamp, image);
}

/**
 * @brief   One held frame: its stream advertised where it is the first of
 *          one, then published at its camera frame's stamp while a
 *          subscriber takes it.
 * @return  0, or 1 for a frame that ends the node.
 */
int pass(EncodedSourceI &source, EncodedSinkI &sink, const nxs_frame &frame, const int64_t stamp,
         StreamState &stream) {
    if (stream.fresh) {
        const EncodedTopic *const topic = encoded_topic(frame.format);
        if (topic == nullptr) {
            sink.log(std::string("the output serves ") + nxs::cam::format_name(frame.format) +
                     " frames, which are no encoded stream");
            return 1;
        }
        if (sink.stream(*topic, frame) != 0) {
            return 1;
        }
        stream.fresh = false;
        // A stream's first frames decode against a key frame it never served.
        stream.keyless = frame.format == NXS_FRAME_H264;
    }
    if (!sink.taken()) {
        // The frames a subscriber takes next decode against the ones nobody took.
        stream.keyless = frame.format == NXS_FRAME_H264;
        return 0;
    }
    if (const int rc = deliver(source, sink, frame, stamp, stream); rc != 0) {
        sink.log("frame " + std::to_string(frame.index) + " was not read (" + strerror(-rc) + ")");
        return 1;
    }

    return 0;
}

/**
 * @brief   One held frame read against its camera frame's stamp: its number counted, then the frame passed.
 * @return  0, or 1 for a frame that names no camera frame or ends the node.
 */
int take(EncodedSourceI &source, EncodedSinkI &sink, const ClockI &clock, const nxs_frame &frame,
         StreamState &stream) {
    int64_t realtime_ns = 0;
    uint64_t camera_number = 0;
    if (const int rc = source.origin(frame, realtime_ns, camera_number); rc != 0) {
        sink.log("frame " + std::to_string(frame.index) + " names no camera frame (" + strerror(-rc) + ")");
        return 1;
    }
    number(stream, frame);
    report(stream, sink, clock.monotonic_ns());

    return pass(source, sink, frame, realtime_ns, stream);
}

/// `<port>/<link>` split at its one slash, neither side empty.
bool link_of(const std::string &value, EncodedArgs &args) {
    const size_t slash = value.find('/');
    if (slash == std::string::npos || slash == 0 || slash + 1 == value.size() ||
        value.find('/', slash + 1) != std::string::npos) {
        return false;
    }
    args.port = value.substr(0, slash);
    args.link = value.substr(slash + 1);

    return true;
}

/// Take an option's value into `args`: empty, else the refusal.
std::string take_option(const std::string &option, const std::string &value, EncodedArgs &args) {
    if (option == "--topic-base") {
        args.topic_base = value;
        return "";
    }
    if (option != "--link") {
        return "unknown option " + option;
    }

    return link_of(value, args) ? "" : "--link is <port>/<link>, not " + value;
}

} // namespace

bool h264_key_frame(const std::span<const uint8_t> unit) {
    const std::span<const uint8_t> code(START_CODE);
    for (auto at = std::search(unit.begin(), unit.end(), code.begin(), code.end()); at != unit.end();
         at = std::search(at + 1, unit.end(), code.begin(), code.end())) {
        if (const auto header = at + code.size(); header != unit.end() && (*header & NAL_TYPE_MASK) == NAL_IDR) {
            return true;
        }
    }

    return false;
}

const EncodedTopic *encoded_topic(const uint32_t format) {
    for (const EncodedTopic &topic: ENCODED_TOPICS) {
        if (topic.format == format) {
            return &topic;
        }
    }

    return nullptr;
}

bool parse_encoded_args(const int argc, const char *const *const argv, EncodedArgs &out, std::string &error) {
    EncodedArgs args{.node = "", .output = "", .port = "", .link = "", .topic_base = "nxs"};
    const auto refuse = [&error](const std::string &why) {
        error = std::string(USAGE) + "\nencoded_node: " + why;
        return false;
    };
    std::vector<std::string> positional;
    for (int i = 1; i < argc; i++) {
        const std::string arg = argv[i];
        if (arg.rfind("--", 0) != 0) {
            positional.push_back(arg);
            continue;
        }
        if (i + 1 >= argc) {
            return refuse(arg + " takes a value");
        }
        if (const std::string why = take_option(arg, argv[++i], args); !why.empty()) {
            return refuse(why);
        }
    }
    if (positional.size() != 2 || args.link.empty()) {
        return refuse("the node, the output and --link are required");
    }
    args.node = positional[0];
    args.output = positional[1];
    out = std::move(args);

    return true;
}

int run_encoded(EncodedSourceI &source, EncodedSinkI &sink, const ClockI &clock, const std::function<bool()> &stop) {
    StreamState stream{.fresh = true, .numbered = false, .last = 0, .gaps = 0, .keyless = false,
                       .reported = clock.monotonic_ns()};
    while (!stop()) {
        report(stream, sink, clock.monotonic_ns());
        nxs_frame frame{};
        const int rc = source.next(FRAME_WAIT_NS, frame);
        if (rc == -ETIMEDOUT) {
            continue;
        }
        if (rc == -ESTALE) {
            // A new stream numbers its frames afresh and starts at the frame it serves first.
            stream = {.fresh = true, .numbered = false, .last = 0, .gaps = stream.gaps, .keyless = false,
                      .reported = stream.reported};
            continue;
        }
        if (rc != 0) {
            return ended(source, sink, rc);
        }
        const int passed = take(source, sink, clock, frame, stream);
        if (const int released = source.release(frame); released != 0) {
            sink.log("frame " + std::to_string(frame.index) + " did not go back to its session (" +
                     strerror(-released) + ")");
            return 1;
        }
        if (passed != 0) {
            return passed;
        }
    }

    return 0;
}

int attach_served(const std::function<int()> &attach, const std::function<bool()> &stop,
                  const std::function<void()> &pause) {
    int err = attach();
    while (err == ENOENT) {
        if (stop()) {
            return ECANCELED;
        }
        pause();
        err = attach();
    }

    return err;
}

} // namespace nxs_ros2
