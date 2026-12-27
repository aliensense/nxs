// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <functional>
#include <mutex>
#include <span>
#include <string>

#include <redbrain/nxs/FramesRecords.h>

#include "frames_port/FrameSourceI.h"
#include "frames_port/OwnerWireI.h"
#include "frames_port/SlotPoolI.h"

namespace nxs::owner {

/// Consumers attached to one link at most, of both kinds together.
constexpr uint32_t SEATS = 8;
/// The device seats among them, at most.
constexpr uint32_t DEVICE_SEATS = 4;
/// The memory one link's slots may commit.
constexpr uint64_t POOL_BYTES = 128ULL << 20;
/// The frames in a row a seat takes none of before the owner names it.
constexpr uint32_t STALL_FRAMES = 64;

/// An encoded stream's format and the name a served line and the encoder program give it.
struct StreamName {
    uint32_t format;
    const char *name;
};

/// The encoded streams a frames port serves, whose frames change size frame to frame.
constexpr StreamName ENCODED_STREAMS[] = {
    {.format = NXS_FRAME_MJPEG, .name = "mjpeg"},
    {.format = NXS_FRAME_H264, .name = "h264"},
};

/// The camera frame a served frame is: the stamp the camera node published it at, and its number.
struct CameraOrigin {
    int64_t realtime_ns;
    uint64_t number;
};

/// A consumer's process as the kernel vouches for it on the socket, and its program's name.
struct SeatPeer {
    int32_t pid;
    char program[32];
};

/**
 * @brief   The link a frames port serves and where its lines go.
 * @details `depth` is the session's depth, which bounds the device seats.
 *          `path` is the listener's path, which the served line names.
 *          `say` takes one line for the journal, from the loop's thread and
 *          from the port's.
 */
struct PortOptions {
    const char *port;
    const char *link;
    const char *path;
    uint32_t depth;
    std::function<void(const std::string &)> say;
};

/**
 * @brief   The owner's side of a link's frames socket: the seats, the slots
 *          and the ring buffers they hold, and the rule that hands each
 *          seat the newest frame it asks for.
 *
 * @details The port thread tells the port of each connection, packet and
 *          end. The frame loop asks where a frame's copy lands, hands each
 *          frame to the fan-out pass, and asks which frames it must keep
 *          and which it may give back. No call waits on a consumer, and the
 *          port thread never calls into the session: `serve` describes each
 *          ring buffer once, and the port thread sends what `serve` kept.
 *          One mutex guards the seats, the pool and the counts.
 *
 *          A seat sends `WANT` and is answered with the newest frame it has
 *          not had, at once or as the next frame lands, and holds each
 *          frame until its `RELEASE`. A seat holds its window at most
 *          (`STREAM`'s `window`): a device seat two frames, one in flight
 *          and one a sink keeps, and a copy seat one. A copy seat's frame is
 *          the loop's one copy in a slot of the pool; a device seat's is the
 *          session's own buffer, which the port keeps from the session while
 *          a seat holds it, and while it is the newest where the session's
 *          buffers cross. The port lends a device seat a frame only while
 *          the distinct buffers device seats hold stay at the depth less two
 *          or under, one kept for each other device seat that holds none, so
 *          the capture always finds a free buffer. A seat that would pass
 *          the bound skips the frame. A record the port cannot take, and a
 *          send the socket refuses, close that seat alone.
 */
class FramesPort {
public:
    /**
     * @brief   A port with no seat.
     * @details `STREAM` carries the build's `MAJOR` and `MINOR`
     *          (`FramesRecords.h`), and a `HELLO` of another major is refused.
     * @param   options  The link, its listener's path, the session's depth and the lines' sink.
     * @param   wire     Where the port's packets go.
     * @param   pool     The copy seats' slots.
     */
    FramesPort(const PortOptions &options, OwnerWireI &wire, SlotPoolI &pool);

    FramesPort(const FramesPort &) = delete;
    FramesPort &operator=(const FramesPort &) = delete;

    /**
     * @brief   A connection arrived. Port thread.
     * @details With every seat's place taken it is refused at once.
     * @param   seat  The connection's number, which `received`, `ended` and the wire name it by.
     * @param   peer  The consumer's process.
     */
    void opened(uint32_t seat, const SeatPeer &peer);

