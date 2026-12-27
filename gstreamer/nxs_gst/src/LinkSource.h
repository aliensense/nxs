// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

/**
 * @file
 * @brief   One camera link's frame session as `nxssrc` runs it: the
 *          capture file, the record, the stamp law, the caps, the buffers
 *          each frame is copied into or carried in, in the device memory its
 *          frame library names or its dmabuf, and the taker of the node's
 *          control events beside it.
 */

#include <atomic>
#include <optional>
#include <string>
#include <vector>

#include <gst/base/gstpushsrc.h>
#include <gst/gst.h>
#include <gst/video/video.h>

#include <redbrain/nxs/FirstFrame.h>

#include "CarriedMemory.h"
#include "EventsTaker.h"
#include "FrameMaps.h"

GST_DEBUG_CATEGORY_EXTERN(nxs_src_debug);
#define GST_CAT_DEFAULT nxs_src_debug

namespace nxs_gst {

/**
 * @brief   The pad template's caps: every format the element hands on,
 *          copied into system memory, or carried in the device memory its
 *          frame library names or its dmabuf, RGBA a served colour link's
 *          device buffers.
 */
constexpr const char *TEMPLATE_CAPS =
    "video/x-raw, format = (string) { RGB, GRAY8, NV12 }, "
    "width = " GST_VIDEO_SIZE_RANGE ", height = " GST_VIDEO_SIZE_RANGE ", framerate = " GST_VIDEO_FPS_RANGE "; "
    "video/x-raw(ANY), format = (string) { GRAY8, NV12, RGBA }, "
    "width = " GST_VIDEO_SIZE_RANGE ", height = " GST_VIDEO_SIZE_RANGE ", framerate = " GST_VIDEO_FPS_RANGE;

class HeldFrame;

/// A record file's identity: a writer that replaces the file by rename leaves a new inode and change time.
struct RecordIdentity {
    dev_t dev;
    ino_t ino;
    off_t size;
    int64_t changed_s;
    int64_t changed_ns;

    bool operator==(const RecordIdentity &) const = default;
};

/**
 * @brief   One link's frame session as the element runs it: the capture
 *          file, the record, the stamp law, the negotiated caps and the
 *          buffers.
 *
 * @details The session is the streaming thread's: `start`, `create` and
 *          `stop` run there, and a flush ends a wait for a frame within
 *          one short wait. A frame is the element's until its
 *          `nxs_frame_release`. Downstream's caps choose the frame's memory,
 *          once at the start. A downstream that names a device memory gets
 *          the frame's own: the frame is released once the pipeline drops
 *          its buffer (`SessionShare`), whose one read-only memory is the
 *          frame's. Where the frame library names the frame's device
 *          memory, the caps carry `memory:<kind>` and the memory is the
 *          kind's descriptor, with no video meta (`CarriedMemory.h`). Where
 *          the frame's dmabuf holds its image, they carry `memory:DMABuf`,
 *          and the memory is the dmabuf with its planes in a video meta.
 *          Any other downstream gets one copy of each frame in a buffer of
 *          the element's own pool, its rows packed to the caps' strides,
 *          and the frame is released before the next is asked for. The copy
 *          reads the frame's mapped planes where its library names them,
 *          else it is the library's own copy. A device memory the frame
 *          cannot ride in is a copy where downstream takes system memory,
 *          and refused where it takes none. The taker of the node's control
 *          events opens before the session and ends after it. A first session that hands no frame within
 *          the capture file's `restart_ms` has the port's output restarted
 *          under it, once for every consumer of the port that waits
 *          (`FirstFrame.h`, the port's restart mark), and a second
 *          silence, `restart_ms` and four frame periods, ends the stream
 *          with the link's bring-up as its step. Where the file names the
 *          link's lone start, the session opens behind the port's gate,
 *          which every link of the port that opens at the same time joins,
 *          in the streaming thread. A start of another link beside the
 *          stream asks it to rejoin: once the pipeline gave back every frame
 *          it carries, the session closes and opens again inside one start
 *          of the whole port (`PortStart.h`). The session is on
 *          record in the state store while it is open (`ConsumerSession.h`),
 *          and a link another live process holds is refused.
 *
 *          A link a starter serves is attached to, not opened: the session
 *          is a seat on the link's owner (`nxs_frames_attach`), a device seat
 *          where downstream names a device memory, else a copy seat. A
 *          device seat the owner does not give is a copy seat where
 *          downstream takes system memory, said once where every device
 *          seat is taken or the owner serves no device buffer. The element then opens no taker, writes no record
 *          and starts nothing. Its caps are the owner's stream, which the first frame names, and
 *          `format` must name the owner's format or be empty. The element
 *          waits for its owner with no bound, says once a wait that it
 *          waits, and takes each new stream after an owner's restart in new
 *          caps. The owner's end is the stream's.
 *
 *          Each frame, attached or not, the session reads its record's
 *          identity. A rate the record takes on the running link moves the
 *          caps' rate, the buffers' durations and the reported latency at
 *          the next frame.
 */
class LinkSource {
public:
    LinkSource() = default;
    ~LinkSource();

