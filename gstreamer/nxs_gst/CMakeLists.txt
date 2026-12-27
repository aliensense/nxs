cmake_minimum_required(VERSION 3.16)
project(nxs_gst LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_compile_options(-Wall -Wextra -Werror)

find_package(PkgConfig REQUIRED)
# A changed stream renegotiates through gst_base_src_negotiate, which GStreamer 1.18 adds, and a camera frame's
# origin rides a custom meta, which 1.20 adds.
pkg_check_modules(GST REQUIRED IMPORTED_TARGET gstreamer-1.0>=1.20 gstreamer-base-1.0>=1.18 gstreamer-video-1.0
                  gstreamer-allocators-1.0)

set(NXSSRC_VERSION "0.0.0" CACHE STRING "the release the element is built from")

# libnxs as the tool ships it, the library, the C ABI's headers beside it and
# the private tree of the frame consumer laws' headers, and the camera
# family's owner side of a frames port, whose directory `nxs install` names;
# inside the source tree, its own target, the one include directory and the
# family's directory.
if(TARGET nxs)
    set(NXS_INCLUDE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../../include")
    set(NXS_PRIVATE_INCLUDE_DIR "${NXS_INCLUDE_DIR}")
    set(NXS_LIBRARY_DIR "$<TARGET_FILE_DIR:nxs>")
    set(NXS_FRAMES_PORT_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../nxs/camera/frames_port")
else()
    set(NXS_LIBRARY "" CACHE FILEPATH "libnxs, the library the element links")
    set(NXS_INCLUDE_DIR "" CACHE PATH "the directory that holds the C ABI's headers")
    set(NXS_PRIVATE_INCLUDE_DIR "" CACHE PATH "the directory that holds the frame consumer laws' headers")
    if(NOT EXISTS "${NXS_LIBRARY}" OR NOT EXISTS "${NXS_INCLUDE_DIR}/redbrain/nxs/nxs_camera.h"
       OR NOT EXISTS "${NXS_PRIVATE_INCLUDE_DIR}/redbrain/nxs/FrameConsumer.h")
        message(FATAL_ERROR "NXS_LIBRARY, NXS_INCLUDE_DIR and NXS_PRIVATE_INCLUDE_DIR name libnxs and its headers: "
                            "'${NXS_LIBRARY}', '${NXS_INCLUDE_DIR}', '${NXS_PRIVATE_INCLUDE_DIR}'")
    endif()
    add_library(nxs SHARED IMPORTED)
    set_target_properties(nxs PROPERTIES IMPORTED_LOCATION "${NXS_LIBRARY}")
    get_filename_component(NXS_LIBRARY_DIR "${NXS_LIBRARY}" DIRECTORY)
    # The camera library beside libnxs, as the tool ships them.
    set(NXS_CAMERA_LIBRARY "${NXS_LIBRARY_DIR}/${CMAKE_SHARED_LIBRARY_PREFIX}nxs-camera${CMAKE_SHARED_LIBRARY_SUFFIX}")
    if(NOT EXISTS "${NXS_CAMERA_LIBRARY}")
        message(FATAL_ERROR "the camera library is not beside libnxs: '${NXS_CAMERA_LIBRARY}'")
    endif()
    add_library(nxs-camera SHARED IMPORTED)
    set_target_properties(nxs-camera PROPERTIES IMPORTED_LOCATION "${NXS_CAMERA_LIBRARY}")
    set(NXS_FRAMES_PORT_DIR "" CACHE PATH "the directory of the camera family's frames_port.cmake")
    if(NOT EXISTS "${NXS_FRAMES_PORT_DIR}/frames_port.cmake")
        message(FATAL_ERROR "NXS_FRAMES_PORT_DIR names the camera family's owner side of the frames port: "
                            "'${NXS_FRAMES_PORT_DIR}'")
    endif()
endif()
include(${NXS_FRAMES_PORT_DIR}/frames_port.cmake)

# GStreamer finds a plugin by its file's name: libgstnxs registers the plugin `nxs`.
add_library(gstnxs MODULE src/nxssrc.cpp src/LinkSource.cpp src/EventsTaker.cpp src/FrameMaps.cpp
            src/SessionShare.cpp src/CarriedMemory.cpp src/FrameOrigin.cpp src/LinkClaim.cpp)
target_include_directories(gstnxs PRIVATE "${NXS_INCLUDE_DIR}" "${NXS_PRIVATE_INCLUDE_DIR}")
target_compile_definitions(gstnxs PRIVATE NXSSRC_VERSION="${NXSSRC_VERSION}")
target_link_libraries(gstnxs PRIVATE nxs PkgConfig::GST)
# The element follows the camera's controls through libnxs-camera's taker of a
# node's control events, which the library carries on Linux alone: elsewhere
# the taker's calls bind as the element loads, to the process that defines them.
set(NXS_EVENTS_CALLS nxs_camera_events_open nxs_camera_events_status nxs_camera_events_close)
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    target_link_libraries(gstnxs PRIVATE nxs-camera)
elseif(APPLE)
    list(TRANSFORM NXS_EVENTS_CALLS PREPEND "LINKER:-U,_")
    target_link_options(gstnxs PRIVATE ${NXS_EVENTS_CALLS})
endif()
# The element finds libnxs where the tool keeps it, whoever runs the pipeline.
set_target_properties(gstnxs PROPERTIES PREFIX "lib" BUILD_RPATH "${NXS_LIBRARY_DIR}"
                                        INSTALL_RPATH "${NXS_LIBRARY_DIR}")
install(TARGETS gstnxs LIBRARY DESTINATION .)

# The encoder program: a pipeline that ends in the encoder's frames output,
# which it serves through the camera family's owner side. `nxs install` names
# the directory it lands in, the install's prefix by default.
find_package(Threads REQUIRED)
add_executable(nxs-encoder src/EncoderMain.cpp src/EncodedOutput.cpp src/StampRing.cpp src/FrameOrigin.cpp
               ${NXS_FRAMES_PORT_SOURCES})
target_include_directories(nxs-encoder PRIVATE "${NXS_INCLUDE_DIR}" "${NXS_PRIVATE_INCLUDE_DIR}"
                           "${NXS_FRAMES_PORT_INCLUDE_DIR}")
target_link_libraries(nxs-encoder PRIVATE nxs PkgConfig::GST Threads::Threads)
set_target_properties(nxs-encoder PROPERTIES BUILD_RPATH "${NXS_LIBRARY_DIR}" INSTALL_RPATH "${NXS_LIBRARY_DIR}")
set(NXS_ENCODER_DIR "${CMAKE_INSTALL_PREFIX}" CACHE PATH "the directory the encoder program lands in")
install(TARGETS nxs-encoder RUNTIME DESTINATION "${NXS_ENCODER_DIR}")

# The element's caps, stamps and metas over the source tree's test frame
# library, which hands paced frames of known stamps. The test exports its fake
# taker of a node's control events, which the element's calls bind to.
if(TARGET testframes)
    add_executable(test_nxssrc test/test_nxssrc.cpp)
    target_include_directories(test_nxssrc PRIVATE "${NXS_INCLUDE_DIR}" "${NXS_PRIVATE_INCLUDE_DIR}")
    target_link_libraries(test_nxssrc PRIVATE nxs PkgConfig::GST ${CMAKE_DL_LIBS})
    # Its checks are asserts, which a release build would compile out.
    target_compile_options(test_nxssrc PRIVATE -UNDEBUG)
    target_compile_definitions(test_nxssrc PRIVATE NXS_TESTFRAMES_PATH="$<TARGET_FILE:testframes>")
    set_target_properties(test_nxssrc PROPERTIES ENABLE_EXPORTS ON)
    add_dependencies(test_nxssrc gstnxs testframes)
    add_test(NAME test_nxssrc COMMAND test_nxssrc)
    # The element from this build alone, in a registry of the test's own, loaded
    # in the test's process, where its fake taker is.
    set_tests_properties(test_nxssrc PROPERTIES ENVIRONMENT
            "GST_PLUGIN_PATH=$<TARGET_FILE_DIR:gstnxs>;GST_REGISTRY=${CMAKE_CURRENT_BINARY_DIR}/test_nxssrc.registry;GST_REGISTRY_FORK=no")
    # The encoder program on this build's nxssrc over a link the test's owner serves, a consumer attached to its
    # output through libnxs: Linux's, where the frames port's socket and sealed slots are.
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
        add_executable(test_nxs_encoder test/test_nxs_encoder.cpp)
        target_include_directories(test_nxs_encoder PRIVATE "${NXS_INCLUDE_DIR}" "${NXS_PRIVATE_INCLUDE_DIR}"
                                   "${NXS_FRAMES_PORT_INCLUDE_DIR}")
        target_link_libraries(test_nxs_encoder PRIVATE nxs PkgConfig::GST Threads::Threads)
        target_compile_options(test_nxs_encoder PRIVATE -UNDEBUG)
        target_compile_definitions(test_nxs_encoder PRIVATE NXS_ENCODER_PATH="$<TARGET_FILE:nxs-encoder>"
                                   NXS_TESTFRAMES_PATH="$<TARGET_FILE:testframes>")
        # The test's element that moves the presentation times and the segment together, as x264enc does, in a
        # directory of its own, which no install names.
        add_library(gstnxstest MODULE test/nxsminpts.cpp)
        target_link_libraries(gstnxstest PRIVATE PkgConfig::GST)
        set_target_properties(gstnxstest PROPERTIES PREFIX "lib"
                              LIBRARY_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/test-elements")
        add_dependencies(test_nxs_encoder nxs-encoder gstnxs gstnxstest testframes)
        add_test(NAME test_nxs_encoder COMMAND test_nxs_encoder)
        # The port's start through libnxs on the test's fake port, whose executor calls the test exports.
        add_executable(test_port_start test/test_port_start.cpp)
        target_include_directories(test_port_start PRIVATE "${NXS_INCLUDE_DIR}" "${NXS_PRIVATE_INCLUDE_DIR}")
        target_link_libraries(test_port_start PRIVATE nxs)
        target_compile_options(test_port_start PRIVATE -UNDEBUG)
        target_compile_definitions(test_port_start PRIVATE NXS_TESTFRAMES_PATH="$<TARGET_FILE:testframes>")
        set_target_properties(test_port_start PROPERTIES ENABLE_EXPORTS ON)
        add_dependencies(test_port_start testframes)
        add_test(NAME test_port_start COMMAND test_port_start)
        # The elements are read in the test's and the encoder's own processes: GStreamer's scanner program is
        # built apart from this tree and loads no element an instrumented build made.
        set_tests_properties(test_nxs_encoder PROPERTIES ENVIRONMENT
                "GST_PLUGIN_PATH=$<TARGET_FILE_DIR:gstnxs>:$<TARGET_FILE_DIR:gstnxstest>;GST_REGISTRY=${CMAKE_CURRENT_BINARY_DIR}/test_nxs_encoder.registry;GST_REGISTRY_FORK=no")
    endif()
endif()