    /**
     * @brief   A packet from a seat: `HELLO`, `WANT` or `RELEASE`. Port thread.
     * @details A record of a type this release does not know is skipped; a
     *          packet of a connection the port closed is ignored.
     * @param   seat    The connection.
     * @param   packet  The packet as it arrived.
     */
    void received(uint32_t seat, std::span<const uint8_t> packet);

    /**
     * @brief   A connection ended; its seat's frames return. Port thread.
     * @details The wire closes the connection itself; the port does not.
     * @param   seat  The connection.
     */
    void ended(uint32_t seat);

    /**
     * @brief   Where the loop copies a frame: a free slot while a copy seat is attached. Loop thread.
     * @details An encoded stream's slot is the smallest power of two that holds the session's NV12 image, at the
     *          frame's width and height; a frame past it is the caller's to drop.
     * @param   frame  The frame the loop holds.
     * @return  The slot's first `frame_bytes(frame)` bytes, an encoded stream's slot whole; empty for the main's
     *          own buffer.
     */
    std::span<uint8_t> image(const nxs_frame &frame);

    /**
     * @brief   The fan-out pass: the frame becomes the newest, and each seat
     *          that asked gets it. It never waits. Loop thread.
     * @param   frame   The frame, copied where `image` said.
     * @param   source  The session, whose `share` describes a ring buffer the first time the loop holds it.
     * @param   bytes   An encoded frame's image in bytes, which its `FRAME` names; a raw frame's size is its format's.
     * @param   origin  The camera frame it is, which its `FRAME` names; zero for none.
     */
    void serve(const nxs_frame &frame, FrameSourceI &source, uint32_t bytes = 0, CameraOrigin origin = {});

    /**
     * @brief   Whether the loop keeps a frame past its pass: one a device
     *          seat holds, or the newest where a device seat could take its
     *          buffer. Loop thread.
     * @param   frame  A frame the loop released.
     * @return  true while the frame is the port's; `freed` hands it back.
     */
    [[nodiscard]] bool keeps(const nxs_frame &frame) const;

    /**
     * @brief   The frames the loop kept that no seat holds and that are no longer the newest. Loop thread.
     * @param   out  Receives them.
     * @return  The frames written to `out`.
     */
    uint32_t freed(std::span<nxs_frame> out);

    /**
     * @brief   The session closes to open again, as a rejoin does: the port
     *          forgets its buffers. Loop thread, before the close.
     * @details The ring buffers' descriptions, the frames the port keeps
     *          and the newest frame go, and `freed` hands none of them to
     *          the new session. A device seat that was sent a buffer is
     *          closed, said in one line, and its consumer connects again to
     *          the new session's buffers. A copy seat stays, its slots the
     *          pool's.
     */
    void forget_session();

private:
    /// What a table entry, a seat or a count answers for none.
    static constexpr uint32_t NONE = UINT32_MAX;

    /// Where a seat stands: a free place, a connection that sent no `HELLO`, or an attached seat.
    enum class Phase : uint8_t {
        FREE,
        OPENED,
        ATTACHED,
    };

    /// Whether the session's buffers cross: unknown before the first frame.
    enum class Device : uint8_t {
        UNKNOWN,
        SHARES,
        NONE,
    };

    /// Where a ring buffer's frame stands with the port.
    enum class Kept : uint8_t {
        NO,
        KEPT,
        FREED,
    };

    /// A frame a seat holds: its table entry and its index.
    struct Lent {
        uint32_t entry{NONE};
        uint64_t index{0};
    };

    /// One consumer's connection and its seat.
    struct Seat {
        Phase phase{Phase::FREE};
        uint32_t connection{0};
        SeatPeer peer{};
        uint32_t memory{0};
        bool streamed{false}; ///< its `STREAM` went
        bool wants{false}; ///< a `WANT` is out
        Lent held[nxs::frames::WINDOW_DEVICE]{}; ///< the frames it holds, the first `holds`
        uint32_t holds{0};
        uint32_t sent{0}; ///< a bit per table entry whose `SLOT` it has
        bool had{false}; ///< it was sent a frame, `last` its index
        uint64_t last{0};
        uint64_t frames{0};
        uint64_t skipped{0}; ///< the frames that passed between two frames it took
        uint32_t run{0}; ///< the frames that passed since its last frame, or since its stream
        bool stalled{false}; ///< the stall line went
    };

