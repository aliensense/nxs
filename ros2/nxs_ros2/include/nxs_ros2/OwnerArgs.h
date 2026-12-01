// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <string>

#include "nxs_ros2/CameraLaws.h"

namespace nxs_ros2 {

/**
 * @brief   The frames port's arguments, which both owner mains take from
 *          their starter.
 * @details `frames_fd` is the listener a starter handed down
 *          (`--frames-fd N`), -1 for an owner that serves no port. `depth`
 *          is the session's depth (`--depth N`), 0 for the record's own.
 */
struct PortArgs {
    int frames_fd{-1};
    uint32_t depth{0};
};

/**
 * @brief   What a starter runs `nxs-camera-owner` with.
 * @details `frames` and `frames_data` are the frame library the host
 *          package names and the directory of its data files. `format` is
 *          the session's encoding name, `rgb8` where none is given.
 *          `resource` is the link's resource row in the port's graph image,
 *          `nxs::cam::NO_RESOURCE` where the image names none.
 */
struct OwnerArgs {
    std::string port;
    std::string link;
    std::string frames;
    std::string frames_data;
    std::string format;
    int resource;
    PortArgs served;
};

/**
 * @brief   What a starter runs a link's camera node with.
 *
 * @details `frames` and `frames_data` are the frame library the host
 *          package names and the directory of its data files, which the
 *          node loads into libnxs as they are given. `resource` is the
 *          link's resource row in the port's graph image,
 *          `nxs::cam::NO_RESOURCE` where the image names none. `served`
 *          holds no listener where the starter handed none, and the node
 *          then serves no frames port. `set_command` is the `nxs` tool the
 *          node runs for its parameters' describe and sets
 *          (`--set-command`), `nxs` on the node's path where none is given.
 */
struct NodeArgs {
    std::string port;
    std::string link;
    std::string topic_base;
    std::string camera_info;
    std::string encoding;
    std::string frames;
    std::string frames_data;
    int resource;
    PortArgs served;
    std::string set_command;
};

/**
 * @brief   Take one of the frames port's options: `--frames-fd` or `--depth`.
 * @param   option  The option, `--frames-fd`.
 * @param   value   Its value.
 * @param   out     Receives it.
 * @param   error   Receives the refusal of a value that does not read.
 * @return  1 for an option of the port's whose value reads, 0 for another
 *          option, -1 for a value that does not read.
 */
int take_port_arg(const std::string &option, const std::string &value, PortArgs &out, std::string &error);

/**
 * @brief   The plain main's command line, as a starter writes it.
 * @param   argc   The arguments' count.
 * @param   argv   The arguments.
 * @param   out    Receives them.
 * @param   error  Receives the refusal, the usage line among it.
 * @return  true where the command line reads.
 */
bool parse_owner_args(int argc, const char *const *argv, OwnerArgs &out, std::string &error);

/**
 * @brief   The camera node's command line, as a starter writes it.
 * @param   argc   The arguments' count.
 * @param   argv   The arguments.
 * @param   out    Receives them.
 * @param   error  Receives the refusal, the usage line among it.
 * @return  true where the command line reads.
 */
bool parse_node_args(int argc, const char *const *argv, NodeArgs &out, std::string &error);

/**
 * @brief   Set the session's depth in the link's record before the open:
 *          its `NXS_FRAMES_DEPTH_KEY` line rewritten, or added.
 * @param   record  The link's capture record, from `nxs_capture_of`.
 * @param   depth   The depth; 0 leaves the record as it is.
 * @return  0, or `-ENOSPC` for a record with no room for the line.
 */
int set_depth(nxs_capture &record, uint32_t depth);

} // namespace nxs_ros2
