cmake_minimum_required(VERSION 3.16)
project(nxs_ros2 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_compile_options(-Wall -Wextra -Werror)

find_package(ament_cmake REQUIRED)
find_package(diagnostic_msgs REQUIRED)
find_package(foxglove_msgs QUIET)
find_package(image_transport REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(yaml_cpp_vendor REQUIRED)
find_package(yaml-cpp REQUIRED)

# The encoded node's H.264 is Foxglove's video message: it is built where the
# ament path carries foxglove_msgs, and JPEG alone where it does not.
set(NXS_ROS2_H264 ${foxglove_msgs_FOUND})
if(NXS_ROS2_H264)
    message(STATUS "nxs_ros2: the encoded node publishes JPEG and H.264 (foxglove_msgs found)")
else()
    message(STATUS "nxs_ros2: the encoded node publishes JPEG alone, no H.264 (foxglove_msgs not found)")
endif()

# yaml-cpp's own target carries its include directory: a vendored yaml-cpp
# lives outside the system's.
if(TARGET yaml-cpp::yaml-cpp)
    set(NXS_YAML_CPP yaml-cpp::yaml-cpp)
else()
    set(NXS_YAML_CPP yaml-cpp)
endif()

# libnxs as the tool ships it: the library, the C ABI's header beside it and
# the private tree of the frame consumer laws' headers, which `nxs install`
# names when it builds the package.
set(NXS_LIBRARY "" CACHE FILEPATH "libnxs, the library the camera node links")
set(NXS_INCLUDE_DIR "" CACHE PATH "the directory that holds redbrain/nxs/nxs.h")
set(NXS_PRIVATE_INCLUDE_DIR "" CACHE PATH "the directory that holds redbrain/nxs/FrameConsumer.h")
if(NOT EXISTS "${NXS_LIBRARY}" OR NOT EXISTS "${NXS_INCLUDE_DIR}/redbrain/nxs/nxs.h"
   OR NOT EXISTS "${NXS_PRIVATE_INCLUDE_DIR}/redbrain/nxs/FrameConsumer.h")
    message(FATAL_ERROR "NXS_LIBRARY, NXS_INCLUDE_DIR and NXS_PRIVATE_INCLUDE_DIR name libnxs and its headers: "
                        "'${NXS_LIBRARY}', '${NXS_INCLUDE_DIR}', '${NXS_PRIVATE_INCLUDE_DIR}'")
endif()
add_library(nxs SHARED IMPORTED)
set_target_properties(nxs PROPERTIES IMPORTED_LOCATION "${NXS_LIBRARY}"
                                     INTERFACE_INCLUDE_DIRECTORIES "${NXS_INCLUDE_DIR};${NXS_PRIVATE_INCLUDE_DIR}")
get_filename_component(NXS_LIBRARY_DIR "${NXS_LIBRARY}" DIRECTORY)
# The camera library beside libnxs, as the tool ships them: the camera node
# follows the camera's controls through it (`nxs_camera_events_open`).
set(NXS_CAMERA_LIBRARY "${NXS_LIBRARY_DIR}/${CMAKE_SHARED_LIBRARY_PREFIX}nxs-camera${CMAKE_SHARED_LIBRARY_SUFFIX}")
if(NOT EXISTS "${NXS_CAMERA_LIBRARY}")
    message(FATAL_ERROR "the camera library is not beside libnxs: '${NXS_CAMERA_LIBRARY}'")
endif()
add_library(nxs-camera SHARED IMPORTED)
set_target_properties(nxs-camera PROPERTIES IMPORTED_LOCATION "${NXS_CAMERA_LIBRARY}")

# The node is a link's owner: its frame loop serves the link's frames port
# beside the topics, over the socket and the sealed slots of Linux, through
# the camera family's owner side, whose directory `nxs install` names.
set(NXS_FRAMES_PORT_DIR "" CACHE PATH "the directory of the camera family's frames_port.cmake")
if(NOT EXISTS "${NXS_FRAMES_PORT_DIR}/frames_port.cmake")
    message(FATAL_ERROR "NXS_FRAMES_PORT_DIR names the camera family's owner side of the frames port: "
                        "'${NXS_FRAMES_PORT_DIR}'")
endif()
include(${NXS_FRAMES_PORT_DIR}/frames_port.cmake)
find_package(Threads REQUIRED)
add_executable(camera_node
        src/CameraNode.cpp
        src/CameraInfo.cpp
        src/CameraLaws.cpp
        src/CameraParameters.cpp
        src/Json.cpp
        src/ParameterLaws.cpp
        src/LibnxsFrames.cpp
        src/OwnerArgs.cpp
        src/PortAdapters.cpp
        ${NXS_FRAMES_PORT_SOURCES})
target_include_directories(camera_node PRIVATE include ${NXS_FRAMES_PORT_INCLUDE_DIR})
target_link_libraries(camera_node PRIVATE
        nxs
        nxs-camera
        Threads::Threads
        image_transport::image_transport
        rclcpp::rclcpp
        ${NXS_YAML_CPP}
        ${diagnostic_msgs_TARGETS}
        ${sensor_msgs_TARGETS})
# The node finds libnxs and the camera library where the tool keeps them, whoever runs it.
set_target_properties(camera_node PROPERTIES INSTALL_RPATH "${NXS_LIBRARY_DIR}")

# The encoded node: an encoded frames output, the encoder's, attached through
# libnxs and published beside the camera link's topics.
add_executable(encoded_node
        src/EncodedNode.cpp
        src/EncodedLaws.cpp
        src/CameraLaws.cpp)
target_include_directories(encoded_node PRIVATE include ${NXS_FRAMES_PORT_INCLUDE_DIR})
target_link_libraries(encoded_node PRIVATE
        nxs
        rclcpp::rclcpp
        ${sensor_msgs_TARGETS})
set_target_properties(encoded_node PROPERTIES INSTALL_RPATH "${NXS_LIBRARY_DIR}")
if(NXS_ROS2_H264)
    target_compile_definitions(encoded_node PRIVATE NXS_ROS2_H264=1)
    target_link_libraries(encoded_node PRIVATE ${foxglove_msgs_TARGETS})
endif()

install(TARGETS camera_node encoded_node RUNTIME DESTINATION lib/${PROJECT_NAME})
install(FILES launch/foxglove.launch.py launch/foxglove-tune.json DESTINATION share/${PROJECT_NAME}/launch)

if(BUILD_TESTING)
    # The calibration file's reading, run with `colcon test`.
    add_executable(test_camera_info test/test_camera_info.cpp src/CameraInfo.cpp)
    target_include_directories(test_camera_info PRIVATE include)
    target_link_libraries(test_camera_info PRIVATE ${NXS_YAML_CPP})
    # Its checks are asserts, which a release build would compile out.
    target_compile_options(test_camera_info PRIVATE -UNDEBUG)
    add_test(NAME test_camera_info COMMAND test_camera_info)
endif()

ament_package()
