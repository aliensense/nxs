# The owner side of a link's frames port, the camera family's: the seats and
# their records (FramesPort), the socket and its port thread (OwnerSocket) and
# the copy seats' sealed slots (SlotPool). A node that serves a frames output
# builds it from this one list, its build handed the directory
# (`nxs.camera.sources`). NXS_FRAMES_PORT_CORE is the part that makes no Linux
# call, which a test compiles over a wire and a pool of its own.
set(NXS_FRAMES_PORT_INCLUDE_DIR ${CMAKE_CURRENT_LIST_DIR}/include)
set(NXS_FRAMES_PORT_CORE ${CMAKE_CURRENT_LIST_DIR}/src/FramesPort.cpp)
set(NXS_FRAMES_PORT_SOURCES ${NXS_FRAMES_PORT_CORE} ${CMAKE_CURRENT_LIST_DIR}/src/OwnerSocket.cpp
    ${CMAKE_CURRENT_LIST_DIR}/src/SlotPool.cpp)
