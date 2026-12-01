// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "frames_port/OwnerSocket.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#if defined(__linux__)
#include <sys/eventfd.h>
#endif

#include <redbrain/nxs/FramesRecords.h>

namespace nxs::owner {

namespace {

#if defined(__linux__)
constexpr bool HAS_PORT_SOCKET = true;
#else
constexpr bool HAS_PORT_SOCKET = false;
#endif

/// The port thread's wake: an event counter, closed on exec.
int open_wake() {
#if defined(__linux__)
    const int fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);

    return fd >= 0 ? fd : -errno;
#else
    return -ENOTSUP;
#endif
}

/// Wake the port thread. A counter at its limit refuses the write, and the thread wakes all the same.
void signal_wake(const int wake) {
    const uint64_t one = 1;
    if (wake < 0 || write(wake, &one, sizeof(one)) == static_cast<ssize_t>(sizeof(one))) {
        return;
    }
}

/// Reset the wake. A counter at zero refuses the read, and nothing is lost.
void drain_wake(const int wake) {
    uint64_t count = 0;
    if (read(wake, &count, sizeof(count)) == static_cast<ssize_t>(sizeof(count))) {
        return;
    }
}

/// One waiting connection, closed on exec and never blocking; a negative errno where none was taken.
int accept_connection(const int listener) {
#if defined(__linux__)
    const int socket = accept4(listener, nullptr, nullptr, SOCK_CLOEXEC | SOCK_NONBLOCK);

    return socket >= 0 ? socket : -errno;
#else
    static_cast<void>(listener);

    return -ENOTSUP;
#endif
}

/// The consumer's process as the kernel vouches for it, and its program's name; zero where it reads none.
SeatPeer peer_of(const int socket) {
    SeatPeer peer{};
#if defined(__linux__)
    ucred cred{};
    socklen_t size = sizeof(cred);
    if (getsockopt(socket, SOL_SOCKET, SO_PEERCRED, &cred, &size) != 0) {
        return peer;
    }
    peer.pid = cred.pid;
    char path[64]{};
    snprintf(path, sizeof(path), "/proc/%ld/comm", static_cast<long>(cred.pid));
    const int comm = open(path, O_RDONLY | O_CLOEXEC);
    if (comm < 0) {
        return peer;
    }
    const ssize_t got = read(comm, peer.program, sizeof(peer.program) - 1);
    ::close(comm);
    peer.program[got > 0 ? got : 0] = '\0';
    if (char *const newline = strchr(peer.program, '\n'); newline != nullptr) {
        *newline = '\0';
    }
#else
    static_cast<void>(socket);
#endif

    return peer;
}

/// One packet with a descriptor beside it or none; it never waits and never raises a signal.
int send_packet(const int socket, const std::span<const uint8_t> packet, const int descriptor) {
#if defined(__linux__)
    iovec io{.iov_base = const_cast<uint8_t *>(packet.data()), .iov_len = packet.size()};
    alignas(cmsghdr) uint8_t control[CMSG_SPACE(sizeof(int))]{};
    msghdr msg{};
    msg.msg_iov = &io;
    msg.msg_iovlen = 1;
    if (descriptor >= 0) {
        msg.msg_control = control;
        msg.msg_controllen = sizeof(control);
        cmsghdr *const head = CMSG_FIRSTHDR(&msg);
        head->cmsg_level = SOL_SOCKET;
        head->cmsg_type = SCM_RIGHTS;
        head->cmsg_len = CMSG_LEN(sizeof(int));
        memcpy(CMSG_DATA(head), &descriptor, sizeof(int));
    }
    const ssize_t sent = sendmsg(socket, &msg, MSG_DONTWAIT | MSG_NOSIGNAL);
    if (sent == static_cast<ssize_t>(packet.size())) {
        return 0;
    }
    if (sent >= 0) {
        return -EIO;
    }
    if (errno == EWOULDBLOCK) {
        return -EAGAIN;
    }

    return errno == ECONNRESET || errno == ENOTCONN ? -EPIPE : -errno;
#else
    static_cast<void>(socket);
    static_cast<void>(packet);
    static_cast<void>(descriptor);

    return -ENOTSUP;
#endif
}

} // namespace

OwnerSocket::OwnerSocket(const int listener) : _listener(listener) {
}

OwnerSocket::~OwnerSocket() {
    stop();
}

int OwnerSocket::start(FramesPort &port) {
    const std::lock_guard hold(_mutex);
    if (_thread.joinable() || _stopping) {
        return -EALREADY;
    }
    const int wake = open_wake();
    if (wake < 0) {
        return wake;
    }
    _wake = wake;
    _thread = std::thread([this, &port] { run(port); });

    return 0;
}

void OwnerSocket::stop() {
    {
        const std::lock_guard hold(_mutex);
        _stopping = true;
    }
    signal_wake(_wake);
    if (_thread.joinable()) {
        _thread.join();
    }
    const std::lock_guard hold(_mutex);
    for (Connection &connection: _connections) {
        release(connection);
    }
    if (_wake >= 0) {
        ::close(_wake);
        _wake = -1;
    }
}

