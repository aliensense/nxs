// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

// A link's calibration file as the camera node reads it: the
// camera_info_manager YAML's matrices, the zeros of an absent or broken
// file with the note the node logs, and a file of another geometry named.

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#include <fstream>
#include <string>
#include <vector>

#include <nxs_ros2/CameraInfo.h>

using namespace nxs_ros2;

namespace {

constexpr const char *CALIBRATION = "image_width: 2064\n"
                                    "image_height: 1552\n"
                                    "camera_name: cam1_A\n"
                                    "distortion_model: plumb_bob\n"
                                    "distortion_coefficients: {rows: 1, cols: 5, data: [-0.1, 0.02, 0, 0, 0]}\n"
                                    "camera_matrix: {rows: 3, cols: 3, data: [1000, 0, 1032, 0, 1000, 776, 0, 0, 1]}\n"
                                    "rectification_matrix: {rows: 3, cols: 3, data: [1, 0, 0, 0, 1, 0, 0, 0, 1]}\n"
                                    "projection_matrix: {rows: 3, cols: 4, data: [1000, 0, 1032, 0, 0, 1000, 776, 0, "
                                    "0, 0, 1, 0]}\n";

std::string write_file(const std::string &text) {
    char path[] = "/tmp/nxs-camera-info-XXXXXX";
    const int fd = mkstemp(path);
    assert(fd >= 0);
    close(fd);
    std::ofstream(path) << text;

    return path;
}

bool zeros(const Calibration &calibration, const uint32_t width, const uint32_t height) {
    const Calibration none = uncalibrated(width, height);

    return calibration.width == width && calibration.height == height && calibration.d == none.d &&
           calibration.k == none.k && calibration.p == none.p && calibration.distortion_model == PLUMB_BOB;
}

void test_the_matrices_are_the_files() {
    Calibration calibration{};
    std::string error;
    assert(parse_calibration(CALIBRATION, calibration, error));
    assert(calibration.width == 2064 && calibration.height == 1552);
    assert(calibration.d == (std::vector<double>{-0.1, 0.02, 0, 0, 0}));
    assert(calibration.k[0] == 1000 && calibration.k[2] == 1032 && calibration.k[8] == 1);
    assert(calibration.p[2] == 1032 && calibration.p[10] == 1);
}

void test_an_absent_file_is_zeros_with_a_note() {
    std::vector<std::string> notes;
    const Calibration calibration = load_calibration("file:///nonexistent/cam1_A.yaml", 2064, 1552, notes);
    assert(zeros(calibration, 2064, 1552));
    assert(notes == std::vector<std::string>{"no calibration at /nonexistent/cam1_A.yaml: camera_info carries zeros"});
    notes.clear();
    assert(zeros(load_calibration("", 2064, 1552, notes), 2064, 1552) && notes.empty());
}

void test_a_file_of_another_geometry_is_named() {
    const std::string path = write_file(CALIBRATION);
    std::vector<std::string> notes;
    const Calibration calibration = load_calibration("file://" + path, 1920, 1080, notes);
    assert(calibration.width == 2064 && calibration.k[0] == 1000);
    assert(notes == std::vector<std::string>{path + ": calibrated at 2064x1552, the link runs 1920x1080"});
    unlink(path.c_str());
}

void test_a_broken_file_is_zeros_naming_the_fault() {
    const struct {
        const char *text;
        const char *fault;
    } cases[] = {
        {"- a list\n", "not a calibration document"},
        {"image_width: 4\n", "image_width and image_height are required"},
        {"image_width: 4\nimage_height: 2\ndistortion_coefficients: {data: [0, 0, 0, 0, 0]}\n",
         "camera_matrix: no data list"},
        {"image_width: 4\nimage_height: 2\ndistortion_coefficients: {data: [0, ~, 0, 0, 0]}\n",
         "distortion_coefficients: value 1 is missing"},
        {"image_width: 4\nimage_height: 2\ndistortion_coefficients: {data: [0, x, 0, 0, 0]}\n",
         "distortion_coefficients: value 1 is not a number"},
        {"image_width: 4\nimage_height: 2\ndistortion_coefficients: {data: [0]}\ncamera_matrix: {data: [1, 2]}\n",
         "camera_matrix: 2 values, not 9"},
    };
    for (const auto &[text, fault]: cases) {
        const std::string path = write_file(text);
        std::vector<std::string> notes;
        assert(zeros(load_calibration(path, 4, 2, notes), 4, 2));
        assert(notes.size() == 1 && notes[0] == path + ": " + fault + ": camera_info carries zeros");
        unlink(path.c_str());
    }
}

} // namespace

int main() {
    test_the_matrices_are_the_files();
    test_an_absent_file_is_zeros_with_a_note();
    test_a_file_of_another_geometry_is_named();
    test_a_broken_file_is_zeros_naming_the_fault();
    printf("test_camera_info: all passed\n");

    return 0;
}
