// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <mutex>
#include <string>
#include <thread>

#include "frames_port/FramesPort.h"

namespace nxs::owner {

/**
 * @brief   The owner's end of a link's frames socket, a local
 *          sequenced-packet socket: the listener a starter handed down, the
 *          port thread that accepts and reads each seat, and the sends.
 *
 * @details The port thread reads each consumer's process from the socket's
 *          credentials and tells the port of each connection, packet and
 *          end. It waits in `poll` with no timeout, so a consumer's death
 *          reaches the port as its socket's end. It reads with no control
 *          buffer, so a descriptor a consumer sends is never received, and
 *          a packet past `PACKET_MAX` ends its connection. A send never
 *          waits. Seats are numbered in the order the wire accepts them,
 *          from 0, and a number is never used twice. A seat the port closed
 *          ends after the packets already sent, and the port hears no end
 *          of it. The port thread calls the port holding no lock of the
 *          wire's. A host without the socket, the Mac among them, answers
 *          `-ENOTSUP`.
 */
class OwnerSocket final : public OwnerWireI {
public:
    /**
     * @brief   The wire over a listener.
     * @param   listener  The listening socket the starter passed, which the wire never closes.
     */
    explicit OwnerSocket(int listener);
    ~OwnerSocket() override;

    OwnerSocket(const OwnerSocket &) = delete;
    OwnerSocket &operator=(const OwnerSocket &) = delete;

    /**
     * @brief   Start the port thread.
     * @param   port  The port the thread tells; it outlives the wire's stop.
     * @return  0, `-ENOTSUP` on a host without the socket, `-EALREADY` for
     *          a wire that started before, or another negative errno.
     */
    int start(FramesPort &port);

    /// End the port thread and every seat's connection; a second call does nothing.
    void stop();

    int send(uint32_t seat, std::span<const uint8_t> packet, int descriptor) override;

    void close(uint32_t seat) override;

    /// The listener's path, which the port's served line names; empty where it reads none.
    [[nodiscard]] std::string path() const;

private:
    /// One accepted connection: its socket, its seat, and whether the port closed it.
    struct Connection {
        int socket{-1};
        uint32_t seat{0};
        bool closing{false};
    };

    /// The port thread: wait on the wake, the listener and every seat; act on what is ready.
    void run(FramesPort &port);

    /// Accept one waiting connection and tell the port of it.
    void accept_one(FramesPort &port);

    /**
     * @brief   Read one packet of a seat and tell the port of it, or of the connection's end.
     * @param   port  The port.
     * @param   seat  The seat the socket was ready for.
     */
    void read_one(FramesPort &port, uint32_t seat);

    /// The connection of a live seat, or nullptr. Under `_mutex`.
    Connection *find(uint32_t seat);

    /// Close a connection's socket and free its entry. Under `_mutex`.
    static void release(Connection &connection);

    /// Seats connected at once: the port's seats and the connections it is refusing.
    static constexpr uint32_t CONNECTIONS = 16;

    int _listener;
    /// The port thread's wake, an event counter; -1 while no thread runs.
    int _wake{-1};
    std::thread _thread;
    /// Guards the connections, the next seat and the stop; never held across a call into the port.
    std::mutex _mutex;
    Connection _connections[CONNECTIONS]{};
    uint32_t _next_seat{0};
    bool _stopping{false};
    /// The listener is left unwatched after an accept the process had no room for, until a seat ends.
    bool _accept_paused{false};
};

} // namespace nxs::owner
