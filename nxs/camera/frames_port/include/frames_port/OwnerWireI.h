// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

#include <span>

namespace nxs::owner {

/**
 * @brief   What the frames port sends to its seats: a socket on Linux, a
 *          list in a test.
 *
 * @details A seat's number names one connection for the port's life: the
 *          wire never hands a later connection the number of an earlier
 *          one. The port calls `send` and `close` with its own lock held,
 *          so neither calls back into the port.
 */
class OwnerWireI {
public:
    virtual ~OwnerWireI() = default;

    /**
     * @brief   One packet to a seat, a descriptor beside it. It never waits.
     * @param   seat        The seat's connection, as `FramesPort::opened` named it.
     * @param   packet      The record's bytes.
     * @param   descriptor  A descriptor the consumer receives beside the
     *                      packet, -1 for none; the sender keeps its own.
     * @return  0, `-EAGAIN` for a full socket, or another negative errno for
     *          a connection that ended. The port closes the seat on either.
     */
    virtual int send(uint32_t seat, std::span<const uint8_t> packet, int descriptor) = 0;

    /**
     * @brief   End a connection the port drops; its consumer reads the end.
     * @details The port drops a seat it refused, one that sent a record it
     *          cannot take, and one a send failed on, and hears nothing more
     *          of that connection. A connection whose end the port heard
     *          (`FramesPort::ended`) is the wire's to close: the port does
     *          not call this for it.
     * @param   seat  The seat's connection.
     */
    virtual void close(uint32_t seat) = 0;
};

} // namespace nxs::owner
