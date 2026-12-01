// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

#include <array>
#include <string>
#include <string_view>
#include <vector>

namespace nxs_ros2 {

/// The distortion model an uncalibrated link publishes under.
constexpr const char *PLUMB_BOB = "plumb_bob";

/**
 * @brief   The `sensor_msgs/CameraInfo` fields a calibration file carries.
 */
struct Calibration {
    uint32_t width;
    uint32_t height;
    std::string distortion_model;
    std::vector<double> d;
    std::array<double, 9> k;
    std::array<double, 9> r;
    std::array<double, 12> p;
};

/**
 * @brief   The zeros an uncalibrated link publishes: every consumer reads
 *          an all-zero `k` as no calibration.
 * @param   width   The link's pixels a row.
 * @param   height  Its rows.
 * @return  Five zero distortion coefficients and zero matrices.
 */
Calibration uncalibrated(uint32_t width, uint32_t height);

/**
 * @brief   A camera_info_manager YAML document as a calibration.
 * @param   text   The document.
 * @param   out    Receives the calibration.
 * @param   error  Receives why the document is refused: no mapping, no
 *                 geometry, a matrix without its data list, of another
 *                 size, or with a value missing or not a number, each
 *                 naming the key.
 * @return  true where the document reads.
 */
bool parse_calibration(std::string_view text, Calibration &out, std::string &error);

/**
 * @brief   A link's calibration from its file, else the zeros.
 * @param   url     A `file://` URL or a path; empty for none.
 * @param   width   The link's pixels a row.
 * @param   height  Its rows.
 * @param   notes   Receives the lines the node logs once: the file
 *                  absent, unreadable, or calibrated at another geometry.
 * @return  The calibration.
 */
Calibration load_calibration(std::string_view url, uint32_t width, uint32_t height, std::vector<std::string> &notes);

} // namespace nxs_ros2