    LinkSource(const LinkSource &) = delete;
    LinkSource &operator=(const LinkSource &) = delete;

    /**
     * @brief   Read the capture file and the record, then attach to the
     *          link's owner, or record the session, take the node's control
     *          events, load the frame library and open the session where
     *          nobody serves the link.
     * @details The element attaches and returns: the owner's stream arrives
     *          in the first wait for a frame, which a flush ends.
     * @param   element  The element, which a refusal is posted on.
     * @return  true where the session is attached or open.
     */
    bool start(GstElement *element);

    /// End the element's hold of the session, the taker and the buffers: the session ends with its last carried frame.
    void stop();

    /**
     * @brief   The caps of the memory downstream's caps chose, from the
     *          session's first frame where it needs one.
     *
     * @details Where downstream names a device memory, and on an attached
     *          session, the session's first frame is taken here, for the
     *          stream and the memories it can be carried in, and handed on
     *          first. The caps offer the device memories downstream names,
     *          else a copy. A downstream that names only device memories the
     *          frame cannot ride in is refused.
     * @param   src  The element, which a refusal is posted on.
     * @return  true where the caps may be negotiated, also once the stream
     *          ended before a frame.
     */
    bool negotiate(GstBaseSrc *src);

    /**
     * @brief   The next frame as a buffer: copied once, stamped, its
     *          reference timestamp attached.
     * @param   src  The element.
     * @param   out  Receives the buffer.
     * @return  GST_FLOW_OK, GST_FLOW_FLUSHING on a flush or a stop,
     *          GST_FLOW_EOS once the stream ended, GST_FLOW_ERROR with the
     *          error posted.
     */
    GstFlowReturn create(GstBaseSrc *src, GstBuffer **out);

    /// Whether a wait for a frame ends at once: a flush or a stop asks it.
    void set_flushing(const bool flushing) {
        _flushing.store(flushing);
    }

    /// The `port` property.
    void set_port(const gchar *const port) {
        _port = port != nullptr ? port : "";
    }

    /// The `link` property.
    void set_link(const gchar *const link) {
        _link = link != nullptr ? link : "";
    }

    /// The `capture` property.
    void set_capture(const gchar *const capture) {
        _capture = capture != nullptr ? capture : "";
    }

    /// The `format` property.
    void set_format(const gchar *const format) {
        _format = format != nullptr ? format : "";
    }

    /// The `owned` property: the link has an owner's row, so the element waits for its owner and opens nothing.
    void set_owned(const bool owned) {
        _owned = owned;
    }

    /// Whether downstream reads a buffer's video meta, as its allocation query says.
    void set_reads_meta(const bool reads) {
        _reads_meta = reads;
    }

    /// The caps negotiated: whether they carry each frame in the device memory its library names.
    void set_caps(const GstCaps *const caps) {
        _carry_kind = carries_kind(caps, _kind);
    }

    /// The caps the session hands on, a new reference; NULL before the session opens.
    [[nodiscard]] GstCaps *caps() const {
        return _caps != nullptr ? gst_caps_ref(_caps) : nullptr;
    }

    /// The latency the element reports: a frame's period, else the stamp's lag as measured under that period.
    [[nodiscard]] GstClockTime latency() const {
        return _latency.load();
    }