    /// One ring buffer of the session, as the loop first handed it out, and the frame the port keeps in it.
    struct Ring {
        int fd{-1};
        int share_rc{0};
        nxs_frame_shared shared{};
        uint8_t blob[NXS_FRAME_BLOB_MAX]{};
        uint32_t holders{0};
        Kept kept{Kept::NO};
        nxs_frame frame{};
    };

    /// The newest frame: its slot of the pool and its ring buffer, NONE where it has neither.
    struct Newest {
        bool valid{false};
        nxs_frame frame{};
        uint32_t slot{NONE};
        uint32_t ring{NONE};
        uint32_t bytes{0}; ///< an encoded frame's image in bytes, 0 for a raw one
        CameraOrigin origin{};
    };

    /// The frames a seat of the seat's memory may hold at once.
    static uint32_t window_of(const Seat &seat);

    void hello(Seat &seat, std::span<const uint8_t> packet);
    void want(Seat &seat);
    void release(Seat &seat, std::span<const uint8_t> packet);

    /// The frame's ring buffer, described by `share` the first time it is seen; NONE for a frame with none.
    uint32_t ring_of(const nxs_frame &frame, FrameSourceI &source);
    /// The newest frame stops being it: it passed each seat that never had it, and its slot and buffer may go.
    void retire_newest();
    /// The seat's `STREAM`, once the stream is known, or its refusal.
    void stream_to(Seat &seat);
    /// The newest frame to the seat: its buffer's `SLOT` the first time, then its `FRAME`.
    void deliver(Seat &seat);
    /// The seat's frame `held[i]` back: a slot to the pool, a ring buffer to `freed`, once nothing else keeps it.
    void unhold(Seat &seat, uint32_t i);
    /// Every frame the seat holds back.
    void unhold_all(Seat &seat);
    void refuse(Seat &seat, int error, const std::string &line);
    void cannot_take(Seat &seat);
    void drop(Seat &seat);
    /// A packet to the seat; a failed send drops the seat and answers false.
    bool send(Seat &seat, std::span<const uint8_t> packet, int descriptor);
    void say_served() const;
    void say_end(const Seat &seat) const;

    Seat *seat_of(uint32_t connection);
    [[nodiscard]] uint32_t attached(uint32_t memory) const;
    [[nodiscard]] uint32_t streamed(uint32_t memory) const;
    /// The copy seats the pool's bytes allow for the stream.
    [[nodiscard]] uint32_t copy_seats() const;
    /// The device seats the session's depth allows.
    [[nodiscard]] uint32_t device_seats() const;
    /// The distinct ring buffers device seats may hold together: the depth less the newest and the next capture.
    [[nodiscard]] uint32_t device_buffers() const;
    /// The distinct ring buffers device seats hold now.
    [[nodiscard]] uint32_t held_buffers() const;
    /// Whether lending the newest frame to a device seat keeps the held buffers within `device_buffers`.
    [[nodiscard]] bool fits(const Seat &seat) const;
    /// Whether the seat asked, holds less than its window, and the newest is a frame it has not had that it may take.
    [[nodiscard]] bool deliverable(const Seat &seat) const;
    [[nodiscard]] std::string link() const;
    [[nodiscard]] std::string who(const Seat &seat) const;
    /// The seat's process, `<program> (pid N)`, or `a consumer (pid N)` where its program's name did not read.
    [[nodiscard]] std::string named(const Seat &seat) const;
    [[nodiscard]] std::string every_seat_taken() const;
    [[nodiscard]] std::string no_device_buffer() const;

    PortOptions _options;
    OwnerWireI &_wire;
    SlotPoolI &_pool;
    mutable std::mutex _lock;
    Seat _seats[SEATS]{};
    Ring _rings[nxs::frames::SLOTS]{};
    uint32_t _slot_holders[nxs::frames::SLOTS]{};
    uint32_t _writing{NONE}; ///< the slot `image` handed for the frame `_writing_index`, not served yet
    uint64_t _writing_index{0};
    Newest _newest{};
    bool _streaming{false};
    nxs_frame _stream{}; ///< the first frame served, which names the stream
    uint64_t _stream_bytes{0};
    Device _device{Device::UNKNOWN};
    nxs_frame_shared _device_stream{}; ///< the first ring buffer's record, which names a device seat's stream
};

} // namespace nxs::owner