int OwnerSocket::send(const uint32_t seat, const std::span<const uint8_t> packet, const int descriptor) {
    if constexpr (!HAS_PORT_SOCKET) {
        return -ENOTSUP;
    }
    const std::lock_guard hold(_mutex);
    const Connection *const connection = find(seat);
    if (connection == nullptr || connection->closing) {
        return -EPIPE;
    }

    return send_packet(connection->socket, packet, descriptor);
}

void OwnerSocket::close(const uint32_t seat) {
    const std::lock_guard hold(_mutex);
    Connection *const connection = find(seat);
    if (connection == nullptr || connection->closing) {
        return;
    }
    // The consumer reads the end after the packets already sent. The port thread then reads the
    // socket's end, or the consumer's where it ended first, and closes the socket.
    connection->closing = true;
    if (shutdown(connection->socket, SHUT_RDWR) != 0) {
        signal_wake(_wake);
    }
}

std::string OwnerSocket::path() const {
    sockaddr_un addr{};
    socklen_t size = sizeof(addr);
    if (getsockname(_listener, reinterpret_cast<sockaddr *>(&addr), &size) != 0 || addr.sun_family != AF_UNIX
        || addr.sun_path[0] == '\0') {
        return {};
    }

    return {addr.sun_path, strnlen(addr.sun_path, sizeof(addr.sun_path))};
}

void OwnerSocket::run(FramesPort &port) {
    pollfd ready[CONNECTIONS + 2]{};
    uint32_t seats[CONNECTIONS + 2]{};
    while (true) {
        nfds_t count = 0;
        bool room = false;
        {
            const std::lock_guard hold(_mutex);
            if (_stopping) {
                return;
            }
            ready[count++] = {.fd = _wake, .events = POLLIN, .revents = 0};
            for (const Connection &connection: _connections) {
                if (connection.socket < 0) {
                    room = true;
                    continue;
                }
                seats[count] = connection.seat;
                ready[count++] = {.fd = connection.socket, .events = POLLIN, .revents = 0};
            }
            room = room && !_accept_paused;
        }
        // With every entry taken, the next connections wait in the listener's queue.
        const nfds_t listener = count;
        if (room) {
            ready[count++] = {.fd = _listener, .events = POLLIN, .revents = 0};
        }
        if (poll(ready, count, -1) < 0) {
            if (errno == EINTR) {
                continue;
            }
            return;
        }
        if (ready[0].revents != 0) {
            drain_wake(_wake);
        }
        for (nfds_t i = 1; i < listener; i++) {
            if (ready[i].revents != 0) {
                read_one(port, seats[i]);
            }
        }
        if (room && ready[listener].revents != 0) {
            accept_one(port);
        }
    }
}

void OwnerSocket::accept_one(FramesPort &port) {
    const int socket = accept_connection(_listener);
    if (socket < 0) {
        // A process out of descriptors or memory would find the listener ready again at once.
        if (socket == -EMFILE || socket == -ENFILE || socket == -ENOBUFS || socket == -ENOMEM) {
            const std::lock_guard hold(_mutex);
            _accept_paused = true;
        }
        return;
    }
    const SeatPeer peer = peer_of(socket);
    uint32_t seat = 0;
    {
        const std::lock_guard hold(_mutex);
        Connection *entry = nullptr;
        for (Connection &connection: _connections) {
            if (connection.socket < 0) {
                entry = &connection;
                break;
            }
        }
        if (entry == nullptr) {
            ::close(socket);
            return;
        }
        seat = _next_seat++;
        *entry = {.socket = socket, .seat = seat, .closing = false};
    }
    port.opened(seat, peer);
}

void OwnerSocket::read_one(FramesPort &port, const uint32_t seat) {
    int socket = -1;
    {
        const std::lock_guard hold(_mutex);
        Connection *const connection = find(seat);
        if (connection == nullptr) {
            return;
        }
        if (connection->closing) {
            // The port closed this seat: its end is no news to the port.
            release(*connection);
            _accept_paused = false;
            return;
        }
        // Only this thread closes a seat's socket, so it stays open while it is read.
        socket = connection->socket;
    }
    uint8_t packet[::nxs::frames::PACKET_MAX];
    iovec io{.iov_base = packet, .iov_len = sizeof(packet)};
    msghdr msg{};
    msg.msg_iov = &io;
    msg.msg_iovlen = 1;
    const ssize_t got = recvmsg(socket, &msg, MSG_DONTWAIT);
    if (got < 0 && (errno == EAGAIN || errno == EINTR)) {
        return;
    }
    if (got > 0 && (msg.msg_flags & MSG_TRUNC) == 0) {
        port.received(seat, std::span<const uint8_t>(packet, static_cast<size_t>(got)));
        return;
    }
    // The connection's end, its error, or a packet past the largest record: the seat ends.
    {
        const std::lock_guard hold(_mutex);
        Connection *const connection = find(seat);
        if (connection == nullptr) {
            return;
        }
        const bool closing = connection->closing;
        release(*connection);
        _accept_paused = false;
        if (closing) {
            return;
        }
    }
    port.ended(seat);
}

OwnerSocket::Connection *OwnerSocket::find(const uint32_t seat) {
    for (Connection &connection: _connections) {
        if (connection.socket >= 0 && connection.seat == seat) {
            return &connection;
        }
    }

    return nullptr;
}

void OwnerSocket::release(Connection &connection) {
    if (connection.socket >= 0) {
        ::close(connection.socket);
    }
    connection = {};
}

} // namespace nxs::owner