    /// The `port` property.
    [[nodiscard]] const std::string &port() const {
        return _port;
    }

    /// The `link` property.
    [[nodiscard]] const std::string &link() const {
        return _link;
    }

    /// The `capture` property.
    [[nodiscard]] const std::string &capture() const {
        return _capture;
    }

    /// The `format` property.
    [[nodiscard]] const std::string &format() const {
        return _format;
    }

    /// The `owned` property.
    [[nodiscard]] bool owned() const {
        return _owned;
    }

private:
    /**
     * @brief   The memory downstream's caps choose: a copy, a device memory
     *          by the rule, or a device memory a caps filter forces.
     * @details A downstream names a device memory where a structure of its
     *          caps carries one, `ANY` aside. It takes a copy where its caps
     *          take system memory, `ANY` included.
     */
    enum class Memory : uint8_t {
        COPY,
        DEVICE,
        DEVICE_ONLY,
    };

    /// How a link's frames are reached: from its owner, by the element alone, or not at all.
    enum class Served : uint8_t {
        ATTACHED,
        NOBODY,
        REFUSED,
    };

    /// Where a frame lands on the pipeline's clock.
    struct Stamped {
        int64_t stamp_ns;
        int64_t monotonic_ns;
        GstClockTime pts;
    };

    /// The capture file's path: `capture`, else the one `port` and `link` find.
    bool capture_path(GstElement *element, std::string &path) const;

    /// The capture file read, its format replaced by the `format` property's, a format the caps carry.
    bool read_file(GstElement *element);

    /// The link's record, its timing and its geometry read into the caps and the stamp law.
    bool read_record(GstElement *element);

    /// The memory downstream's caps choose, read once before the session starts.
    void choose_memory(GstElement *element);

    /**
     * @brief   A seat on the link's owner, of the memory downstream's caps chose.
     * @details A device seat loads the frame library first, whose import
     *          takes an owner's buffers of a kind.
     * @param   element  The element, which a refusal is posted on.
     * @return  ATTACHED, NOBODY where no starter serves the link or the host
     *          has no frames socket, else REFUSED with the line posted.
     */
    Served attach(GstElement *element);

    /**
     * @brief   The link opened by the element alone, where nobody serves it:
     *          the holder's refusal, the session's record, a second look for
     *          a starter that bound since, then the taker and the session.
     * @param   element  The element, which a refusal is posted on.
     * @return  true where the session is open, or attached at the second look.
     */
    bool open_alone(GstElement *element);

    /**
     * @brief   A seat on the link's owner once its socket stands, the wait
     *          said once; the link is never opened alone.
     * @param   element  The element, which the line and a refusal are posted on.
     * @return  true once attached; false on a flush or a stop, or with the refusal posted.
     */
    bool await_owner(GstElement *element);

    /// The session on record, where no other live process holds the link's; false with the refusal posted.
    bool take_session(GstElement *element);

    /// The link's claim held for the session it opens itself (`take_link_claim`); false with the refusal posted.
    bool take_claim(GstElement *element);

    /// The claim no session took, released.
    void release_claim();

    /// The frame library the capture file names, loaded; false with the refusal posted.
    bool load_library(GstElement *element);

    /// The frame library loaded and the session opened, behind the port's gate where the capture file names a lone start.
    bool open_session(GstElement *element);

    /**
     * @brief   The lone start `open_alone` left to the streaming thread, run
     *          where the session is first needed: a copy's first frame, after
     *          PLAYING, else the first negotiation, which takes the first frame.
     * @details The first negotiation of a live source holds the source's
     *          live lock, which the pipeline's move to PLAYING waits for. A
     *          copy's start therefore waits for its rejoin in `create`.
     * @param   element  The element, which a refusal is posted on.
     * @return  true where the session is open, or none waited; false with the refusal posted.
     */
    bool open_pending(GstElement *element);

