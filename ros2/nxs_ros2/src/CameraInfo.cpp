// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/CameraInfo.h"

#include <errno.h>
#include <string.h>

#include <fstream>
#include <sstream>

#include <yaml-cpp/yaml.h>

namespace nxs_ros2 {

namespace {

constexpr std::string_view FILE_SCHEME = "file://";

/// Whether `node` is of `type`: a key the document lacks reads as no node, never as a fault.
bool is(const YAML::Node &node, const YAML::NodeType::value type) {
    return node.IsDefined() && node.Type() == type;
}

/**
 * @brief   The numbers of the matrix under `key`.
 * @return  true where it holds `out.size()` numbers, else false with `error` naming the key.
 */
bool matrix(const YAML::Node &doc, const char *const key, std::vector<double> &out, const size_t count,
            std::string &error) {
    const YAML::Node block = doc[key];
    if (!is(block, YAML::NodeType::Map) || !is(block["data"], YAML::NodeType::Sequence)) {
        error = std::string(key) + ": no data list";
        return false;
    }
    out.clear();
    size_t index = 0;
    for (const YAML::Node &value: block["data"]) {
        if (is(value, YAML::NodeType::Null)) {
            error = std::string(key) + ": value " + std::to_string(index) + " is missing";
            return false;
        }
        double number = 0.0;
        if (!is(value, YAML::NodeType::Scalar) || !YAML::convert<double>::decode(value, number)) {
            error = std::string(key) + ": value " + std::to_string(index) + " is not a number";
            return false;
        }
        out.push_back(number);
        index++;
    }
    if (out.size() != count) {
        error = std::string(key) + ": " + std::to_string(out.size()) + " values, not " + std::to_string(count);
        return false;
    }

    return true;
}

template<size_t N>
bool fixed(const YAML::Node &doc, const char *const key, std::array<double, N> &out, std::string &error) {
    std::vector<double> values;
    if (!matrix(doc, key, values, N, error)) {
        return false;
    }
    std::copy(values.begin(), values.end(), out.begin());

    return true;
}

bool dimension(const YAML::Node &doc, const char *const key, uint32_t &out) {
    const YAML::Node value = doc[key];

    return is(value, YAML::NodeType::Scalar) && YAML::convert<uint32_t>::decode(value, out);
}

} // namespace

Calibration uncalibrated(const uint32_t width, const uint32_t height) {
    return {.width = width, .height = height, .distortion_model = PLUMB_BOB, .d = std::vector<double>(5, 0.0),
            .k = {}, .r = {}, .p = {}};
}

bool parse_calibration(const std::string_view text, Calibration &out, std::string &error) {
    YAML::Node doc;
    try {
        doc = YAML::Load(std::string(text));
    } catch (const YAML::Exception &exc) {
        error = exc.what();
        return false;
    }
    if (!is(doc, YAML::NodeType::Map)) {
        error = "not a calibration document";
        return false;
    }
    Calibration calibration{};
    if (!dimension(doc, "image_width", calibration.width) || !dimension(doc, "image_height", calibration.height)) {
        error = "image_width and image_height are required";
        return false;
    }
    const YAML::Node model = doc["distortion_model"];
    calibration.distortion_model =
        is(model, YAML::NodeType::Scalar) && !model.Scalar().empty() ? model.Scalar() : PLUMB_BOB;
    const YAML::Node distortion = doc["distortion_coefficients"];
    const size_t coefficients =
        is(distortion, YAML::NodeType::Map) && is(distortion["data"], YAML::NodeType::Sequence)
            ? distortion["data"].size()
            : 5;
    if (!matrix(doc, "distortion_coefficients", calibration.d, coefficients, error) ||
        !fixed(doc, "camera_matrix", calibration.k, error) || !fixed(doc, "rectification_matrix", calibration.r, error) ||
        !fixed(doc, "projection_matrix", calibration.p, error)) {
        return false;
    }
    out = std::move(calibration);

    return true;
}

Calibration load_calibration(const std::string_view url, const uint32_t width, const uint32_t height,
                             std::vector<std::string> &notes) {
    if (url.empty()) {
        return uncalibrated(width, height);
    }
    const std::string name(url.substr(0, FILE_SCHEME.size()) == FILE_SCHEME ? url.substr(FILE_SCHEME.size()) : url);
    std::ifstream file(name);
    if (!file) {
        if (errno == ENOENT) {
            notes.push_back("no calibration at " + name + ": camera_info carries zeros");
        } else {
            notes.push_back(name + ": " + strerror(errno) + ": camera_info carries zeros");
        }
        return uncalibrated(width, height);
    }
    std::stringstream text;
    text << file.rdbuf();
    Calibration calibration{};
    if (std::string error; !parse_calibration(text.str(), calibration, error)) {
        notes.push_back(name + ": " + error + ": camera_info carries zeros");
        return uncalibrated(width, height);
    }
    if (calibration.width != width || calibration.height != height) {
        notes.push_back(name + ": calibrated at " + std::to_string(calibration.width) + "x" +
                        std::to_string(calibration.height) + ", the link runs " + std::to_string(width) + "x" +
                        std::to_string(height));
    }

    return calibration;
}

} // namespace nxs_ros2
