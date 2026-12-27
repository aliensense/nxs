// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "LinkSource.h"

#include <errno.h>
#include <string.h>
#include <time.h>

#include <algorithm>

#include <gst/allocators/allocators.h>

#include <redbrain/nxs/PortStart.h>

#include "FrameOrigin.h"
#include "LinkClaim.h"
#include "StampCaps.h"

namespace nxs_gst {

namespace {

/// The owner's fact where it serves the link no device buffer, after the link's name in its refusal.
constexpr const char *NO_DEVICE_BUFFER = "the link's owner serves no device buffer";
/// One wait for a frame: short, so a flush or a stop ends the wait at once.
constexpr uint64_t WAIT_NS = 100000000ULL;
/// The silence that ends the stream as an error: the camera node's three waits of two seconds.
constexpr uint64_t SILENT_NS = 6000000000ULL;
/// The silence past which an attached session says it waits for its owner, or for downstream to give a frame
/// back: the camera node's one wait.
constexpr uint64_t WAITING_NS = 2000000000ULL;
/// The buffers the pool keeps beside the one downstream holds.
constexpr guint POOL_BUFFERS = 2;
constexpr int64_t NS_PER_S = 1000000000LL;
constexpr int64_t NS_PER_MS = 1000000LL;
constexpr uint64_t NS_PER_US = 1000ULL;
/// The frames the stamp's lag is measured over before the reported latency holds.
constexpr uint32_t LATENCY_FRAMES = 32;
/// The state store's directory of the links' capture records.
constexpr const char *RECORD_DIR = "capture";

/// A frame format and the caps it rides as.
struct CapsFormat {
    uint32_t format;
    GstVideoFormat video;
};

/// The frame formats the element hands on, by the caps' raw video format.
constexpr CapsFormat CAPS_FORMATS[] = {
    {.format = NXS_FRAME_RGB8, .video = GST_VIDEO_FORMAT_RGB},
    {.format = NXS_FRAME_MONO8, .video = GST_VIDEO_FORMAT_GRAY8},
    {.format = NXS_FRAME_NV12, .video = GST_VIDEO_FORMAT_NV12},
    {.format = NXS_FRAME_RGBA8, .video = GST_VIDEO_FORMAT_RGBA},
};

GstVideoFormat video_format(const uint32_t format) {
    for (const CapsFormat &row: CAPS_FORMATS) {
        if (row.format == format) {
            return row.video;
        }
    }

    return GST_VIDEO_FORMAT_UNKNOWN;
}

int64_t clock_ns(const clockid_t clock) {
    timespec ts{};
    clock_gettime(clock, &ts);

    return static_cast<int64_t>(ts.tv_sec) * NS_PER_S + ts.tv_nsec;
}

int64_t monotonic_ns() {
    return clock_ns(CLOCK_MONOTONIC);
}

int64_t realtime_ns() {
    return clock_ns(CLOCK_REALTIME);
}

const char *errno_text(const int rc) {
    return strerror(rc < 0 ? -rc : rc);
}

/// The record's geometry, false for a record that names none.
bool geometry_of(const nxs_capture &record, uint64_t &width, uint64_t &height) {
    return nxs::cam::whole_value(record.text, "width", width) == 0
           && nxs::cam::whole_value(record.text, "height", height) == 0 && width != 0 && height != 0;
}

/// The record's frame rate, false for a record that states none.
bool rate_of(const nxs_capture &record, uint64_t &num, uint64_t &den) {
    return nxs::cam::whole_value(record.text, "fps_num", num) == 0
           && nxs::cam::whole_value(record.text, "fps_den", den) == 0 && num != 0 && den != 0;
}

/// The file's identity now, all zero where it does not stat.
RecordIdentity identity_of(const char *const path) {
    struct stat st{};
    if (path[0] == '\0' || stat(path, &st) != 0) {
        return {};
    }
#if defined(__APPLE__)
    const timespec changed = st.st_ctimespec;
#else
    const timespec changed = st.st_ctim;
#endif

    return {.dev = st.st_dev, .ino = st.st_ino, .size = st.st_size, .changed_s = changed.tv_sec,
            .changed_ns = changed.tv_nsec};
}

/// The quark of a carried frame's token on its buffer's memory.
GQuark carried_quark() {
    static const GQuark quark = g_quark_from_static_string("nxs-frame");

    return quark;
}

} // namespace

/// A frame of the session, handed back to it as the holder leaves its scope unless a buffer carries it on.
class HeldFrame {
public:
    HeldFrame(SessionShare &share, const nxs_frame &frame)
        : _share(share)
          , _frame(frame) {
    }

    ~HeldFrame() {
        if (_handed) {
            return;
        }
        if (const int rc = nxs_frame_release(_share.session(), &_frame); rc != 0) {
            GST_WARNING("frame %" G_GUINT64_FORMAT " did not go back to its session (%s)", _frame.index,
                        strerror(-rc));
        }
    }

    HeldFrame(const HeldFrame &) = delete;
    HeldFrame &operator=(const HeldFrame &) = delete;

    /// The hold handed to a buffer's memory: the token its free gives back (`SessionShare::give_back`).
    gpointer carry() {
        _handed = true;

        return _share.carry(_frame);
    }

    /// The hold kept by the element, which hands the frame on first at its next pass.
    void keep() {
        _handed = true;
    }

