// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <functional>
#include <span>
#include <string>

#include "nxs_ros2/CameraLaws.h"

namespace nxs_ros2 {

/**
 * @brief   Where an encoded stream's frames land below a link's
 *          `image_raw`, and the format word their message carries.
 */
struct EncodedTopic {
    uint32_t format;
    const char *copy;
    const char *message_format;
};

/// The encoded streams the node publishes: JPEG where image_transport's `compressed` subscriber and Foxglove look.
constexpr EncodedTopic ENCODED_TOPICS[] = {
    {.format = NXS_FRAME_MJPEG, .copy = "compressed", .message_format = "jpeg"},
    {.format = NXS_FRAME_H264, .copy = "h264", .message_format = "h264"},
};

/**
 * @brief   The topic of a stream's format.
 * @param   format  An `nxs_frame_format`.
 * @return  Its row of ENCODED_TOPICS, nullptr for a format that is no encoded stream.
 */
const EncodedTopic *encoded_topic(uint32_t format);

/**
 * @brief   Whether an H.264 access unit holds a key frame's slice (IDR).
 * @param   unit  The access unit, its units each after a start code.
 * @return  true where one unit's type is IDR.
 */
bool h264_key_frame(std::span<const uint8_t> unit);

/**
 * @brief   What the encoded node is run with.
 * @details `node` and `output` name the frames output it attaches to, as
 *          its socket is named. `port` and `link` are the camera link whose
 *          topics it publishes beside, `topic_base` their base.
 */
struct EncodedArgs {
    std::string node;
    std::string output;
    std::string port;
    std::string link;
    std::string topic_base;
};

/**
 * @brief   The encoded node's command line.
 * @param   argc   The arguments' count.
 * @param   argv   The arguments.
 * @param   out    Receives them.
 * @param   error  Receives the refusal, the usage line among it.
 * @return  true where the command line reads.
 */
bool parse_encoded_args(int argc, const char *const *argv, EncodedArgs &out, std::string &error);

/**
 * @brief   An attached copy seat of an encoded frames output, which a test replaces.
 */
class EncodedSourceI {
public:
    virtual ~EncodedSourceI() = default;

    /// `nxs_frames_next`.
    virtual int next(uint64_t timeout_ns, nxs_frame &out) = 0;

    /// `nxs_frame_bytes`.
    virtual int bytes(const nxs_frame &frame, size_t &out) = 0;

    /// `nxs_frame_origin_of`: the stamp the camera node published the camera frame at, and its number.
    virtual int origin(const nxs_frame &frame, int64_t &realtime_ns, uint64_t &number) = 0;

    /// `nxs_frame_copy` into `dst`.
    virtual int copy(const nxs_frame &frame, std::span<uint8_t> dst) = 0;

    /// `nxs_frame_release`.
    virtual int release(const nxs_frame &frame) = 0;

    /// The line of the session's end (`nxs_frames_last_refusal`), empty where it names none.
    virtual std::string refusal() = 0;
};

/**
 * @brief   What the encoded loop hands each frame to: the topics and the lines.
 */
class EncodedSinkI {
public:
    virtual ~EncodedSinkI() = default;

    /// One line, which the program says.
    virtual void log(const std::string &line) = 0;

    /**
     * @brief   Advertise a stream's topic, at its first frame.
     * @param   topic  The stream's row.
     * @param   frame  Its first frame, whose size is the stream's.
     * @return  0, or a negative errno that ends the node, said by the sink.
     */
    virtual int stream(const EncodedTopic &topic, const nxs_frame &frame) = 0;

    /// Whether a subscriber takes the stream's topic now.
    virtual bool taken() = 0;

    /**
     * @brief   Where a frame's image is copied: the message's own buffer.
     * @param   bytes  The image's bytes.
     * @return  At least `bytes` bytes, valid until the next call.
     */
    virtual std::span<uint8_t> buffer(size_t bytes) = 0;

    /**
     * @brief   Publish the image the loop copied into `buffer`.
     * @param   stamp_realtime_ns  The camera frame's stamp on the realtime clock.
     * @param   image              The image.
     * @return  0 or a negative errno that ends the node.
     */
    virtual int publish(int64_t stamp_realtime_ns, std::span<const uint8_t> image) = 0;
};

/**
 * @brief   The encoded loop: each frame of the output published whole on
 *          its stream's topic while a subscriber takes it.
 *
 * @details A stream's first frame advertises its topic, once after each
 *          `-ESTALE`. A frame is stamped at the stamp the camera node
 *          published its camera frame at, which the frame names, and the
 *          loop reads no realtime clock. A gap in the encoder's own frame
 *          numbers (`index`) is counted, and the count is said every
 *          REPORT_NS where it is not 0. A camera frame the encoder did not
 *          take is no gap, since the stream it wrote has no break there.
 *          After a gap an H.264 stream publishes nothing until its next key
 *          frame (`h264_key_frame`), since its frames after the gap decode
 *          against the frame the gap lost. A new H.264 stream, and one a
 *          subscriber takes again after nobody took it, start at their next
 *          key frame the same way. A wait with no frame goes on: an
 *          attached session waits for its owner with no bound of its own.
 * @param   source  The attached session.
 * @param   sink    The topics.
 * @param   clock   The monotonic clock the reports are paced by.
 * @param   stop    Whether a signal asked for the end, read before each wait.
 * @return  0 when `stop` asked for the end; 1 once the session ended, the
 *          output served a stream that is no encoded one, or a frame did
 *          not name its camera frame, read, advertise or publish.
 */
int run_encoded(EncodedSourceI &source, EncodedSinkI &sink, const ClockI &clock, const std::function<bool()> &stop);

/// The pause between two attaches of an output nobody serves yet.
constexpr uint32_t ATTACH_RETRY_MS = 128;

/**
 * @brief   Attach to the encoded output, waiting while nobody serves it.
 *
 * @details The encoder that serves the output starts beside the node and
 *          binds the output's socket later, so an attach that answers
 *          `ENOENT` is tried again after `pause` until `stop` asks for the
 *          end. Any other answer ends the wait at once.
 * @param   attach  One attach: 0, or the errno it was refused with.
 * @param   stop    Whether a signal asked for the end, read before each pause.
 * @param   pause   Waits ATTACH_RETRY_MS.
 * @return  0 once attached, `ECANCELED` where `stop` asked first, else the
 *          errno of the refusal.
 */
int attach_served(const std::function<int()> &attach, const std::function<bool()> &stop,
                  const std::function<void()> &pause);

} // namespace nxs_ros2
