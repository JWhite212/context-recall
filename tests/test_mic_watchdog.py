"""Tests for MicWatchdog.

Reproduces a real-world failure (2026-07-27): the audio-routing rebuild that
runs at the start of every recording can destabilise a USB headset whose
input and output share one physical engine. When two recordings start in
close succession, the shared engine sometimes fails to re-establish itself
and the mic's PortAudio callback silently stops firing — no exception, no
CallbackFlags status — leaving the mic dead for the rest of the meeting
while system audio keeps recording fine.

The watchdog is a heartbeat monitor, not a level-threshold detector: a
genuinely quiet mic (nobody talking) still calls back on schedule with a
near-zero sample, so it never stalls; a dead engine stops calling back
entirely, which is what stalls it.
"""

from src.mic_watchdog import MicWatchdog


def make_watchdog(**overrides) -> MicWatchdog:
    kwargs = {"stall_after_seconds": 3.0, "max_reconnect_attempts": 5}
    kwargs.update(overrides)
    return MicWatchdog(**kwargs)


def test_not_stalled_before_first_reset():
    """No stream has ever opened — nothing to judge yet."""
    watchdog = make_watchdog()
    assert watchdog.is_stalled(now=100.0) is False


def test_not_stalled_immediately_after_reset():
    watchdog = make_watchdog()
    watchdog.reset(now=0.0)
    assert watchdog.is_stalled(now=0.0) is False


def test_not_stalled_before_threshold_elapses():
    watchdog = make_watchdog(stall_after_seconds=3.0)
    watchdog.reset(now=0.0)
    assert watchdog.is_stalled(now=2.9) is False


def test_stalled_once_threshold_elapses_with_no_heartbeat():
    watchdog = make_watchdog(stall_after_seconds=3.0)
    watchdog.reset(now=0.0)
    assert watchdog.is_stalled(now=3.0) is True


def test_heartbeat_resets_the_stall_clock():
    """A callback firing on schedule must never be judged stalled, however
    long the recording runs — this is what keeps a genuinely quiet mic
    (nobody talking) from ever tripping the watchdog."""
    watchdog = make_watchdog(stall_after_seconds=3.0)
    watchdog.reset(now=0.0)
    for t in (1.0, 2.0, 3.0, 4.0, 100.0, 101.0):
        watchdog.heartbeat(now=t)
        assert watchdog.is_stalled(now=t + 2.9) is False


def test_stalled_after_heartbeats_stop_arriving():
    watchdog = make_watchdog(stall_after_seconds=3.0)
    watchdog.reset(now=0.0)
    watchdog.heartbeat(now=1.0)
    watchdog.heartbeat(now=2.0)
    # No more heartbeats after t=2.0.
    assert watchdog.is_stalled(now=4.9) is False
    assert watchdog.is_stalled(now=5.0) is True


def test_not_exhausted_before_any_attempts():
    watchdog = make_watchdog(max_reconnect_attempts=2)
    assert watchdog.exhausted is False


def test_record_reconnect_attempt_increments_toward_budget():
    watchdog = make_watchdog(max_reconnect_attempts=2)
    watchdog.reset(now=0.0)
    watchdog.record_reconnect_attempt(now=5.0)
    assert watchdog.exhausted is False
    watchdog.record_reconnect_attempt(now=6.0)
    assert watchdog.exhausted is True


def test_record_reconnect_attempt_restarts_the_stall_clock():
    """After an attempt (successful or not), the caller re-checks only after
    a fresh full stall window — otherwise a just-reopened stream would be
    judged stalled on the very next poll tick before it can deliver its
    first real callback."""
    watchdog = make_watchdog(stall_after_seconds=3.0)
    watchdog.reset(now=0.0)
    watchdog.record_reconnect_attempt(now=10.0)
    assert watchdog.is_stalled(now=10.5) is False
    assert watchdog.is_stalled(now=13.0) is True


def test_reset_clears_exhaustion_for_a_new_session():
    watchdog = make_watchdog(max_reconnect_attempts=1)
    watchdog.reset(now=0.0)
    watchdog.record_reconnect_attempt(now=1.0)
    assert watchdog.exhausted is True
    watchdog.reset(now=100.0)
    assert watchdog.exhausted is False
    assert watchdog.is_stalled(now=100.0) is False