    [[nodiscard]] const nxs_frame &frame() const {
        return _frame;
    }

private:
    SessionShare &_share;
    nxs_frame _frame;
    /// Whether the hold went to a buffer or to the element's next pass.
    bool _handed{false};
};

LinkSource::~LinkSource() {
    stop();
}

bool LinkSource::start(GstElement *const element) {
    _announced = false;
    _starved = false;
    _first_frame.reset();
    _measured = 0;
    _attached = false;
    _restreamed = false;
    _waiting = false;
    _awaiting = false;
    _lone_pending = false;
    _at[0] = '\0';
    if (!read_file(element) || !read_record(element)) {
        return false;
    }
    choose_memory(element);
    // A link a starter serves is attached to; one nobody serves is opened here, by its one consumer, unless the
    // link has an owner's row, whose socket the first negotiation waits for.
    const Served served = attach(element);
    _awaiting = served == Served::NOBODY && _owned;
    if (served == Served::REFUSED || (served == Served::NOBODY && !_owned && !open_alone(element))) {
        return false;
    }
    _stamp_caps = gst_caps_new_empty_simple(STAMP_CAPS);
    nxs::cam::this_boot_id(_boot_id);
    GST_INFO_OBJECT(element, "%s: %s", link_name().c_str(),
                    _law.note[0] != '\0' ? _law.note : "frames stamped mid-exposure");

    return true;
}

void LinkSource::stop() {
    // The maps hold the session's buffers: they go before it closes.
    _maps.clear();
    if (_share != nullptr) {
        if (_first_held) {
            const HeldFrame first(*_share, _first);
        }
        // The session and its record end once the frames the pipeline still holds come back.
        _share->stop();
        _share = nullptr;
    } else if (_recorded) {
        nxs::cam::remove_session_record(_file.port, _file.link, _at);
    }
    // A claim the share took ends with the session; one that no session took ends here.
    release_claim();
    _first_held = false;
    _recorded = false;
    _numbered = false;
    _lost = 0;
    _taker.close();
    if (_dmabufs != nullptr) {
        gst_object_unref(_dmabufs);
        _dmabufs = nullptr;
    }
    drop_pool();
    gst_clear_caps(&_caps);
    gst_clear_caps(&_stamp_caps);
    _period = GST_CLOCK_TIME_NONE;
}

GstFlowReturn LinkSource::create(GstBaseSrc *const src, GstBuffer **const out) {
    GstElement *const element = GST_ELEMENT(src);
    if (!open_pending(element)) {
        return GST_FLOW_ERROR;
    }
    announce(src);
    while (true) {
        nxs_frame frame{};
        if (const GstFlowReturn flow = next_frame(element, frame); flow != GST_FLOW_OK) {
            return flow;
        }
        // The frame goes back to its session as the loop leaves it, its image the buffer's by then,
        // unless the buffer carries the frame's own memory down the pipeline.
        HeldFrame held(*_share, frame);
        count_lost(element, frame);
        if (_taker.report(element)) {
            record_controls(element);
        }
        Stamped at{};
        // A link held down may carry the other link's stream: its frames are not this link's.
        if (!is_link_live() || !stamped(element, frame, at)) {
            continue;
        }
        follow_record(element);
        // The owner's new stream may be of another size, format or rate: its first frame goes out in new caps.
        if (_restreamed) {
            _restreamed = false;
            if (!is_of_caps(src, frame)) {
                if (!negotiate_stream(src, held)) {
                    return GST_FLOW_ERROR;
                }
                continue;
            }
        }
        GstBuffer *const buffer = matches(element, frame) ? buffer_of(element, held) : nullptr;
        if (buffer == nullptr || !stamp_buffer(element, buffer, frame, at.stamp_ns)) {
            return GST_FLOW_ERROR;
        }
        GST_BUFFER_PTS(buffer) = at.pts;
        GST_BUFFER_DURATION(buffer) = _period;
        GST_BUFFER_OFFSET(buffer) = frame.index;
        GST_BUFFER_OFFSET_END(buffer) = frame.index + 1;
        measure_lag(src, at.monotonic_ns - at.stamp_ns);
        *out = buffer;

        return GST_FLOW_OK;
    }
}

bool LinkSource::capture_path(GstElement *const element, std::string &path) const {
    if (!_capture.empty()) {
        path = _capture;
        return true;
    }
    if (_port.empty() || _link.empty()) {
        GST_ELEMENT_ERROR(element, RESOURCE, SETTINGS, ("nxssrc takes port and link, or capture"),
                          ("neither names a link's capture file"));
        return false;
    }
    char found[nxs::cam::PATH_LEN]{};
    if (nxs::cam::capture_file_path(_port.c_str(), _link.c_str(), found, sizeof(found)) != 0) {
        GST_ELEMENT_ERROR(element, RESOURCE, SETTINGS,
                          ("%s/%s: no store holds the generation the host runs", _port.c_str(), _link.c_str()),
                          (nullptr));
        return false;
    }
    path = found;

    return true;
}

bool LinkSource::read_file(GstElement *const element) {
    std::string path;
    if (!capture_path(element, path)) {
        return false;
    }
    if (const int rc = nxs::cam::read_capture_file(path.c_str(), _file); rc != 0) {
        GST_ELEMENT_ERROR(element, RESOURCE, NOT_FOUND,
                          ("%s: %s", path.c_str(), rc == -ENOENT ? "no capture file: nxs compose writes one per "
                                                                   "camera link" : "no capture file nxs compose wrote"),
                          (nullptr));
        return false;
    }
    // `format` opens the session in another image of the frame library's than the file's.
    if (!_format.empty() && (!nxs::cam::format_of(_format.c_str(), _file.format)
                             || video_format(_file.format) == GST_VIDEO_FORMAT_UNKNOWN)) {
        GST_ELEMENT_ERROR(element, RESOURCE, SETTINGS, ("nxssrc's format is mono8, rgb8, nv12 or rgba8, not %s",
                                                        _format.c_str()), (nullptr));
        return false;
    }
    if (video_format(_file.format) == GST_VIDEO_FORMAT_UNKNOWN) {
        GST_ELEMENT_ERROR(element, RESOURCE, SETTINGS,
                          ("%s: nxssrc hands on mono8, rgb8 and nv12, and the link's image is %s",
                           link_name().c_str(), nxs::cam::format_name(_file.format)), (nullptr));
        return false;
    }

    return true;
}

bool LinkSource::read_record(GstElement *const element) {
    const std::string link = link_name();
    if (const int rc = nxs_capture_of(_file.port, _file.link, &_record); rc == -ENOENT) {
        // The port's `up` writes the record, so a port that is not up names the bring-up as its next step.
        GST_ELEMENT_ERROR(element, RESOURCE, NOT_FOUND,
                          ("%s: no capture record: the link is not up\n  - nxs up %s", link.c_str(), _file.port),
                          ("%s", errno_text(rc)));
        return false;
    } else if (rc != 0) {
        GST_ELEMENT_ERROR(element, RESOURCE, NOT_FOUND, ("%s: the capture record does not read", link.c_str()),
                          ("%s", errno_text(rc)));
        return false;
    }
    nxs_capture_timing timing{};
    uint64_t width = 0;
    uint64_t height = 0;
    if (nxs_capture_timing_of(_file.port, _file.link, &timing) != 0 || !geometry_of(_record, width, height)) {
        GST_ELEMENT_ERROR(element, RESOURCE, NOT_FOUND,
                          ("%s: the capture record names no geometry or timing the element reads", link.c_str()),
                          (nullptr));
        return false;
    }
    _law = nxs::cam::stamp_law(timing);
    _stream_format = _file.format;
    gst_video_info_init(&_info);
    gst_video_info_set_format(&_info, video_format(_file.format), static_cast<guint>(width),
                              static_cast<guint>(height));
    uint64_t num = 0;
    uint64_t den = 0;
    const bool rated = rate_of(_record, num, den);
    if (rated) {
        GST_VIDEO_INFO_FPS_N(&_info) = static_cast<gint>(num);
        GST_VIDEO_INFO_FPS_D(&_info) = static_cast<gint>(den);
        _period = gst_util_uint64_scale(GST_SECOND, den, num);
    }
    _caps = gst_video_info_to_caps(&_info);
    _latency.store(rated ? _period : 0);
    // A path past the buffer leaves the record unfollowed: the session keeps its open's rate.
    if (nxs::cam::store_record_path(RECORD_DIR, _file.port, _file.link, _record_path, sizeof(_record_path)) != 0) {
        _record_path[0] = '\0';
    }
    // The identity starts unseen, so the first frame's follow reads the record again: a record a writer
    // replaced during this read still moves the rate.
    _record_seen = {};

    return true;
}

void LinkSource::choose_memory(GstElement *const element) {
    // Chosen once: an attached seat's memory rides its first record to the owner, before any caps are agreed.
    GstCaps *const peer = gst_pad_peer_query_caps(GST_BASE_SRC_PAD(GST_BASE_SRC(element)), nullptr);
    _memory = Memory::COPY;
    if (peer != nullptr && names_device_memory(peer)) {
        _memory = takes_copy(peer) ? Memory::DEVICE : Memory::DEVICE_ONLY;
    }
    if (peer != nullptr) {
        gst_caps_unref(peer);
    }
}

LinkSource::Served LinkSource::attach(GstElement *const element) {
    const bool device = _memory != Memory::COPY;
    if (device && !load_library(element)) {
        return Served::REFUSED;
    }
    int err = 0;
    nxs_frames *const session = nxs_frames_attach(_file.port, _file.link,
                                                  device ? NXS_FRAMES_DEVICE : NXS_FRAMES_COPIES, &err);
    if (session != nullptr) {
        // An attached session has no record: the share ends the seat once the pipeline gave its frames back.
        _share = new SessionShare(session, _file.port, _file.link, _at);
        _attached = true;
        if (device) {
            _dmabufs = gst_dmabuf_allocator_new();
        }
        return Served::ATTACHED;
    }
    // No listener, or a host with no frames socket: nobody serves the link.
    if (err == ENOENT) {
        return Served::NOBODY;
    }
    // A refusal never falls back to opening the link alone.
    nxs_refusal refused{};
    nxs_frames_last_refusal(&refused);
    const std::string line = refused.reason[0] != '\0'
                             ? std::string(refused.reason)
                             : link_name() + ": the link's frames did not attach (" + errno_text(err) + ")";
    if (err == EBUSY) {
        // The refusal holds the holder's line alone: the element says the step that serves every consumer.
        char step[nxs::cam::REFUSAL_LEN]{};
        nxs::cam::say_lone_next_step(_file.port, _file.link, step);
        GST_ELEMENT_ERROR(element, RESOURCE, BUSY, ("%s\n%s", line.c_str(), step), (nullptr));
    } else {
        GST_ELEMENT_ERROR(element, RESOURCE, OPEN_READ, ("%s", line.c_str()), (nullptr));
    }

    return Served::REFUSED;
}

bool LinkSource::open_alone(GstElement *const element) {
    if (!take_session(element)) {
        return false;
    }
    // The record stands before the second look: a starter that bound since is found here, or reads the record.
    if (const Served again = attach(element); again != Served::NOBODY) {
        nxs::cam::remove_session_record(_file.port, _file.link, _at);
        _recorded = false;
        release_claim();
        return again == Served::ATTACHED;
    }
    // The camera follows the node's controls before the first frame: the first pass paints and heals the node.
    if (_taker.open(element, _record, _file.port)) {
        record_controls(element);
    }
    // GStreamer starts a pipeline's sources one after the other in one thread, and a source's frames wait for
    // PLAYING: a lone start opens in the streaming thread, where it can rejoin the port (`next_frame`).
    if (nxs::cam::starts_alone(_file)) {
        _lone_pending = true;
        return true;
    }

    return open_session(element);
}

bool LinkSource::open_pending(GstElement *const element) {
    if (!_lone_pending) {
        return true;
    }
    _lone_pending = false;

    return open_session(element);
}

bool LinkSource::rejoin(GstElement *const element) {
    // A carried frame's memory is the session's buffer, and a second session on the camera fails both: the session
    // leaves once the pipeline gave every carried frame back. A start whose wait ends first refuses beside it.
    while (_share->carries()) {
        if (_flushing.load() || !nxs::cam::rejoin_asked(_file.port, _file.link)) {
            return true;
        }
        _share->drain();
        _share->wait_back(WAIT_NS);
    }
    post_info(element, GST_RESOURCE_ERROR_BUSY, "%s: the port's start asks the link to rejoin: the session opens "
              "again", link_name().c_str());
    // The maps hold the session's buffers: they go before it closes, and the share ends its record with it.
    _maps.clear();
    _share->stop();
    _share = nullptr;
    if (_dmabufs != nullptr) {
        gst_object_unref(_dmabufs);
        _dmabufs = nullptr;
    }

    return take_session(element) && open_session(element);
}

bool LinkSource::await_owner(GstElement *const element) {
    post_info(element, GST_RESOURCE_ERROR_OPEN_READ, "%s: the link's owner does not serve it yet: waiting",
              link_name().c_str());
    while (!_flushing.load()) {
        if (const Served served = attach(element); served != Served::NOBODY) {
            _awaiting = false;
            return served == Served::ATTACHED;
        }
        g_usleep(WAIT_NS / NS_PER_US);
    }

    return false;
}

bool LinkSource::take_session(GstElement *const element) {
    // A second session on the link's camera fails both: one line names the holder.
    if (char holder[nxs::cam::REFUSAL_LEN]{}; nxs::cam::session_holder(_file.port, _file.link, holder)) {
        GST_ELEMENT_ERROR(element, RESOURCE, BUSY, ("%s", holder), (nullptr));
        return false;
    }
    if (!take_claim(element)) {
        return false;
    }
    if (const int rc = nxs::cam::write_session_record(_file.port, _file.link, nxs::cam::SESSION_GSTREAMER, _at);
        rc != 0) {
        GST_ELEMENT_ERROR(element, RESOURCE, OPEN_WRITE,
                          ("%s: the session's record did not write (%s)", link_name().c_str(), errno_text(rc)),
                          (nullptr));
        release_claim();
        return false;
    }
    _recorded = true;

    return true;
}

bool LinkSource::take_claim(GstElement *const element) {
    char holder[NXS_CLAIM_LINE_LEN]{};
    const int rc = take_link_claim(_file.port, _file.link, holder);
    if (rc == -EBUSY) {
        GST_ELEMENT_ERROR(element, RESOURCE, BUSY,
                          ("%s is held by %s: stop it, then run this again", link_name().c_str(), holder), (nullptr));
        return false;
    }
    if (rc == -EACCES) {
        // The store's claims are the operator's alone, whom `nxs install` set up.
        GST_ELEMENT_ERROR(element, RESOURCE, OPEN_WRITE,
                          ("%s: the store's claims are another user's: run the pipeline as the user who runs nxs",
                           link_name().c_str()), (nullptr));
        return false;
    }
    if (rc != 0) {
        GST_ELEMENT_ERROR(element, RESOURCE, OPEN_WRITE,
                          ("%s: the link's claim did not take (%s)", link_name().c_str(), errno_text(rc)), (nullptr));
        return false;
    }
    _claimed = true;

    return true;
}

void LinkSource::release_claim() {
    if (!_claimed) {
        return;
    }
    if (const int rc = release_link_claim(_file.port, _file.link); rc != 0) {
        GST_WARNING("%s: the link's claim did not release (%s)", link_name().c_str(), errno_text(rc));
    }
    _claimed = false;
}

void LinkSource::record_controls(GstElement *const element) {
    // `set` reads the line to find the link's committer: a record without it names a holder that does not follow.
    char line[2 * nxs::cam::CONTROLS_LEN]{};
    if (_taker.said()[0] != '\0') {
        snprintf(line, sizeof(line), "%s: %s", nxs::cam::CAMERA_CONTROLS, _taker.said());
    }
    if (const int rc = nxs::cam::record_controls(_file.port, _file.link, nxs::cam::SESSION_GSTREAMER, _at, line);
        rc != 0) {
        GST_ELEMENT_WARNING(element, RESOURCE, OPEN_WRITE, ("%s: the session's record did not take its controls "
                                                            "line (%s)", link_name().c_str(), errno_text(rc)),
                            (nullptr));
    }
}

bool LinkSource::load_library(GstElement *const element) {
    const char *const data = _file.frames_data[0] != '\0' ? _file.frames_data : nullptr;
    if (const int rc = nxs_frames_load(_file.frames, data); rc != 0) {
        GST_ELEMENT_ERROR(element, RESOURCE, OPEN_READ,
                          ("%s: %s loading the frame library %s", link_name().c_str(), errno_text(rc), _file.frames),
                          (nullptr));
        return false;
    }

    return true;
}

bool LinkSource::open_session(GstElement *const element) {
    const std::string link = link_name();
    if (!load_library(element)) {
        return false;
    }
    int err = 0;
    nxs_frames *session = nullptr;
    nxs_refusal refused{};
    const auto open = [&] {
        session = nxs_frames_open(&_record, _file.format, &err);
        // The library's refusal is the opening thread's, read before any other call.
        if (session == nullptr) {
            nxs_frames_last_refusal(&refused);
        }
        return session != nullptr ? 0 : -err;
    };
    if (!start_alone(element, open, session)) {
        return false;
    }
    if (session == nullptr) {
        char why[nxs::cam::REFUSAL_LEN]{};
        nxs::cam::open_refusal(err, refused, _file.port, why);
        GST_ELEMENT_ERROR(element, RESOURCE, OPEN_READ, ("%s: the session did not open (%s)", link.c_str(), why),
                          (nullptr));
        return false;
    }
    _first_frame.emplace(_file, nxs::cam::boot_clock_ns(), GST_CLOCK_TIME_IS_VALID(_period) ? _period : 0);
    // The share ends the session's record and its claim with the session.
    _share = new SessionShare(session, _file.port, _file.link, _at, _claimed);
    _recorded = false;
    _claimed = false;
    if (_memory != Memory::COPY) {
        _dmabufs = gst_dmabuf_allocator_new();
    }

    return true;
}

template<typename Open>
bool LinkSource::start_alone(GstElement *const element, Open &&open, nxs_frames *&session) {
    nxs::cam::LoneOutcome outcome{};
    const int rc = nxs::cam::start_link(_file, open, outcome);
    // Another camera's park and the start's mark are soft steps: each that failed is one warning.
    for (const char *const warned: outcome.warned) {
        if (warned[0] != '\0') {
            GST_ELEMENT_WARNING(element, RESOURCE, WRITE, ("%s: %s", link_name().c_str(), warned), (nullptr));
        }
    }
    if (rc == 0 || outcome.opened < 0) {
        // A refused open's gate that did not open again is said beside the open's own refusal.
        if (rc != 0) {
            GST_ELEMENT_WARNING(element, RESOURCE, WRITE, ("%s: %s", link_name().c_str(), outcome.refusal), (nullptr));
        }
        return true;
    }
    // A session the port's start did not finish takes no frame: it closes.
    if (session != nullptr) {
        nxs_frames_close(session);
        session = nullptr;
    }
    if (outcome.beside) {
        GST_ELEMENT_ERROR(element, RESOURCE, BUSY, ("%s: %s", link_name().c_str(), outcome.refusal), (nullptr));
    } else {
        GST_ELEMENT_ERROR(element, RESOURCE, WRITE, ("%s: %s", link_name().c_str(), outcome.refusal), (nullptr));
    }

    return false;
}

bool LinkSource::negotiate(GstBaseSrc *const src) {
    if (_awaiting && !await_owner(GST_ELEMENT(src))) {
        return false;
    }
    // A lone copy's caps are the record's; an attached session's are its owner's stream, which its first frame names.
    if (_memory == Memory::COPY && !_attached) {
        return true;
    }
    GstElement *const element = GST_ELEMENT(src);
    if (!open_pending(element)) {
        return false;
    }
    while (true) {
        if (!_first_held) {
            const GstFlowReturn flow = take_first(element);
            // A stream that ended before its first frame ends at the next `create`, with no caps to agree.
            if (flow != GST_FLOW_OK) {
                return flow == GST_FLOW_EOS;
            }
        }
        if (_memory == Memory::COPY || offer_device(src)) {
            return true;
        }
        if (_memory == Memory::DEVICE_ONLY) {
            return false;
        }
        // The rule's device memory the frame does not ride in is a copy, an attached session's a copy seat.
        _memory = Memory::COPY;
        if (!_attached) {
            gst_caps_take(&_caps, gst_video_info_to_caps(&_info));
            return true;
        }
        {
            const HeldFrame first(*_share, _first);
        }
        _first_held = false;
        if (fall_to_copies(element, 0) != GST_FLOW_OK) {
            return false;
        }
    }
}

void LinkSource::announce(GstBaseSrc *const src) {
    if (_announced) {
        return;
    }
    // The one line at the stream's start, as `gst-launch-1.0` prints it beside its own. A file that names the
    // host's first frame's wait without the restart's schedules leaves a silent first session unrestarted.
    const double rate = GST_VIDEO_INFO_FPS_D(&_info) != 0
                        ? static_cast<double>(GST_VIDEO_INFO_FPS_N(&_info)) / GST_VIDEO_INFO_FPS_D(&_info) : 0.0;
    g_print("%s: %s %s %dx%d %s %g fps, stamps hardware%s\n", GST_OBJECT_NAME(src), link_name().c_str(),
            _file.camera[0] != '\0' ? _file.camera : "camera", GST_VIDEO_INFO_WIDTH(&_info),
            GST_VIDEO_INFO_HEIGHT(&_info), gst_video_format_to_string(GST_VIDEO_INFO_FORMAT(&_info)), rate,
            !_attached && _file.restart_ms != 0 && !nxs::cam::restarts(_file) ? ", no output restart" : "");
    _announced = true;
}

GstFlowReturn LinkSource::next_frame(GstElement *const element, nxs_frame &frame) {
    if (_first_held) {
        frame = _first;
        _first_held = false;
        return GST_FLOW_OK;
    }
    uint64_t silent = 0;
    const int64_t asked = monotonic_ns();
    while (!_flushing.load()) {
        if (!_attached && nxs::cam::starts_alone(_file) && nxs::cam::rejoin_asked(_file.port, _file.link)) {
            if (!rejoin(element)) {
                return GST_FLOW_ERROR;
            }
            continue;
        }
        _share->drain();
        const int rc = nxs_frames_next(_share->session(), WAIT_NS, &frame);
        if (rc == 0) {
            if (_first_frame) {
                _first_frame->delivered();
            }
            delivered(element, asked);
            return GST_FLOW_OK;
        }
        if (rc == -EAGAIN) {
            wait_for_release(element, static_cast<uint64_t>(monotonic_ns() - asked));
            continue;
        }
        if (_attached && rc == -ESTALE) {
            restreamed(element);
            continue;
        }
        if (_attached && rc == -ETIMEDOUT) {
            silent += WAIT_NS;
            waited_attached(element, silent);
            continue;
        }
        // Before the caps are agreed, the rule's device seat the owner does not give is a copy seat.
        if (_attached && _memory == Memory::DEVICE && (rc == -ENOSPC || rc == -ENOTSUP)
            && !gst_pad_has_current_caps(GST_BASE_SRC_PAD(GST_BASE_SRC(element)))) {
            if (const GstFlowReturn flow = fall_to_copies(element, rc); flow != GST_FLOW_OK) {
                return flow;
            }
            continue;
        }
        if (_attached) {
            return ended(element, rc);
        }
        if (rc == -EPIPE) {
            GST_INFO_OBJECT(element, "%s: the capture stack ended the stream", link_name().c_str());
            return GST_FLOW_EOS;
        }
        silent += WAIT_NS;
        if (rc != -ETIMEDOUT) {
            GST_ELEMENT_ERROR(element, RESOURCE, READ,
                              ("%s: a frame was not handed over (%s)", link_name().c_str(), errno_text(rc)),
                              (nullptr));
            return GST_FLOW_ERROR;
        }
        if (const GstFlowReturn flow = waited(element, silent); flow != GST_FLOW_OK) {
            return flow;
        }
    }

    return GST_FLOW_FLUSHING;
}

GstFlowReturn LinkSource::ended(GstElement *const element, const int rc) {
    if (rc == -EPIPE) {
        GST_ELEMENT_WARNING(element, RESOURCE, READ, ("%s: the link's owner ended", link_name().c_str()), (nullptr));
        return GST_FLOW_EOS;
    }
    // The owner refused the seat, or sent a stream this process cannot take: the line is libnxs's.
    nxs_refusal refused{};
    nxs_frames_last_refusal(&refused);
    const std::string line = refused.reason[0] != '\0'
                             ? std::string(refused.reason)
                             : link_name() + ": a frame was not handed over (" + errno_text(rc) + ")";
    GST_ELEMENT_ERROR(element, RESOURCE, READ, ("%s", line.c_str()), (nullptr));

    return GST_FLOW_ERROR;
}

GstFlowReturn LinkSource::fall_to_copies(GstElement *const element, const int rc) {
    if (rc == -ENOSPC) {
        post_info(element, GST_RESOURCE_ERROR_BUSY, "%s: every device seat of the link's frames is taken: a copy seat "
                  "instead", link_name().c_str());
    } else if (rc == -ENOTSUP && refused_no_device()) {
        post_info(element, GST_RESOURCE_ERROR_READ, "%s: %s: a copy seat instead", link_name().c_str(),
                  NO_DEVICE_BUFFER);
    }
    _memory = Memory::COPY;
    // The device seat holds no frame: its session ends here.
    _share->stop();
    _share = nullptr;
    if (_dmabufs != nullptr) {
        gst_object_unref(_dmabufs);
        _dmabufs = nullptr;
    }
    const Served served = attach(element);
    // An owner gone since the refusal leaves nobody serving the link.
    if (served == Served::NOBODY) {
        return ended(element, -EPIPE);
    }

    return served == Served::ATTACHED ? GST_FLOW_OK : GST_FLOW_ERROR;
}

bool LinkSource::refused_no_device() const {
    // libnxs ends a session ENOTSUP too, where this process cannot take the owner's buffers: only the owner's line says
    // that it serves none.
    nxs_refusal refused{};
    nxs_frames_last_refusal(&refused);

    return std::string(refused.reason).starts_with(link_name() + ": " + NO_DEVICE_BUFFER + ":");
}

void LinkSource::waited_attached(GstElement *const element, const uint64_t silent) {
    // No bound of the element's own: the owner judges its stream, and its starter's restart may take a minute.
    if (!_waiting && silent >= WAITING_NS) {
        post_info(element, GST_RESOURCE_ERROR_READ, "%s: the link's owner serves no frame now: waiting",
                  link_name().c_str());
        _waiting = true;
    }
}

void LinkSource::delivered(GstElement *const element, const int64_t asked_ns) {
    if (!_waiting) {
        return;
    }
    post_info(element, GST_RESOURCE_ERROR_READ, "%s: frames again after %lld s", link_name().c_str(),
              static_cast<long long>((monotonic_ns() - asked_ns + NS_PER_S / 2) / NS_PER_S));
    _waiting = false;
}

void LinkSource::count_lost(GstElement *const element, const nxs_frame &frame) {
    // A session that takes its frames whatever downstream does replaces those downstream did not take, and the
    // capture numbers frames it never hands out: the gap alone does not tell the two apart.
    if (_numbered && frame.index > _last_number + 1) {
        const uint64_t gap = frame.index - _last_number - 1;
        if (_lost == 0) {
            GST_ELEMENT_WARNING(element, RESOURCE, READ,
                                ("%s: a gap of %" G_GUINT64_FORMAT " in the frames' numbers: downstream is slower "
                                 "than the link, or the capture did not hand those frames out",
                                 link_name().c_str(), gap),
                                (nullptr));
        }
        _lost += gap;
    }
    _last_number = frame.index;
    _numbered = true;
}

void LinkSource::restreamed(GstElement *const element) {
    _restreamed = true;
    // The owner started again, perhaps at another rate or timing: the stamps follow the record as it reads now.
    nxs_capture record{};
    nxs_capture_timing timing{};
    if (nxs_capture_of(_file.port, _file.link, &record) != 0
        || nxs_capture_timing_of(_file.port, _file.link, &timing) != 0) {
        GST_WARNING_OBJECT(element, "%s: the capture record does not read: the stamps keep its last timing",
                           link_name().c_str());
        return;
    }
    _record = record;
    _law = nxs::cam::stamp_law(timing);
    uint64_t num = 0;
    uint64_t den = 0;
    if (!rate_of(_record, num, den)) {
        return;
    }
    GST_VIDEO_INFO_FPS_N(&_info) = static_cast<gint>(num);
    GST_VIDEO_INFO_FPS_D(&_info) = static_cast<gint>(den);
    const GstClockTime period = gst_util_uint64_scale(GST_SECOND, den, num);
    if (period == _period) {
        return;
    }
    // The latency is a frame's period: a new period is reported again and the lag measured again under it.
    _period = period;
    _latency.store(period);
    _measured = 0;
    post_latency(element);
}

void LinkSource::follow_record(GstElement *const element) {
    // The record's writers replace it whole by rename: a record that kept its identity kept its text.
    const RecordIdentity now = identity_of(_record_path);
    if (now == _record_seen) {
        return;
    }
    _record_seen = now;
    nxs_capture record{};
    uint64_t num = 0;
    uint64_t den = 0;
    // A record that is gone is a link that parks: its stream ends the session.
    if (now == RecordIdentity{} || nxs_capture_of(_file.port, _file.link, &record) != 0 || !rate_of(record, num, den)) {
        return;
    }
    if (static_cast<gint>(num) != GST_VIDEO_INFO_FPS_N(&_info) ||
        static_cast<gint>(den) != GST_VIDEO_INFO_FPS_D(&_info)) {
        restreamed(element);
    }
}

bool LinkSource::follow_stream(GstElement *const element, const nxs_frame &frame) {
    const std::string link = link_name();
    // `format` names the owner's format or nothing: the owner converts for no consumer.
    if (!_format.empty() && frame.format != _file.format) {
        GST_ELEMENT_ERROR(element, STREAM, FORMAT, ("%s: the link's frames are %s, not %s: convert in the pipeline",
                                                    link.c_str(), nxs::cam::format_name(frame.format),
                                                    _format.c_str()), (nullptr));
        return false;
    }
    const gint num = GST_VIDEO_INFO_FPS_N(&_info);
    const gint den = GST_VIDEO_INFO_FPS_D(&_info);
    const GstVideoFormat video = video_format(frame.format);
    if (video == GST_VIDEO_FORMAT_UNKNOWN || !gst_video_info_set_format(&_info, video, frame.width, frame.height)) {
        GST_ELEMENT_ERROR(element, STREAM, FORMAT, ("%s: the link's frames are %s %ux%u, which nxssrc does not hand on",
                                                    link.c_str(), nxs::cam::format_name(frame.format), frame.width,
                                                    frame.height), (nullptr));
        return false;
    }
    GST_VIDEO_INFO_FPS_N(&_info) = num;
    GST_VIDEO_INFO_FPS_D(&_info) = den;
    _stream_format = frame.format;

    return true;
}

bool LinkSource::negotiate_stream(GstBaseSrc *const src, HeldFrame &held) {
    GstElement *const element = GST_ELEMENT(src);
    const nxs_frame &frame = held.frame();
    if (!follow_stream(element, frame)) {
        return false;
    }
    gst_caps_take(&_caps, stream_caps(frame));
    // The memory chosen at the start stays: a device memory's new stream rides in the memories downstream names.
    const bool named = _memory == Memory::COPY || offer_device(src);
    GstCaps *const peer = named ? gst_pad_peer_query_caps(GST_BASE_SRC_PAD(src), _caps) : nullptr;
    const bool taken = peer != nullptr && !gst_caps_is_empty(peer);
    if (peer != nullptr) {
        gst_caps_unref(peer);
    }
    // The frame goes out first in the new caps, as `negotiate` hands on a session's first frame.
    _first = frame;
    _first_held = true;
    held.keep();
    if (taken && gst_base_src_negotiate(src)) {
        return true;
    }
    // A forced memory's refusal is said already.
    if (!named && _memory == Memory::DEVICE_ONLY) {
        return false;
    }
    GST_ELEMENT_ERROR(element, CORE, NEGOTIATION, ("%s: the link's frames are now %s %ux%u, which downstream does not "
                                                   "take", link_name().c_str(), nxs::cam::format_name(frame.format),
                                                   frame.width, frame.height), (nullptr));

    return false;
}

bool LinkSource::is_of_caps(GstBaseSrc *const src, const nxs_frame &frame) const {
    GstCaps *const current = gst_pad_get_current_caps(GST_BASE_SRC_PAD(src));
    GstVideoInfo agreed{};
    const bool read = current != nullptr && gst_video_info_from_caps(&agreed, current);
    if (current != nullptr) {
        gst_caps_unref(current);
    }

    return read && GST_VIDEO_INFO_FORMAT(&agreed) == video_format(frame.format)
           && GST_VIDEO_INFO_WIDTH(&agreed) == static_cast<gint>(frame.width)
           && GST_VIDEO_INFO_HEIGHT(&agreed) == static_cast<gint>(frame.height)
           && GST_VIDEO_INFO_FPS_N(&agreed) == GST_VIDEO_INFO_FPS_N(&_info)
           && GST_VIDEO_INFO_FPS_D(&agreed) == GST_VIDEO_INFO_FPS_D(&_info);
}

GstFlowReturn LinkSource::waited(GstElement *const element, uint64_t &silent) {
    // A receiver that takes no running output gives a port's first session no frame until the output starts.
    const nxs::cam::FirstWait step = _first_frame ? _first_frame->waited(silent) : nxs::cam::FirstWait::WAIT;
    if (step == nxs::cam::FirstWait::SILENT) {
        GST_ELEMENT_ERROR(element, RESOURCE, READ, ("%s", _first_frame->said()), (nullptr));
        return GST_FLOW_ERROR;
    }
    if (step == nxs::cam::FirstWait::RESTARTED) {
        if (_first_frame->said()[0] != '\0') {
            post_info(element, GST_RESOURCE_ERROR_WRITE, "%s", _first_frame->said());
        }
        if (_first_frame->warned()[0] != '\0') {
            GST_ELEMENT_WARNING(element, RESOURCE, WRITE, ("%s", _first_frame->warned()), (nullptr));
        }
        silent = 0;
        return GST_FLOW_OK;
    }
    if (silent >= SILENT_NS) {
        GST_ELEMENT_ERROR(element, RESOURCE, READ, ("%s: no frame for %lld s: the stream ended", link_name().c_str(),
                                                    static_cast<long long>(SILENT_NS / NS_PER_S)), (nullptr));
        return GST_FLOW_ERROR;
    }

    return GST_FLOW_OK;
}

void LinkSource::wait_for_release(GstElement *const element, const uint64_t waited) {
    // A pipeline that never drops its buffers stops the stream: it is said once.
    if (!_starved && _attached && waited >= WAITING_NS) {
        GST_ELEMENT_WARNING(element, RESOURCE, BUSY,
                            ("%s: downstream holds both frames an attached seat may hold", link_name().c_str()),
                            ("the link's owner lends a device seat two frames: a sink that keeps its last sample keeps "
                             "one, and something else downstream keeps the other"));
        _starved = true;
    } else if (!_starved && !_attached) {
        GST_ELEMENT_WARNING(element, RESOURCE, BUSY,
                            ("%s: downstream holds every frame of the session's depth", link_name().c_str()),
                            ("the capture record's %s bounds the frames in flight", NXS_FRAMES_DEPTH_KEY));
        _starved = true;
    }
    _share->wait_back(WAIT_NS);
}

GstFlowReturn LinkSource::take_first(GstElement *const element) {
    nxs_frame frame{};
    if (const GstFlowReturn flow = next_frame(element, frame); flow != GST_FLOW_OK) {
        return flow;
    }
    _first = frame;
    _first_held = true;
    if (_attached && !follow_stream(element, frame)) {
        return GST_FLOW_ERROR;
    }
    gst_caps_take(&_caps, stream_caps(frame));
    // The caps are this stream's: a stream that arrived before the frame is the one they name.
    _restreamed = false;

    return GST_FLOW_OK;
}

GstCaps *LinkSource::stream_caps(const nxs_frame &frame) {
    if (_memory == Memory::COPY) {
        return gst_video_info_to_caps(&_info);
    }
    nxs_frame_planes planes{};
    const bool dmabuf = holds_image(frame, planes);
    _kind = kind_of(planes);

    return carrying_caps(_info, _kind, dmabuf);
}

bool LinkSource::offer_device(GstBaseSrc *const src) {
    // Only a memory downstream names rides: `ANY` takes anything, and a copy is what it takes.
    GstCaps *const peer = gst_pad_peer_query_caps(GST_BASE_SRC_PAD(src), nullptr);
    GstCaps *const named = peer != nullptr ? named_by(_caps, peer) : gst_caps_new_empty();
    if (peer != nullptr) {
        gst_caps_unref(peer);
    }
    if (!gst_caps_is_empty(named)) {
        gst_caps_take(&_caps, named);
        return true;
    }
    gst_caps_unref(named);
    if (_memory != Memory::DEVICE_ONLY) {
        return false;
    }
    if (gst_caps_is_empty(_caps)) {
        GST_ELEMENT_ERROR(src, CORE, NEGOTIATION, ("%s: the frame library's buffer holds no %s image to hand on, and "
                                                   "downstream takes no copy", link_name().c_str(),
                                                   nxs::cam::format_name(_stream_format)), (nullptr));
    } else {
        GST_ELEMENT_ERROR(src, CORE, NEGOTIATION, ("%s: downstream takes no %s buffer and no copy",
                                                   link_name().c_str(), memories_of(_caps).c_str()), (nullptr));
    }

    return false;
}

bool LinkSource::is_link_live() const {
    int err = 0;
    nxs_context *const ctx = nxs_context_open(_file.port, &err);
    if (ctx == nullptr) {
        return false;
    }
    nxs_context_record record{};
    const int rc = nxs_context_read(ctx, &record);
    nxs_context_close(ctx);
    // A Context no owner ever wrote: with no nxsd and no `nxs up` beside it, nothing judges the link.
    if (rc == 0 && record.generation == 0) {
        return true;
    }

    return rc == 0 && nxs::cam::link_up(record, _file.resource,
                                        memcmp(_boot_id, record.boot_id, nxs::cam::BOOT_ID_LEN) == 0);
}

bool LinkSource::stamped(GstElement *const element, const nxs_frame &frame, Stamped &out) const {
    GstClock *const clock = gst_element_get_clock(element);
    if (clock == nullptr) {
        return false;
    }
    const nxs::cam::ClockOffset offset = nxs::cam::clock_offset(
        monotonic_ns, [clock] { return static_cast<int64_t>(gst_clock_get_time(clock)); });
    gst_object_unref(clock);
    const int64_t stamp = nxs::cam::frame_stamp_ns(_law, frame.timestamp_ns, frame.exposure_ns);
    const int64_t at = stamp + offset.offset_ns;
    const auto base = static_cast<int64_t>(gst_element_get_base_time(element));
    // Taken before the pipeline ran: no running time holds it.
    if (at < base) {
        return false;
    }
    out = Stamped{.stamp_ns = stamp, .monotonic_ns = offset.monotonic_ns, .pts = static_cast<GstClockTime>(at - base)};

    return true;
}

bool LinkSource::matches(GstElement *const element, const nxs_frame &frame) const {
    const auto width = static_cast<uint32_t>(GST_VIDEO_INFO_WIDTH(&_info));
    const auto height = static_cast<uint32_t>(GST_VIDEO_INFO_HEIGHT(&_info));
    if (frame.width == width && frame.height == height && frame.format == _stream_format) {
        return true;
    }
    GST_ELEMENT_ERROR(element, STREAM, FORMAT, ("%s: a frame of %ux%u, the capture record names %ux%u",
                                                link_name().c_str(), frame.width, frame.height, width, height),
                      (nullptr));

    return false;
}

GstBuffer *LinkSource::copied(GstElement *const element, const nxs_frame &frame) {
    const std::string link = link_name();
    const gsize size = GST_VIDEO_INFO_SIZE(&_info);
    GstBuffer *const buffer = take_buffer(size);
    GstMapInfo map{};
    if (buffer == nullptr || !gst_buffer_map(buffer, &map, GST_MAP_WRITE)) {
        if (buffer != nullptr) {
            gst_buffer_unref(buffer);
        }
        GST_ELEMENT_ERROR(element, RESOURCE, NO_SPACE_LEFT,
                          ("%s: no buffer of %" G_GSIZE_FORMAT " bytes", link.c_str(), size), (nullptr));
        return nullptr;
    }
    const int rc = pack(frame, map.data);
    gst_buffer_unmap(buffer, &map);
    if (rc != 0) {
        gst_buffer_unref(buffer);
        GST_ELEMENT_ERROR(element, RESOURCE, READ,
                          ("%s: a frame was not handed over (%s)", link.c_str(), errno_text(rc)), (nullptr));
        return nullptr;
    }

    return buffer;
}

GstBuffer *LinkSource::buffer_of(GstElement *const element, HeldFrame &held) {
    if (_memory == Memory::COPY) {
        return copied(element, held.frame());
    }

    return _carry_kind ? described(element, held) : carried(element, held);
}

GstBuffer *LinkSource::carried(GstElement *const element, HeldFrame &held) {
    const nxs_frame &frame = held.frame();
    nxs_frame_planes planes{};
    if (!holds_image(frame, planes)) {
        GST_ELEMENT_ERROR(element, RESOURCE, SETTINGS, ("%s: the frame library's buffer holds no %s image to hand on",
                                                        link_name().c_str(), nxs::cam::format_name(frame.format)),
                          (nullptr));
        return nullptr;
    }
    if (!_reads_meta && !is_at_default_layout(planes)) {
        GST_ELEMENT_ERROR(element, STREAM, FORMAT, ("%s: downstream reads no video meta, and the frame's rows run "
                                                    "past its pixels: put video/x-raw after nxssrc for a copy",
                                                    link_name().c_str()), (nullptr));
        return nullptr;
    }
    // The library owns the descriptor and the image: the memory never closes the one nor writes the other.
    GstMemory *const memory = gst_dmabuf_allocator_alloc_with_flags(_dmabufs, frame.fd, planes.size,
                                                                    GST_FD_MEMORY_FLAG_DONT_CLOSE);
    if (memory == nullptr) {
        GST_ELEMENT_ERROR(element, RESOURCE, NO_SPACE_LEFT, ("%s: the frame's dmabuf did not wrap",
                                                             link_name().c_str()), (nullptr));
        return nullptr;
    }
    GST_MINI_OBJECT_FLAG_SET(memory, GST_MEMORY_FLAG_READONLY);
    gst_mini_object_set_qdata(GST_MINI_OBJECT_CAST(memory), carried_quark(), held.carry(), SessionShare::give_back);
    GstBuffer *const buffer = gst_buffer_new();
    gst_buffer_append_memory(buffer, memory);
    gsize offsets[GST_VIDEO_MAX_PLANES]{};
    gint strides[GST_VIDEO_MAX_PLANES]{};
    std::copy_n(planes.offset, planes.count, offsets);
    std::copy_n(planes.pitch, planes.count, strides);
    if (gst_buffer_add_video_meta_full(buffer, GST_VIDEO_FRAME_FLAG_NONE, GST_VIDEO_INFO_FORMAT(&_info), frame.width,
                                       frame.height, planes.count, offsets, strides) == nullptr) {
        gst_buffer_unref(buffer);
        GST_ELEMENT_ERROR(element, RESOURCE, NO_SPACE_LEFT, ("%s: the frame's buffer did not take its metas",
                                                             link_name().c_str()), (nullptr));
        return nullptr;
    }

    return buffer;
}

GstBuffer *LinkSource::described(GstElement *const element, HeldFrame &held) {
    const nxs_frame &frame = held.frame();
    nxs_frame_planes planes{};
    if (nxs_frame_planes_of(_share->session(), &frame, &planes) != 0 || kind_of(planes) != _kind) {
        GST_ELEMENT_ERROR(element, RESOURCE, READ, ("%s: frame %" G_GUINT64_FORMAT " is in no memory:%s",
                                                    link_name().c_str(), frame.index, _kind.c_str()), (nullptr));
        return nullptr;
    }

    return descriptor_buffer(planes, held.carry());
}

bool LinkSource::holds_image(const nxs_frame &frame, nxs_frame_planes &planes) const {
    return nxs_frame_planes_of(_share->session(), &frame, &planes) == 0 && frame.fd >= 0
           && planes.count == GST_VIDEO_INFO_N_PLANES(&_info);
}

bool LinkSource::is_at_default_layout(const nxs_frame_planes &planes) const {
    for (guint plane = 0; plane < planes.count; plane++) {
        if (planes.offset[plane] != GST_VIDEO_INFO_PLANE_OFFSET(&_info, plane)
            || static_cast<gint>(planes.pitch[plane]) != GST_VIDEO_INFO_PLANE_STRIDE(&_info, plane)) {
            return false;
        }
    }

    return true;
}

bool LinkSource::stamp_buffer(GstElement *const element, GstBuffer *const buffer, const nxs_frame &frame,
                              const int64_t stamp_ns) const {
    // The meta's duration is the capture stack's exposure of the frame, which a free-running link's stamp law reads.
    // A lone session names its own frame as a link's owner does: its stamp on the realtime clock, as a camera node
    // publishes it, and its index. An owner that names no camera frame leaves the buffer without its origin.
    int64_t realtime = 0;
    uint64_t number = frame.index;
    int named = 0;
    if (_attached) {
        named = nxs_frame_origin_of(_share->session(), &frame, &realtime, &number);
    } else {
        realtime = stamp_ns + nxs::cam::clock_offset(monotonic_ns, realtime_ns).offset_ns;
    }
    if (gst_buffer_add_reference_timestamp_meta(buffer, _stamp_caps, frame.timestamp_ns, frame.exposure_ns) != nullptr
        && (named != 0 || add_origin(buffer, realtime, number))) {
        return true;
    }
    gst_buffer_unref(buffer);
    GST_ELEMENT_ERROR(element, RESOURCE, NO_SPACE_LEFT, ("%s: the frame's buffer did not take its metas",
                                                         link_name().c_str()), (nullptr));

    return false;
}

int LinkSource::pack(const nxs_frame &frame, uint8_t *const dst) {
    // A pipeline reads a system-memory picture at the caps' strides, whatever meta it says it reads.
    nxs_frame_planes planes{};
    if (frame.fd < 0 || nxs_frame_planes_of(_share->session(), &frame, &planes) != 0) {
        return copy_packed(frame, dst);
    }
    const uint8_t *const src = _maps.begin(frame.fd, planes.size);
    if (src == nullptr) {
        return copy_packed(frame, dst);
    }
    pack_rows(src, planes.offset, planes.pitch, frame.height, dst);

    return _maps.end(frame.fd);
}

int LinkSource::copy_packed(const nxs_frame &frame, uint8_t *const dst) {
    if (is_at_caps_strides(frame)) {
        return nxs_frame_copy(_share->session(), &frame, dst, GST_VIDEO_INFO_SIZE(&_info));
    }
    _scratch.resize(nxs::cam::frame_bytes(frame));
    if (const int rc = nxs_frame_copy(_share->session(), &frame, _scratch.data(), _scratch.size()); rc != 0) {
        return rc;
    }
    // The copy's planes follow each other at the frame's pitch.
    const uint32_t offsets[2] = {0, frame.pitch * frame.height};
    const uint32_t pitches[2] = {frame.pitch, frame.pitch};
    pack_rows(_scratch.data(), offsets, pitches, frame.height, dst);

    return 0;
}

void LinkSource::pack_rows(const uint8_t *const src, const uint32_t offsets[2], const uint32_t pitches[2],
                           const uint32_t height, uint8_t *const dst) const {
    for (guint plane = 0; plane < GST_VIDEO_INFO_N_PLANES(&_info); plane++) {
        const auto stride = static_cast<gsize>(GST_VIDEO_INFO_PLANE_STRIDE(&_info, plane));
        const gsize row = std::min<gsize>(stride, pitches[plane]);
        const guint rows = GST_VIDEO_FORMAT_INFO_SCALE_HEIGHT(_info.finfo, plane, height);
        const uint8_t *const from = src + offsets[plane];
        uint8_t *const to = dst + GST_VIDEO_INFO_PLANE_OFFSET(&_info, plane);
        for (guint r = 0; r < rows; r++) {
            memcpy(to + r * stride, from + static_cast<gsize>(r) * pitches[plane], row);
        }
    }
}

bool LinkSource::is_at_caps_strides(const nxs_frame &frame) const {
    // The library's copy lays its planes one after another at the frame's pitch.
    gsize offset = 0;
    for (guint plane = 0; plane < GST_VIDEO_INFO_N_PLANES(&_info); plane++) {
        if (GST_VIDEO_INFO_PLANE_STRIDE(&_info, plane) != static_cast<gint>(frame.pitch)
            || GST_VIDEO_INFO_PLANE_OFFSET(&_info, plane) != offset) {
            return false;
        }
        const guint rows = GST_VIDEO_FORMAT_INFO_SCALE_HEIGHT(_info.finfo, plane, frame.height);
        offset += static_cast<gsize>(frame.pitch) * rows;
    }

    return true;
}

GstBuffer *LinkSource::take_buffer(const gsize size) {
    if (_pool == nullptr || _pool_size != size) {
        drop_pool();
        _pool = gst_buffer_pool_new();
        GstStructure *const config = gst_buffer_pool_get_config(_pool);
        gst_buffer_pool_config_set_params(config, nullptr, static_cast<guint>(size), POOL_BUFFERS, 0);
        if (!gst_buffer_pool_set_config(_pool, config) || !gst_buffer_pool_set_active(_pool, TRUE)) {
            gst_object_unref(_pool);
            _pool = nullptr;
            return nullptr;
        }
        _pool_size = size;
    }
    GstBuffer *buffer = nullptr;

    return gst_buffer_pool_acquire_buffer(_pool, &buffer, nullptr) == GST_FLOW_OK ? buffer : nullptr;
}

void LinkSource::drop_pool() {
    if (_pool == nullptr) {
        return;
    }
    if (!gst_buffer_pool_set_active(_pool, FALSE)) {
        GST_WARNING("the buffer pool did not deactivate");
    }
    gst_object_unref(_pool);
    _pool = nullptr;
    _pool_size = 0;
}

void LinkSource::measure_lag(GstBaseSrc *const src, const int64_t lag_ns) {
    // A frame reaches the element its lag after its stamp: a sink that syncs needs that much
    // latency, measured over the stream's first frames.
    if (_measured++ >= LATENCY_FRAMES || lag_ns <= static_cast<int64_t>(_latency.load())) {
        return;
    }
    _latency.store(static_cast<GstClockTime>((lag_ns / NS_PER_MS + 1) * NS_PER_MS));
    post_latency(GST_ELEMENT(src));
}

void LinkSource::post_latency(GstElement *const element) {
    if (!gst_element_post_message(element, gst_message_new_latency(GST_OBJECT(element)))) {
        GST_DEBUG_OBJECT(element, "no bus took the latency message");
    }
}

std::string LinkSource::link_name() const {
    return std::string(_file.port) + "/" + _file.link;
}

} // namespace nxs_gst