    /**
     * @brief   The lone session closed and opened again inside the port's
     *          start, which asked the link to rejoin (`nxs::cam::rejoin_asked`).
     * @details The session closes once the pipeline gave back every frame
     *          it carries. Until then the stream waits, and a flush or a
     *          start that stopped asking ends the wait with the session
     *          open: the start refused beside it, and it streams on.
     * @param   element  The element, which the line and a refusal are posted on.
     * @return  true where a session is open, the new one or the one that
     *          stayed; false with the refusal posted.
     */
    bool rejoin(GstElement *element);

    /**
     * @brief   The session opened as the capture file names the port's start (`nxs::cam::start_link`).
     * @param   element  The element, which a refusal is posted on.
     * @param   open     Opens the session into `session`: 0, or a negative errno.
     * @param   session  The session `open` opened, closed again where a switch after it failed.
     * @return  true where the start ran whole, the open's verdict in `session`; false with the refusal posted.
     */
    template<typename Open>
    bool start_alone(GstElement *element, Open &&open, nxs_frames *&session);

    /// The taker's controls line written into the session's record, where it changed; a warning where it did not.
    void record_controls(GstElement *element);

    /// The one line the element says at the stream's start.
    void announce(GstBaseSrc *src);

    /// The next frame of the session, the one `negotiate` took first, waited for in short waits a flush ends.
    GstFlowReturn next_frame(GstElement *element, nxs_frame &frame);

    /// An attached session's answer other than a frame or a wait; the flow it ends the wait with.
    GstFlowReturn ended(GstElement *element, int rc);

    /**
     * @brief   The attached session's device seat given up for a copy seat:
     *          the rule's device memory the owner did not give.
     * @param   element  The element, which the lines are posted on.
     * @param   rc       The owner's refusal, `-ENOSPC` or its `-ENOTSUP`
     *                   said once, or 0.
     * @return  GST_FLOW_OK with the copy seat attached, else the flow the
     *          attach ended with, its line posted.
     */
    GstFlowReturn fall_to_copies(GstElement *element, int rc);

    /// The session's refusal is the owner's: it serves the link no device buffer.
    [[nodiscard]] bool refused_no_device() const;

    /// An attached wait that passed with no frame, `silent` ns so far: the waiting line, said once a wait.
    void waited_attached(GstElement *element, uint64_t silent);

    /// A frame after a wait that was said: how long since `asked_ns`, the wait's start, said once.
    void delivered(GstElement *element, int64_t asked_ns);

    /**
     * @brief   The frames lost before `frame`, the gap in the frames'
     *          numbers, counted, and a warning at the first gap.
     * @details A gap is frames downstream did not take, which the session
     *          replaced, or frames the capture numbered and never handed
     *          out. The warning names both. A number at or below the last
     *          one counts nothing and goes on from there: an owner's new
     *          stream numbers its frames again.
     * @param   element  The element, which the warning is posted on.
     * @param   frame    The frame the session handed.
     */
    void count_lost(GstElement *element, const nxs_frame &frame);

    /**
     * @brief   The owner's new stream arrived: the link's timing read again,
     *          and the next frame checked against the caps.
     * @details A new rate moves the period and the reported latency with
     *          it. The lag is measured again, and a latency message is
     *          posted so the pipeline queries the latency again.
     * @param   element  The element, which the warning and the message are posted on.
     */
    void restreamed(GstElement *element);

    /**
     * @brief   The link's record followed while the session streams.
     * @details A rate set on a running link rewrites the record and keeps
     *          the session, on a host whose session follows its record.
     *          Once a frame the record's identity is read. A record of
     *          another rate is a new stream's timing (`restreamed`), so the
     *          next frame goes out in caps of the new rate.
     * @param   element  The element, which a warning is posted on.
     */
    void follow_record(GstElement *element);

    /**
     * @brief   The caps of an attached session's stream from its frame, the
     *          rate the record's: refused where `format` names another.
     * @param   element  The element, which a refusal is posted on.
     * @param   frame    The stream's first frame.
     * @return  true with the caps set; false with the refusal posted.
     */
    bool follow_stream(GstElement *element, const nxs_frame &frame);

    /**
     * @brief   The caps negotiated again for a new stream of the owner's,
     *          whose first frame `held` is handed on first.
     * @param   src   The element.
     * @param   held  The stream's first frame, kept for the next pass.
     * @return  true where downstream takes the new caps; false with the line posted.
     */
    bool negotiate_stream(GstBaseSrc *src, HeldFrame &held);

