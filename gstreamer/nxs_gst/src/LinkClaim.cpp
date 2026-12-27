// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "LinkClaim.h"

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <mutex>

namespace nxs_gst {

namespace {

/// The links one process claims at once.
constexpr size_t CLAIMS = 16;

/// One link's claim and the sessions that hold it.
struct Held {
    char name[2 * NXS_NAME_LEN];
    int fd;
    uint32_t users;
};

std::mutex g_lock;
Held g_held[CLAIMS]{};

void name_of(const char *const port, const char *const link, char (&name)[2 * NXS_NAME_LEN]) {
    snprintf(name, sizeof(name), "%s-%s", port, link);
}

/// The link's held claim, or for `nullptr` a free entry; `nullptr` where none is.
Held *find(const char *const name) {
    for (Held &held: g_held) {
        if (name == nullptr ? held.users == 0 : held.users > 0 && strcmp(held.name, name) == 0) {
            return &held;
        }
    }

    return nullptr;
}

/// The table held across a fork, so the child finds it whole.
void before_fork() {
    g_lock.lock();
}

void after_fork_in_parent() {
    g_lock.unlock();
}

/// A child that does not exec shares each claim's open file: it drops its copies, so the parent's release frees.
void after_fork_in_child() {
    for (Held &held: g_held) {
        if (held.users > 0) {
            (void) nxs_claim_release(held.fd);
        }
        held = Held{};
    }
    g_lock.unlock();
}

} // namespace

int take_link_claim(const char *const port, const char *const link, char (&holder)[NXS_CLAIM_LINE_LEN]) {
    static const int forks = pthread_atfork(before_fork, after_fork_in_parent, after_fork_in_child);
    if (forks != 0) {
        return -forks;
    }
    char name[2 * NXS_NAME_LEN]{};
    name_of(port, link, name);
    const std::lock_guard<std::mutex> lock(g_lock);
    if (Held *const held = find(name); held != nullptr) {
        held->users++;
        return 0;
    }
    Held *const free = find(nullptr);
    if (free == nullptr) {
        return -ENOSPC;
    }
    char line[NXS_CLAIM_LINE_LEN]{};
    snprintf(line, sizeof(line), "nxssrc (pid %d)", static_cast<int>(getpid()));
    const int fd = nxs_claim_take(name, line, holder, sizeof(holder));
    if (fd < 0) {
        return fd;
    }
    memcpy(free->name, name, sizeof(name));
    free->fd = fd;
    free->users = 1;

    return 0;
}

int release_link_claim(const char *const port, const char *const link) {
    char name[2 * NXS_NAME_LEN]{};
    name_of(port, link, name);
    const std::lock_guard<std::mutex> lock(g_lock);
    Held *const held = find(name);
    if (held == nullptr) {
        return -ENOENT;
    }
    if (--held->users > 0) {
        return 0;
    }

    return nxs_claim_release(held->fd);
}

} // namespace nxs_gst
