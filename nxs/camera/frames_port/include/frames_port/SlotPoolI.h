// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

#include <span>

namespace nxs::owner {

/**
 * @brief   The memory the frames port copies frames into for its copy seats:
 *          slots of one size, each with a descriptor a consumer maps.
 *
 * @details A slot is created at its first `take` and kept until the pool
 *          ends, so the pool commits only the slots ever held at once.
 *          `take` hands the lowest free one. On Linux a slot is anonymous
 *          shared memory, sealed against every write but the owner's map; a
 *          test's pool may be any memory.
 */
class SlotPoolI {
public:
    /// What `take` answers when no slot is free or none can be made.
    static constexpr uint32_t NONE = UINT32_MAX;

    virtual ~SlotPoolI() = default;

    /**
     * @brief   Take the lowest free slot, created at first use.
     * @param   bytes  The slot's size, every slot's: the first `take` sets it.
     * @return  The slot, or `NONE` for none free, a size other than the
     *          pool's, or memory that could not be made.
     */
    virtual uint32_t take(uint64_t bytes) = 0;

    /**
     * @brief   Free a slot `take` handed; its memory stays for the next `take`.
     * @param   slot  The slot.
     */
    virtual void give(uint32_t slot) = 0;

    /**
     * @brief   The owner's writable map of a slot.
     * @param   slot  The slot.
     * @return  The slot's bytes; empty for a slot never made.
     */
    [[nodiscard]] virtual std::span<uint8_t> image(uint32_t slot) = 0;

    /**
     * @brief   The descriptor a consumer maps the slot by, sent beside its `SLOT` record.
     * @param   slot  The slot.
     * @return  The descriptor, the pool's own; -1 for a slot never made or a host with none.
     */
    [[nodiscard]] virtual int descriptor(uint32_t slot) const = 0;
};

} // namespace nxs::owner
