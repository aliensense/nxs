// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

namespace nxs_gst {

/**
 * @brief   A session's dmabufs mapped for the CPU to read, each once.
 *
 * @details A frame library hands its frames out of a few device buffers, the
 *          same fds frame after frame: each maps read-only at its first read
 *          and stays mapped until `clear`. Around each read the CPU's view of
 *          a dmabuf is made coherent (`DMA_BUF_IOCTL_SYNC`); a plain file,
 *          which the test frame library hands out, needs none.
 */
class FrameMaps {
public:
    FrameMaps() = default;
    ~FrameMaps();

    FrameMaps(const FrameMaps &) = delete;
    FrameMaps &operator=(const FrameMaps &) = delete;

    /**
     * @brief   Open a buffer's bytes for a read: mapped at its first read,
     *          the CPU's view made coherent.
     * @param   fd    The buffer's dmabuf.
     * @param   size  Its bytes.
     * @return  Its bytes, or NULL where it does not map or sync, or where
     *          `MAPS_MAX` other buffers are mapped.
     */
    const uint8_t *begin(int fd, uint64_t size);

    /**
     * @brief   End the read `begin` opened.
     * @param   fd  The buffer's dmabuf.
     * @return  0, or a negative errno where the buffer's sync refused.
     */
    int end(int fd);

    /// Unmap every buffer, before its session closes.
    void clear();

private:
    /// One mapped buffer.
    struct Map {
        int fd;
        void *addr;
        uint64_t size;
    };

    /// The kernel's coherence sync of a dmabuf's CPU view: 0, or a negative errno.
    static int sync(int fd, uint64_t flags);

    /// The map of `fd` at `size`, made at its first read; nullptr where it does not map.
    const Map *mapped(int fd, uint64_t size);

    /// The most buffers mapped at once, the most a frame library's session hands out.
    static constexpr uint32_t MAPS_MAX = 8;

    Map _maps[MAPS_MAX]{};
    uint32_t _count{0};
};

} // namespace nxs_gst
