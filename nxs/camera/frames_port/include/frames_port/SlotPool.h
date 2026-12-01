// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include "frames_port/SlotPoolI.h"

namespace nxs::owner {

/**
 * @brief   The copy seats' slots as sealed anonymous shared memory.
 *
 * @details Each slot is a `memfd_create` file the owner maps writable, then
 *          seals against shrinking, growing and every later writable use,
 *          so no descriptor a consumer holds or reopens writes a frame. The
 *          seal belongs to the memory, so it holds for every descriptor. A
 *          slot lives until the pool ends. A host without the seal, the Mac
 *          among them, makes no slot.
 */
class SlotPool final : public SlotPoolI {
public:
    SlotPool() = default;
    ~SlotPool() override;

    SlotPool(const SlotPool &) = delete;
    SlotPool &operator=(const SlotPool &) = delete;

    uint32_t take(uint64_t bytes) override;

    void give(uint32_t slot) override;

    [[nodiscard]] std::span<uint8_t> image(uint32_t slot) override;

    [[nodiscard]] int descriptor(uint32_t slot) const override;

private:
    /// One slot: its sealed file, the owner's writable map of it, and whether the port holds it.
    struct Slot {
        int fd{-1};
        uint8_t *map{nullptr};
        bool held{false};
    };

    /**
     * @brief   Make a slot's file, map it writable, then seal it.
     * @param   slot   Receives the file and the map; left as it was on a failure.
     * @param   bytes  The slot's size.
     * @return  0, `-ENOTSUP` on a host without sealed memory, or the failed call's negative errno.
     */
    static int make(Slot &slot, uint64_t bytes);

    /// Slots the pool makes at most: a link's seats and the two the loop holds fit under it.
    static constexpr uint32_t SLOTS = 16;

    Slot _slots[SLOTS]{};
    uint64_t _bytes{0};
};

} // namespace nxs::owner
