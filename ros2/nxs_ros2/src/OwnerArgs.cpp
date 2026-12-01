// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/OwnerArgs.h"

#include <limits.h>

namespace nxs_ros2 {

namespace {

constexpr const char *NODE_USAGE =
    "usage: camera_node <port> <link> --frames LIBRARY [--frames-data DIR] [--resource N] "
    "[--topic-base nxs] [--camera-info URL] [--encoding rgb8|mono8|bayer_rggb8|bayer_rggb16] "
    "[--frames-fd N] [--depth N] [--set-command NXS]";
constexpr const char *OWNER_USAGE =
    "usage: nxs-camera-owner <port> <link> --frames LIBRARY [--frames-data DIR] [--resource N] "
    "[--format rgb8|mono8|nv12|bayer_rggb8|bayer_rggb16] --frames-fd N [--depth N]";

/// A whole number of `value`'s whole text, at most `most`.
bool whole(const std::string &value, const unsigned long long most, unsigned long long &out) {
    if (value.empty() || value[0] < '0' || value[0] > '9') {
        return false;
    }
    char *end = nullptr;
    errno = 0;
    const unsigned long long number = strtoull(value.c_str(), &end, 10);
    if (errno != 0 || *end != '\0' || number > most) {
        return false;
    }
    out = number;

    return true;
}

/**
 * @brief   Take an option both mains read the same way: the frame library,
 *          its data, the resource row and the port's two.
 * @return  1 for such an option whose value reads, 0 for another option,
 *          -1 with `error` set for a value that does not read.
 */
int take_shared_arg(const std::string &option, const std::string &value, std::string &frames,
                    std::string &frames_data, int &resource, PortArgs &served, std::string &error) {
    if (option == "--frames") {
        frames = value;
    } else if (option == "--frames-data") {
        frames_data = value;
    } else if (option == "--resource") {
        unsigned long long row = 0;
        if (!whole(value, NXS_GRAPH_RESOURCES - 1, row)) {
            error = "--resource is a resource row below " + std::to_string(NXS_GRAPH_RESOURCES) + ", not " + value;
            return -1;
        }
        resource = static_cast<int>(row);
    } else {
        return take_port_arg(option, value, served, error);
    }

    return 1;
}

} // namespace

int take_port_arg(const std::string &option, const std::string &value, PortArgs &out, std::string &error) {
    unsigned long long number = 0;
    if (option == "--frames-fd") {
        if (!whole(value, INT_MAX, number)) {
            error = "--frames-fd is a descriptor's number, not " + value;
            return -1;
        }
        out.frames_fd = static_cast<int>(number);
    } else if (option == "--depth") {
        if (!whole(value, UINT32_MAX, number) || number == 0) {
            error = "--depth is a whole number of frames from 1, not " + value;
            return -1;
        }
        out.depth = static_cast<uint32_t>(number);
    } else {
        return 0;
    }

    return 1;
}

bool parse_owner_args(const int argc, const char *const *const argv, OwnerArgs &out, std::string &error) {
    OwnerArgs args{.port = "", .link = "", .frames = "", .frames_data = "", .format = "rgb8",
                   .resource = nxs::cam::NO_RESOURCE, .served = {}};
    const auto refuse = [&error](const std::string &why) {
        error = std::string(OWNER_USAGE) + "\nnxs-camera-owner: " + why;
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
        const std::string value = argv[++i];
        std::string why;
        if (const int taken = take_shared_arg(arg, value, args.frames, args.frames_data, args.resource, args.served,
                                              why);
            taken < 0) {
            return refuse(why);
        } else if (taken > 0) {
            continue;
        }
        if (arg != "--format") {
            return refuse("unknown option " + arg);
        }
        // An RGBA8 buffer is only ever a shared device buffer's: no session opens in it.
        if (uint32_t format = 0; !nxs::cam::format_of(value.c_str(), format) || format == NXS_FRAME_RGBA8) {
            return refuse("--format is rgb8, mono8, nv12, bayer_rggb8 or bayer_rggb16, not " + value);
        }
        args.format = value;
    }
    if (positional.size() != 2 || args.frames.empty() || args.served.frames_fd < 0) {
        return refuse("the port, the link, --frames and --frames-fd are required");
    }
    args.port = positional[0];
    args.link = positional[1];
    out = std::move(args);

    return true;
}

bool parse_node_args(const int argc, const char *const *const argv, NodeArgs &out, std::string &error) {
    NodeArgs args{.port = "", .link = "", .topic_base = "nxs", .camera_info = "", .encoding = "rgb8", .frames = "",
                  .frames_data = "", .resource = nxs::cam::NO_RESOURCE, .served = {}, .set_command = "nxs"};
    const auto refuse = [&error](const std::string &why) {
        error = std::string(NODE_USAGE) + "\ncamera_node: " + why;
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
        const std::string value = argv[++i];
        std::string why;
        if (const int taken = take_shared_arg(arg, value, args.frames, args.frames_data, args.resource, args.served,
                                              why);
            taken < 0) {
            return refuse(why);
        } else if (taken > 0) {
            continue;
        }
        if (arg == "--topic-base") {
            args.topic_base = value;
        } else if (arg == "--camera-info") {
            args.camera_info = value;
        } else if (arg == "--encoding") {
            // A session hands out NV12 to a program, never to a topic, and RGBA8 to no one.
            if (uint32_t format = 0; !nxs::cam::format_of(value.c_str(), format) || format == NXS_FRAME_NV12
                                     || format == NXS_FRAME_RGBA8) {
                return refuse("--encoding is rgb8, mono8, bayer_rggb8 or bayer_rggb16, not " + value);
            }
            args.encoding = value;
        } else if (arg == "--set-command") {
            if (value.empty()) {
                return refuse("--set-command names the nxs tool, not an empty word");
            }
            args.set_command = value;
        } else {
            return refuse("unknown option " + arg);
        }
    }
    if (positional.size() != 2 || args.frames.empty()) {
        return refuse("the port, the link and --frames are required");
    }
    args.port = positional[0];
    args.link = positional[1];
    out = std::move(args);

    return true;
}

int set_depth(nxs_capture &record, const uint32_t depth) {
    if (depth == 0) {
        return 0;
    }
    // The record's other lines in their order, then the one depth line: a
    // library reads a key's first line, so no line the record had may stay.
    char text[NXS_CAPTURE_TEXT_LEN]{};
    size_t used = 0;
    const auto put = [&text, &used](const char *const from, const size_t len) {
        if (used + len >= sizeof(text)) {
            return false;
        }
        memcpy(text + used, from, len);
        used += len;
        return true;
    };
    const size_t key_len = strlen(NXS_FRAMES_DEPTH_KEY);
    const size_t len = strnlen(record.text, sizeof(record.text));
    for (size_t at = 0; at < len;) {
        const char *const line = record.text + at;
        const auto *const end = static_cast<const char *>(memchr(line, '\n', len - at));
        const size_t line_len = end != nullptr ? static_cast<size_t>(end - line) : len - at;
        at += line_len + 1;
        if (line_len > key_len && memcmp(line, NXS_FRAMES_DEPTH_KEY, key_len) == 0 && line[key_len] == '=') {
            continue;
        }
        if (!put(line, line_len) || !put("\n", 1)) {
            return -ENOSPC;
        }
    }
    const std::string stated = std::string(NXS_FRAMES_DEPTH_KEY) + "=" + std::to_string(depth) + "\n";
    if (!put(stated.c_str(), stated.size())) {
        return -ENOSPC;
    }
    memcpy(record.text, text, sizeof(record.text));

    return 0;
}

} // namespace nxs_ros2