    /// Whether `frame` is of the negotiated caps' geometry and format, and the record's rate is theirs.
    [[nodiscard]] bool is_of_caps(GstBaseSrc *src, const nxs_frame &frame) const;

    /// The caps `frame` can be carried in: a copy's, else the device memories it rides in, empty for none.
    GstCaps *stream_caps(const nxs_frame &frame);

    /**
     * @brief   A wait that passed with no frame: the first-frame rule's step
     *          (`nxs::cam::FirstFrame`), its lines posted, else the stream's
     *          end after SILENT_NS.
     * @param   element  The element, which a refusal is posted on.
     * @param   silent   The silence so far, in nanoseconds, reset by a restart.
     * @return  GST_FLOW_OK to wait again, else GST_FLOW_ERROR with the refusal
     *          posted.
     */
    GstFlowReturn waited(GstElement *element, uint64_t &silent);

    /**
     * @brief   A wait for the pipeline to give a frame back while it holds
     *          the session's depth, or an attached seat's window.
     * @details Said once a stream: a lone session's at once, an attached
     *          seat's once the frame has been waited for `WAITING_NS`, since
     *          a sink about to render gives its frame back within that.
     * @param   element  The element, which the line is posted on.
     * @param   waited   Nanoseconds since the frame was asked for.
     */
    void wait_for_release(GstElement *element, uint64_t waited);

    /**
     * @brief   The session's first frame taken, and the caps of the memories
     *          it can be carried in.
     * @param   element  The element, which a refusal is posted on.
     * @return  GST_FLOW_OK, the wait's flow where no frame came, or
     *          GST_FLOW_ERROR with the refusal posted where the frame can be
     *          carried in none.
     */
    GstFlowReturn take_first(GstElement *element);

    /// The caps narrowed to the device memories downstream names; false where it names none, a forced one posted.
    bool offer_device(GstBaseSrc *src);

    /// Whether the port Context holds the link up; a Context no owner ever wrote holds it up.
    [[nodiscard]] bool is_link_live() const;

    /// Where `frame` lands on the pipeline's clock; false with no clock, or for a frame before the pipeline ran.
    bool stamped(GstElement *element, const nxs_frame &frame, Stamped &out) const;

    /// Whether `frame` is of the caps' geometry and format; false with the error posted.
    bool matches(GstElement *element, const nxs_frame &frame) const;

    /// The frame copied once into a buffer of the pool at the caps' strides; NULL with the error posted.
    GstBuffer *copied(GstElement *element, const nxs_frame &frame);

    /// The held frame as the buffer the caps negotiated: copied, or carried in its own memory.
    GstBuffer *buffer_of(GstElement *element, HeldFrame &held);

    /// The frame's dmabuf as the buffer's one memory, its planes in a video meta; NULL with the error posted.
    GstBuffer *carried(GstElement *element, HeldFrame &held);

    /// The frame's device memory descriptor as the buffer's one memory; NULL with the error posted.
    GstBuffer *described(GstElement *element, HeldFrame &held);

    /// Whether `frame`'s dmabuf holds its image in the caps' planes, which `planes` receives.
    bool holds_image(const nxs_frame &frame, nxs_frame_planes &planes) const;

    /// Whether `planes` lie at the caps' default offsets and strides.
    [[nodiscard]] bool is_at_default_layout(const nxs_frame_planes &planes) const;

    /**
     * @brief   The frame's metas on `buffer`: its reference timestamp, its
     *          exposure the duration, and the camera frame it is.
     * @details An attached session's owner names the camera frame. A lone
     *          session names its own: `stamp_ns` on the realtime clock, as a
     *          camera node publishes it, and the frame's index.
     * @param   element   The element, which an error is posted on.
     * @param   buffer    The frame's buffer, freed on an error.
     * @param   frame     The frame.
     * @param   stamp_ns  The frame's stamp by the link's stamp law, on the monotonic clock.
     * @return  true with the metas on, false with the error posted and the buffer freed.
     */
    bool stamp_buffer(GstElement *element, GstBuffer *buffer, const nxs_frame &frame, int64_t stamp_ns) const;

