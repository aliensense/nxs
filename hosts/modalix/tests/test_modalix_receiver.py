# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The fake shared receiver (`receiver.Receiver`) held to the counts the board read on the Modalix of
2026-11-20, kernel package 0004: the `data rate :` lines of its cold inits, the starts that faulted and the ones that
streamed. A kernel or NXS Hub change that moves one of these is read on the board again before this model moves."""

from __future__ import annotations

from hosts.modalix.tests.receiver import FAULTS, RULE_0005, STREAMS, Receiver

#: The starts of link A the board read after a pull of link B on a B-first boot.
LOOP_STARTS = 11


def _group(order) -> Receiver:
    """A fresh boot's receiver: the construction's delivery check of the pair, then the nodes' group start in
    `order`, the order their sessions opened."""
    receiver = Receiver()
    receiver.construct(["A", "B"])
    assert [receiver.start(link) for link in order] == [STREAMS, STREAMS]
    return receiver


def _pull(receiver: Receiver) -> None:
    """Link B pulled: its node ends, its stop ends link A's stream, and link A's node exits on it."""
    receiver.pull()
    assert receiver.stop("B") == ["A", "B"] and receiver.streaming == []
    receiver.stop("A")


def test_the_delivery_check_leaves_one_data_rate_line_and_the_group_start_none():
    """The check opens A, then B: one cold init. A group start in either order runs no cold init (the board's
    first `data rate :` line, none past it to the pull)."""
    # The depths are the model's own inferred rule, never read on the board; the one `data rate :` line is the board's.
    for order, depth in ((("B", "A"), 2), (("A", "B"), 3)):
        receiver = _group(order)
        assert receiver.data_rates == 1 and receiver.depth == depth


def test_a_pull_on_a_b_first_boot_makes_every_later_start_of_link_a_cold_and_faulted():
    """Eleven starts of link A after the pull, each with its `data rate :` line and each faulted, as D59's eleven."""
    receiver = _group(("B", "A"))
    _pull(receiver)
    outcomes = []
    for _ in range(LOOP_STARTS):
        outcomes.append(receiver.start("A"))
        receiver.stop("A")
    assert outcomes == [FAULTS] * LOOP_STARTS and receiver.data_rates == 1 + LOOP_STARTS


def test_a_pull_on_an_a_first_boot_restarts_link_a_warm_and_clean():
    """One restart of link A after the pull, with no `data rate :` line, streaming until the plug."""
    receiver = _group(("A", "B"))
    _pull(receiver)
    assert receiver.start("A") == STREAMS and receiver.data_rates == 1 and receiver.streaming == ["A"]


def test_a_lone_construction_streams_cold():
    """A port constructed on link A alone: its check and its node each a cold init, two `data rate :` lines, no
    fault (the lone boots); after D59's loop the same holds."""
    receiver = Receiver()
    receiver.construct(["A"])
    assert receiver.start("A") == STREAMS and receiver.data_rates == 2
    looped = _group(("B", "A"))
    _pull(looped)
    looped.start("A")
    looped.stop("A")
    looped.construct(["A"])
    assert looped.start("A") == STREAMS


def test_under_the_rule_that_counts_every_channel_link_bs_stop_leaves_link_a_streaming():
    receiver = Receiver(RULE_0005)
    receiver.construct(["A", "B"])
    receiver.start("B")
    receiver.start("A")
    receiver.pull()
    assert receiver.stop("B") == ["B"] and receiver.streaming == ["A"]
