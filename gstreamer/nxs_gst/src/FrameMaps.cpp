// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "FrameMaps.h"

#include <errno.h>
#include <sys/mman.h>

#include <gst/gst.h>

#if defined(__linux__)
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#endif

namespace nxs_gst {

namespace {

#if defined(__linux__)
constexpr uint64_t READ_START = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ;
constexpr uint64_t READ_END = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
#else
constexpr uint64_t READ_START = 0;
constexpr uint64_t READ_END = 0;
#endif

} // namespace

FrameMaps::~FrameMaps() {
    clear();
}

const uint8_t *FrameMaps::begin(const int fd, const uint64_t size) {
    const Map *const map = mapped(fd, size);
    if (map == nullptr || sync(fd, READ_START) != 0) {
        return nullptr;
    }

    return static_cast<const uint8_t *>(map->addr);
}

int FrameMaps::end(const int fd) {
    return sync(fd, READ_END);
}

void FrameMaps::clear() {
    for (uint32_t i = 0; i < _count; i++) {
        if (munmap(_maps[i].addr, _maps[i].size) != 0) {
            GST_WARNING("a frame's buffer did not unmap: %s", g_strerror(errno));
        }
    }
    _count = 0;
}

int FrameMaps::sync(const int fd, const uint64_t flags) {
#if defined(__linux__)
    dma_buf_sync request{};
    request.flags = flags;
    // A plain file is no dmabuf: its pages are the CPU's own, and the kernel says ENOTTY.
    if (ioctl(fd, DMA_BUF_IOCTL_SYNC, &request) != 0 && errno != ENOTTY) {
        return -errno;
    }
#else
    static_cast<void>(fd);
    static_cast<void>(flags);
#endif

    return 0;
}

const FrameMaps::Map *FrameMaps::mapped(const int fd, const uint64_t size) {
    for (uint32_t i = 0; i < _count; i++) {
        if (_maps[i].fd == fd && _maps[i].size == size) {
            return &_maps[i];
        }
    }
    if (_count == MAPS_MAX || size == 0) {
        return nullptr;
    }
    void *const addr = mmap(nullptr, size, PROT_READ, MAP_SHARED, fd, 0);
    if (addr == MAP_FAILED) {
        return nullptr;
    }
    _maps[_count] = Map{.fd = fd, .addr = addr, .size = size};

    return &_maps[_count++];
}

} // namespace nxs_gst
