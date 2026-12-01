// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "frames_port/SlotPool.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

namespace nxs::owner {

namespace {

#if defined(__linux__)
/// `F_SEAL_FUTURE_WRITE` (kernel 5.1), which an older C library does not name.
constexpr int SEAL_FUTURE_WRITE = 0x0010;
#ifdef F_SEAL_FUTURE_WRITE
static_assert(F_SEAL_FUTURE_WRITE == SEAL_FUTURE_WRITE);
#endif
#endif

} // namespace

SlotPool::~SlotPool() {
    for (const Slot &slot: _slots) {
        if (slot.map != nullptr) {
            munmap(slot.map, static_cast<size_t>(_bytes));
        }
        if (slot.fd >= 0) {
            ::close(slot.fd);
        }
    }
}

uint32_t SlotPool::take(const uint64_t bytes) {
    if (bytes == 0 || (_bytes != 0 && bytes != _bytes)) {
        return NONE;
    }
    for (uint32_t i = 0; i < SLOTS; i++) {
        Slot &slot = _slots[i];
        if (slot.held) {
            continue;
        }
        if (slot.fd < 0 && make(slot, bytes) != 0) {
            return NONE;
        }
        _bytes = bytes;
        slot.held = true;

        return i;
    }

    return NONE;
}

void SlotPool::give(const uint32_t slot) {
    if (slot < SLOTS) {
        _slots[slot].held = false;
    }
}

std::span<uint8_t> SlotPool::image(const uint32_t slot) {
    if (slot >= SLOTS || _slots[slot].map == nullptr) {
        return {};
    }

    return {_slots[slot].map, static_cast<size_t>(_bytes)};
}

int SlotPool::descriptor(const uint32_t slot) const {
    return slot < SLOTS ? _slots[slot].fd : -1;
}

int SlotPool::make(Slot &slot, const uint64_t bytes) {
#if defined(__linux__)
    const int fd = memfd_create("nxs-frames-slot", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (fd < 0) {
        return -errno;
    }
    if (ftruncate(fd, static_cast<off_t>(bytes)) != 0) {
        const int rc = -errno;
        ::close(fd);
        return rc;
    }
    // The owner's map is made before the seal, so it alone stays writable.
    void *const map = mmap(nullptr, static_cast<size_t>(bytes), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (map == MAP_FAILED) {
        const int rc = -errno;
        ::close(fd);
        return rc;
    }
    if (fcntl(fd, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | SEAL_FUTURE_WRITE | F_SEAL_SEAL) != 0) {
        const int rc = -errno;
        munmap(map, static_cast<size_t>(bytes));
        ::close(fd);
        return rc;
    }
    slot.fd = fd;
    slot.map = static_cast<uint8_t *>(map);

    return 0;
#else
    static_cast<void>(slot);
    static_cast<void>(bytes);

    return -ENOTSUP;
#endif
}

} // namespace nxs::owner