    /// The frame's image into `dst` at the caps' strides, from its mapped planes where its library names them.
    int pack(const nxs_frame &frame, uint8_t *dst);

    /// The library's copy of the frame into `dst` at the caps' strides: straight in where its pitch is theirs.
    int copy_packed(const nxs_frame &frame, uint8_t *dst);

    /// Each plane's rows at `offsets` and `pitches` from `src` into `dst` at the caps' offsets and strides.
    void pack_rows(const uint8_t *src, const uint32_t offsets[2], const uint32_t pitches[2], uint32_t height,
                   uint8_t *dst) const;

    /// Whether the library's copy of `frame` lays it out at the caps' offsets and strides.
    [[nodiscard]] bool is_at_caps_strides(const nxs_frame &frame) const;

    /// The buffer of `size` bytes from the pool, made again for another size.
    GstBuffer *take_buffer(gsize size);

    /// The pool deactivated and freed.
    void drop_pool();

    /// The latency raised to a frame's lag behind its stamp over the stream's first frames.
    void measure_lag(GstBaseSrc *src, int64_t lag_ns);

    /// A latency message on `element`, so the pipeline queries the latency again.
    void post_latency(GstElement *element);

    /// `port/link` as the capture file names the link.
    [[nodiscard]] std::string link_name() const;

    std::string _port;
    std::string _link;
    std::string _capture;
    std::string _format;
    nxs::cam::CaptureFile _file{};
    nxs_capture _record{};
    /// The record's file, empty where its path does not fit, and its identity at the last follow.
    char _record_path[nxs::cam::PATH_LEN]{};
    RecordIdentity _record_seen{};
    nxs::cam::StampLaw _law{};
    /// The first-frame rule of a session opened here, from its open; none for a seat on an owner.
    std::optional<nxs::cam::FirstFrame> _first_frame;
    SessionShare *_share{nullptr};
    GstAllocator *_dmabufs{nullptr};
    /// The frame `negotiate` took, handed on first.
    nxs_frame _first{};
    /// The device memory the frame library names its frames by, empty for none.
    std::string _kind;
    EventsTaker _taker;
    GstCaps *_caps{nullptr};
    GstCaps *_stamp_caps{nullptr};
    GstVideoInfo _info{};
    GstClockTime _period{GST_CLOCK_TIME_NONE};
    std::atomic<GstClockTime> _latency{0};
    GstBufferPool *_pool{nullptr};
    gsize _pool_size{0};
    FrameMaps _maps;
    /// The library's copy of a frame whose pitch is not the caps' stride, before its rows are packed.
    std::vector<uint8_t> _scratch;
    uint8_t _boot_id[nxs::cam::BOOT_ID_LEN]{};
    /// The session's start, which names its record.
    char _at[nxs::cam::AT_LEN]{};
    /// The format the caps carry: the capture file's, or an attached session's stream's.
    uint32_t _stream_format{0};
    std::atomic<bool> _flushing{false};
    /// The last frame's number, once `_numbered`, and the frames lost since the start.
    uint64_t _last_number{0};
    uint64_t _lost{0};
    bool _numbered{false};
    uint32_t _measured{0};
    Memory _memory{Memory::COPY};
    bool _first_held{false};
    bool _reads_meta{false};
    bool _carry_kind{false};
    bool _starved{false};
    bool _announced{false};
    bool _recorded{false};
    /// Whether this element holds the link's claim for a session no share took yet.
    bool _claimed{false};
    /// Whether the session is a seat on the link's owner.
    bool _attached{false};
    /// Whether the owner's stream arrived since the last frame, whose geometry the caps must then match.
    bool _restreamed{false};
    /// Whether this wait for the owner was said.
    bool _waiting{false};
    /// The `owned` property.
    bool _owned{false};
    /// Whether the link's owner had not bound its socket at the start: the first negotiation waits for it.
    bool _awaiting{false};
    /// Whether the lone start waits for the streaming thread, which opens it (`open_pending`).
    bool _lone_pending{false};
};

} // namespace nxs_gst
