// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "frames_port/FramesPort.h"

#include <algorithm>
#include <bit>

namespace nxs::owner {

namespace {

/// A record's packet as this release sends it, its blob after it.
template<typename R>
std::span<const uint8_t> packet_of(const R &record, const std::span<uint8_t> out,
                                   const std::span<const uint8_t> blob = {}) {
    return out.first(nxs::frames::encode(record, out, blob));
}

/// A `REFUSED` of `error` and `line`, the line cut to the record's text.
nxs::frames::Refused refused_of(const int error, const std::string &line) {
    nxs::frames::Refused record{};
    record.error = error;
    snprintf(record.text, sizeof(record.text), "%s", line.c_str());

    return record;
}

/// The encoded stream of a format, nullptr for a raw format.
const StreamName *encoded_stream(const uint32_t format) {
    for (const StreamName &stream: ENCODED_STREAMS) {
        if (stream.format == format) {
            return &stream;
        }
    }

    return nullptr;
}

/// Whether the format names an encoded stream.
bool encoded(const uint32_t format) {
    return encoded_stream(format) != nullptr;
}

/// The bytes of a copy seat's slot: a raw frame's image, or the smallest power of two that holds the session's
/// NV12 image for an encoded stream.
uint64_t copy_bytes(const nxs_frame &frame) {
    if (!encoded(frame.format)) {
        return nxs::cam::frame_bytes(frame);
    }
    nxs_frame nv12 = frame;
    nv12.pitch = frame.width;
    nv12.format = NXS_FRAME_NV12;

    return std::bit_ceil(static_cast<uint64_t>(nxs::cam::frame_bytes(nv12)));
}

/// A stream's format by name in the served line.
const char *stream_name(const uint32_t format) {
    const StreamName *const stream = encoded_stream(format);

    return stream != nullptr ? stream->name : nxs::cam::format_name(format);
}

} // namespace

FramesPort::FramesPort(const PortOptions &options, OwnerWireI &wire, SlotPoolI &pool)
    : _options(options)
      , _wire(wire)
      , _pool(pool) {
}

void FramesPort::opened(const uint32_t seat, const SeatPeer &peer) {
    const std::lock_guard<std::mutex> hold(_lock);
    for (Seat &place: _seats) {
        if (place.phase == Phase::FREE) {
            place = Seat{};
            place.phase = Phase::OPENED;
            place.connection = seat;
            place.peer = peer;
            place.peer.program[sizeof(place.peer.program) - 1] = '\0';
            return;
        }
    }
    uint8_t bytes[sizeof(nxs::frames::Refused)];
    const nxs::frames::Refused refused =
        refused_of(ENOSPC, link() + ": every seat of the link's frames is taken (" + std::to_string(SEATS) + ")");
    // The close follows whether or not the refusal went: the consumer reads the end either way.
    static_cast<void>(_wire.send(seat, packet_of(refused, bytes), -1));
    _wire.close(seat);
}

void FramesPort::received(const uint32_t seat, const std::span<const uint8_t> packet) {
    const std::lock_guard<std::mutex> hold(_lock);
    Seat *const place = seat_of(seat);
    if (place == nullptr) {
        return;
    }
    switch (nxs::frames::type_of(packet)) {
    case nxs::frames::RecordType::HELLO:
        hello(*place, packet);
        break;
    case nxs::frames::RecordType::WANT:
        want(*place);
        break;
    case nxs::frames::RecordType::RELEASE:
        release(*place, packet);
        break;
    case nxs::frames::RecordType::NONE:
    case nxs::frames::RecordType::STREAM:
    case nxs::frames::RecordType::SLOT:
    case nxs::frames::RecordType::FRAME:
    case nxs::frames::RecordType::REFUSED:
        cannot_take(*place);
        break;
    default:
        // A later release's record: skipped.
        break;
    }
}

void FramesPort::ended(const uint32_t seat) {
    const std::lock_guard<std::mutex> hold(_lock);
    Seat *const place = seat_of(seat);
    if (place == nullptr) {
        return;
    }
    if (place->phase == Phase::ATTACHED) {
        say_end(*place);
    }
    unhold_all(*place);
    *place = Seat{};
}

std::span<uint8_t> FramesPort::image(const nxs_frame &frame) {
    const std::lock_guard<std::mutex> hold(_lock);
    if (attached(NXS_FRAMES_COPIES) == 0) {
        // The last copy seat left: the pool keeps no slot for a copy nobody reads.
        if (_writing != NONE) {
            _pool.give(_writing);
            _writing = NONE;
        }
        return {};
    }
    const size_t bytes = copy_bytes(frame);
    if (_writing != NONE) {
        // A copy the loop wrote and did not serve: its slot takes this frame.
        if (const std::span<uint8_t> image = _pool.image(_writing); image.size() >= bytes) {
            _writing_index = frame.index;
            return image.first(bytes);
        }
        _pool.give(_writing);
        _writing = NONE;
    }
    const uint32_t slot = _pool.take(bytes);
    if (slot == SlotPoolI::NONE) {
        return {};
    }
    const std::span<uint8_t> image = _pool.image(slot);
    if (slot >= nxs::frames::SLOTS || _pool.descriptor(slot) < 0 || image.size() < bytes) {
        _pool.give(slot);
        return {};
    }
    _writing = slot;
    _writing_index = frame.index;

    return image.first(bytes);
}

void FramesPort::serve(const nxs_frame &frame, FrameSourceI &source, const uint32_t bytes,
                       const CameraOrigin origin) {
    const std::lock_guard<std::mutex> hold(_lock);
    const bool first = !_streaming;
    if (first) {
        _streaming = true;
        _stream = frame;
        _stream_bytes = copy_bytes(frame);
    }
    const uint32_t ring = ring_of(frame, source);
    if (first) {
        say_served();
    }
    retire_newest();
    _newest = {.valid = true, .frame = frame, .slot = NONE, .ring = ring, .bytes = encoded(frame.format) ? bytes : 0,
               .origin = origin};
    if (_writing != NONE && _writing_index == frame.index) {
        _newest.slot = _writing;
        _writing = NONE;
    }
    if (ring != NONE && _rings[ring].share_rc == 0) {
        _rings[ring].kept = Kept::KEPT;
        _rings[ring].frame = frame;
    }
    for (Seat &seat: _seats) {
        stream_to(seat);
    }
    for (Seat &seat: _seats) {
        if (deliverable(seat)) {
            deliver(seat);
        }
    }
}

bool FramesPort::keeps(const nxs_frame &frame) const {
    const std::lock_guard<std::mutex> hold(_lock);
    if (frame.fd < 0) {
        return false;
    }
    for (const Ring &ring: _rings) {
        if (ring.fd == frame.fd) {
            return ring.kept != Kept::NO && ring.frame.index == frame.index;
        }
    }

    return false;
}

uint32_t FramesPort::freed(const std::span<nxs_frame> out) {
    const std::lock_guard<std::mutex> hold(_lock);
    uint32_t count = 0;
    for (Ring &ring: _rings) {
        if (ring.kept == Kept::FREED && count < out.size()) {
            out[count++] = ring.frame;
            ring.kept = Kept::NO;
        }
    }

    return count;
}

void FramesPort::forget_session() {
    const std::lock_guard<std::mutex> hold(_lock);
    for (Seat &seat: _seats) {
        // A consumer takes no second SLOT of an entry, so a seat that holds the closed session's table starts anew.
        if (seat.phase == Phase::ATTACHED && seat.memory == NXS_FRAMES_DEVICE && seat.sent != 0) {
            _options.say(who(seat) + " held the closed session's buffers: its seat is closed, and its consumer "
                         "connects again");
            drop(seat);
        }
    }
    if (_newest.slot != NONE && _slot_holders[_newest.slot] == 0) {
        _pool.give(_newest.slot);
    }
    _newest = Newest{};
    for (Ring &ring: _rings) {
        ring = Ring{};
    }
}

uint32_t FramesPort::window_of(const Seat &seat) {
    return seat.memory == NXS_FRAMES_DEVICE ? nxs::frames::WINDOW_DEVICE : nxs::frames::WINDOW_COPY;
}

void FramesPort::hello(Seat &seat, const std::span<const uint8_t> packet) {
    nxs::frames::Hello record{};
    if (seat.phase != Phase::OPENED || !nxs::frames::decode(packet, record)) {
        cannot_take(seat);
        return;
    }
    if (record.major != nxs::frames::MAJOR) {
        refuse(seat, EPROTO,
               link() + ": the link's owner runs release " + std::to_string(nxs::frames::MAJOR) + "." +
                   std::to_string(nxs::frames::MINOR) + ", which takes no consumer of release " +
                   std::to_string(record.major) + "." + std::to_string(record.minor));
        return;
    }
    if (record.memory == NXS_FRAMES_COPIES) {
        if (_streaming && streamed(NXS_FRAMES_COPIES) >= copy_seats()) {
            refuse(seat, ENOSPC, every_seat_taken());
            return;
        }
    } else if (record.memory == NXS_FRAMES_DEVICE) {
        if (device_seats() == 0 || _device == Device::NONE) {
            refuse(seat, ENOTSUP, no_device_buffer());
            return;
        }
        if (attached(NXS_FRAMES_DEVICE) >= device_seats()) {
            refuse(seat, ENOSPC,
                   link() + ": every device seat of the link's frames is taken (" + std::to_string(device_seats()) +
                       "): take a copy seat, or end a consumer");
            return;
        }
    } else {
        refuse(seat, ENOTSUP, link() + ": the link's owner serves no memory " + std::to_string(record.memory));
        return;
    }
    seat.phase = Phase::ATTACHED;
    seat.memory = record.memory;
    _options.say(who(seat) + (record.memory == NXS_FRAMES_DEVICE ? " attached, device buffers" : " attached"));
    stream_to(seat);
}

void FramesPort::want(Seat &seat) {
    if (seat.phase != Phase::ATTACHED || seat.holds >= window_of(seat)) {
        cannot_take(seat);
        return;
    }
    seat.wants = true;
    if (deliverable(seat)) {
        deliver(seat);
    }
}

void FramesPort::release(Seat &seat, const std::span<const uint8_t> packet) {
    nxs::frames::Release record{};
    if (seat.phase != Phase::ATTACHED || !nxs::frames::decode(packet, record)) {
        cannot_take(seat);
        return;
    }
    for (uint32_t i = 0; i < seat.holds; i++) {
        if (seat.held[i].entry == record.slot && seat.held[i].index == record.index) {
            unhold(seat, i);
            return;
        }
    }
    cannot_take(seat);
}

uint32_t FramesPort::ring_of(const nxs_frame &frame, FrameSourceI &source) {
    if (frame.fd < 0) {
        if (_device == Device::UNKNOWN) {
            _device = Device::NONE;
        }
        return NONE;
    }
    uint32_t free = NONE;
    for (uint32_t i = 0; i < nxs::frames::SLOTS; i++) {
        if (_rings[i].fd == frame.fd) {
            return i;
        }
        if (_rings[i].fd < 0 && free == NONE) {
            free = i;
        }
    }
    if (free == NONE) {
        // A ring past a seat's table: its frames are no device seat's.
        return NONE;
    }
    Ring &ring = _rings[free];
    ring.fd = frame.fd;
    ring.shared = {};
    ring.share_rc = source.share(frame, ring.shared, ring.blob);
    if (ring.share_rc == 0 && ring.shared.blob_size > sizeof(ring.blob)) {
        ring.share_rc = -ENOSPC;
    }
    if (_device == Device::UNKNOWN) {
        _device = ring.share_rc == 0 ? Device::SHARES : Device::NONE;
        _device_stream = ring.shared;
    }

    return free;
}

void FramesPort::retire_newest() {
    if (!_newest.valid) {
        return;
    }
    for (Seat &seat: _seats) {
        if (seat.phase != Phase::ATTACHED || !seat.streamed || (seat.had && seat.last == _newest.frame.index)) {
            continue;
        }
        if (++seat.run == STALL_FRAMES && !seat.stalled) {
            seat.stalled = true;
            // A device seat that asks and took nothing was held back by the bound, not by its consumer.
            if (seat.wants && seat.memory == NXS_FRAMES_DEVICE) {
                _options.say(who(seat) + " asks, and the device seats hold " + std::to_string(held_buffers()) +
                             " of the ring's " + std::to_string(_options.depth) + " buffers: it is skipped");
            } else {
                _options.say(who(seat) + " takes no frame: it is skipped");
            }
        }
    }
    if (_newest.slot != NONE && _slot_holders[_newest.slot] == 0) {
        _pool.give(_newest.slot);
    }
    if (_newest.ring != NONE) {
        if (Ring &ring = _rings[_newest.ring]; ring.holders == 0 && ring.kept == Kept::KEPT) {
            ring.kept = Kept::FREED;
        }
    }
    _newest = Newest{};
}

void FramesPort::stream_to(Seat &seat) {
    if (seat.phase != Phase::ATTACHED || seat.streamed || !_streaming) {
        return;
    }
    nxs::frames::Stream record{};
    record.major = nxs::frames::MAJOR;
    record.minor = nxs::frames::MINOR;
    record.width = _stream.width;
    record.height = _stream.height;
    record.memory = seat.memory;
    record.slots = nxs::frames::SLOTS;
    record.window = window_of(seat);
    if (seat.memory == NXS_FRAMES_COPIES) {
        // Seats that attached before the first frame are counted against the slots' bytes it brought.
        if (streamed(NXS_FRAMES_COPIES) >= copy_seats()) {
            refuse(seat, ENOSPC, every_seat_taken());
            return;
        }
        record.format = _stream.format;
        record.pitch = _stream.pitch;
        record.bytes = _stream_bytes;
    } else {
        if (_device == Device::NONE) {
            refuse(seat, ENOTSUP, no_device_buffer());
            return;
        }
        record.format = _device_stream.format;
        record.pitch = _device_stream.pitch[0];
        record.bytes = _device_stream.size;
        memcpy(record.kind, _device_stream.memory, sizeof(record.kind));
        record.kind[sizeof(record.kind) - 1] = '\0';
    }
    uint8_t bytes[sizeof(record)];
    if (send(seat, packet_of(record, bytes), -1)) {
        seat.streamed = true;
    }
}

void FramesPort::deliver(Seat &seat) {
    uint8_t bytes[nxs::frames::PACKET_MAX];
    const bool copies = seat.memory == NXS_FRAMES_COPIES;
    const uint32_t entry = copies ? _newest.slot : _newest.ring;
    if ((seat.sent & (1U << entry)) == 0) {
        if (copies) {
            nxs::frames::Slot record{};
            record.slot = entry;
            record.bytes = _stream_bytes;
            record.pitch[0] = _stream.pitch;
            record.count = 1;
            record.format = _stream.format;
            if (!send(seat, packet_of(record, bytes), _pool.descriptor(entry))) {
                return;
            }
        } else {
            const Ring &ring = _rings[entry];
            const nxs::frames::Slot record = nxs::frames::slot_of(entry, ring.shared);
            if (!send(seat, packet_of(record, bytes, std::span<const uint8_t>(ring.blob, ring.shared.blob_size)),
                      ring.fd)) {
                return;
            }
        }
        seat.sent |= 1U << entry;
    }
    nxs::frames::Frame record{};
    record.slot = entry;
    record.index = _newest.frame.index;
    record.timestamp_ns = _newest.frame.timestamp_ns;
    record.exposure_ns = _newest.frame.exposure_ns;
    record.gain = _newest.frame.gain;
    record.bytes = _newest.bytes;
    record.realtime_ns = _newest.origin.realtime_ns;
    record.number = _newest.origin.number;
    if (!send(seat, packet_of(record, bytes), -1)) {
        return;
    }
    if (copies) {
        _slot_holders[entry]++;
    } else {
        _rings[entry].holders++;
    }
    seat.held[seat.holds++] = {.entry = entry, .index = _newest.frame.index};
    seat.wants = false;
    if (seat.had) {
        // The frames before its first and after its last frame passed while the seat was not reading: not its skips.
        seat.skipped += seat.run;
    }
    seat.had = true;
    seat.last = _newest.frame.index;
    seat.frames++;
    if (seat.stalled) {
        _options.say(who(seat) + " takes frames again, " + std::to_string(seat.run) + " skipped");
        seat.stalled = false;
    }
    seat.run = 0;
}

void FramesPort::unhold(Seat &seat, const uint32_t i) {
    const uint32_t entry = seat.held[i].entry;
    // The last frame takes the given one's place: the order of what a seat holds is no rule.
    seat.held[i] = seat.held[--seat.holds];
    seat.held[seat.holds] = Lent{};
    if (seat.memory == NXS_FRAMES_COPIES) {
        if (--_slot_holders[entry] == 0 && entry != _newest.slot && entry != _writing) {
            _pool.give(entry);
        }
        return;
    }
    if (Ring &ring = _rings[entry]; --ring.holders == 0 && entry != _newest.ring && ring.kept == Kept::KEPT) {
        ring.kept = Kept::FREED;
    }
}

void FramesPort::unhold_all(Seat &seat) {
    while (seat.holds > 0) {
        unhold(seat, seat.holds - 1);
    }
}

void FramesPort::refuse(Seat &seat, const int error, const std::string &line) {
    uint8_t bytes[sizeof(nxs::frames::Refused)];
    // The close follows whether or not the refusal went: the consumer reads the end either way.
    static_cast<void>(_wire.send(seat.connection, packet_of(refused_of(error, line), bytes), -1));
    drop(seat);
}

void FramesPort::cannot_take(Seat &seat) {
    _options.say(who(seat) + " sent a record this owner cannot take: its seat is closed");
    drop(seat);
}

void FramesPort::drop(Seat &seat) {
    unhold_all(seat);
    _wire.close(seat.connection);
    seat = Seat{};
}

bool FramesPort::send(Seat &seat, const std::span<const uint8_t> packet, const int descriptor) {
    const int rc = _wire.send(seat.connection, packet, descriptor);
    if (rc == 0) {
        return true;
    }
    if (rc == -EAGAIN) {
        _options.say(link() + ": a record to " + named(seat) + " could not be sent: its seat is closed");
    } else {
        // The connection ended under the send: the port hears no more of it.
        say_end(seat);
    }
    drop(seat);

    return false;
}

void FramesPort::say_served() const {
    std::string line = link() + ": frames served at " + _options.path + " (" +
                       stream_name(_stream.format) + " " + std::to_string(_stream.width) + "x" +
                       std::to_string(_stream.height) + ", " + std::to_string(copy_seats()) + " seats";
    if (_device == Device::SHARES && device_seats() > 0) {
        const char *const kind = _device_stream.memory[0] != '\0' ? _device_stream.memory : "dmabuf";
        line += std::string("; device buffers ") + nxs::cam::format_name(_device_stream.format) + " " + kind + ", " +
                std::to_string(device_seats()) + " seats of " + std::to_string(nxs::frames::WINDOW_DEVICE) +
                " frames";
    }
    _options.say(line + ")");
}

void FramesPort::say_end(const Seat &seat) const {
    if (seat.holds > 0) {
        const std::string held = seat.holds == 1 ? "a frame" : std::to_string(seat.holds) + " frames";
        _options.say(who(seat) + " ended holding " + held + ", taken back after " + std::to_string(seat.frames) +
                     " frames");
        return;
    }
    _options.say(who(seat) + " left after " + std::to_string(seat.frames) + " frames, " +
                 std::to_string(seat.skipped) + " skipped");
}

FramesPort::Seat *FramesPort::seat_of(const uint32_t connection) {
    for (Seat &seat: _seats) {
        if (seat.phase != Phase::FREE && seat.connection == connection) {
            return &seat;
        }
    }

    return nullptr;
}

uint32_t FramesPort::attached(const uint32_t memory) const {
    uint32_t count = 0;
    for (const Seat &seat: _seats) {
        count += seat.phase == Phase::ATTACHED && seat.memory == memory ? 1 : 0;
    }

    return count;
}

uint32_t FramesPort::streamed(const uint32_t memory) const {
    uint32_t count = 0;
    for (const Seat &seat: _seats) {
        count += seat.phase == Phase::ATTACHED && seat.memory == memory && seat.streamed ? 1 : 0;
    }

    return count;
}

uint32_t FramesPort::copy_seats() const {
    if (!_streaming || _stream_bytes == 0) {
        return SEATS;
    }
    // The seats' frames, the newest and the one being written share the pool.
    const uint64_t slots = POOL_BYTES / _stream_bytes;

    return slots <= 2 ? 0 : static_cast<uint32_t>(std::min<uint64_t>(SEATS, slots - 2));
}

uint32_t FramesPort::device_seats() const {
    return std::min(DEVICE_SEATS, device_buffers());
}

uint32_t FramesPort::device_buffers() const {
    // The capture that lands next and the newest frame keep two of the session's buffers.
    return _options.depth <= 2 ? 0 : _options.depth - 2;
}

uint32_t FramesPort::held_buffers() const {
    uint32_t count = 0;
    for (const Ring &ring: _rings) {
        count += ring.holders > 0 ? 1 : 0;
    }

    return count;
}

bool FramesPort::fits(const Seat &seat) const {
    // A seat that keeps up shares the newest frame's buffer with the others: only seats out of phase add buffers.
    uint32_t held = held_buffers() + (_rings[_newest.ring].holders == 0 ? 1 : 0);
    // A device seat that holds nothing keeps a buffer, so the others' second frames never starve its first.
    for (const Seat &other: _seats) {
        held += &other != &seat && other.phase == Phase::ATTACHED && other.memory == NXS_FRAMES_DEVICE
                && other.holds == 0 ? 1 : 0;
    }

    return held <= device_buffers();
}

bool FramesPort::deliverable(const Seat &seat) const {
    if (seat.phase != Phase::ATTACHED || !seat.streamed || !seat.wants || seat.holds >= window_of(seat)
        || !_newest.valid || (seat.had && seat.last == _newest.frame.index)) {
        return false;
    }
    if (seat.memory == NXS_FRAMES_COPIES) {
        return _newest.slot != NONE;
    }

    return _newest.ring != NONE && _rings[_newest.ring].share_rc == 0 && fits(seat);
}

std::string FramesPort::link() const {
    return std::string(_options.port) + "/" + _options.link;
}

std::string FramesPort::who(const Seat &seat) const {
    return link() + ": " + named(seat);
}

std::string FramesPort::named(const Seat &seat) const {
    const std::string program = seat.peer.program[0] != '\0' ? seat.peer.program : "a consumer";

    return program + " (pid " + std::to_string(seat.peer.pid) + ")";
}

std::string FramesPort::every_seat_taken() const {
    return link() + ": every seat of the link's frames is taken (" + std::to_string(copy_seats()) + ")";
}

std::string FramesPort::no_device_buffer() const {
    return link() + ": the link's owner serves no device buffer: take a copy seat";
}

} // namespace nxs::owner
