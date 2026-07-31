"""Detect a microphone input stream that has silently stopped delivering audio.

Reproduces a real failure (2026-07-27): the audio-routing rebuild that runs
at the start of every recording (tearing down and rebuilding a Multi-Output
Device for ``auto_route_system_audio``) can destabilise a USB headset whose
input and output share one physical engine. When two recordings start in
close succession — e.g. a short spurious detection immediately followed by
the real meeting — the shared engine sometimes fails to re-establish itself
and the mic's PortAudio callback silently stops firing: no exception, no
CallbackFlags status. The capture thread's polling loop then keeps running
for the rest of the meeting with a permanently dead mic while system audio
(a separate capture path) records fine.

The watchdog is a heartbeat monitor, not a level-threshold detector: the
capture thread calls ``heartbeat()`` every time the mic callback fires and
``is_stalled()`` from its own polling loop. A genuinely quiet mic (nobody
talking) still calls back on schedule with a near-zero sample and never
stalls; a dead engine stops calling back entirely, which is what stalls it.
Unlike an RMS threshold, this can't be confused by a stale-but-real last
reading — a stopped callback simply produces no new samples to observe.

Time is injected so the detector is pure-function testable; production
callers pass time.monotonic().
"""

from __future__ import annotations


class MicWatchdog:
    """Heartbeat-based stall detector with a bounded reconnect budget."""

    def __init__(
        self,
        *,
        stall_after_seconds: float = 3.0,
        max_reconnect_attempts: int = 5,
    ) -> None:
        self._stall_after_seconds = stall_after_seconds
        self._max_reconnect_attempts = max_reconnect_attempts
        self._last_heartbeat_at: float | None = None
        self._reconnect_attempts = 0

    def reset(self, now: float) -> None:
        """Start (or restart) monitoring — call when a stream opens successfully."""
        self._last_heartbeat_at = now
        self._reconnect_attempts = 0

    def heartbeat(self, now: float) -> None:
        """Record that the mic callback just fired."""
        self._last_heartbeat_at = now

    def is_stalled(self, now: float) -> bool:
        """True once no heartbeat has arrived for ``stall_after_seconds``.

        False before the first ``reset()`` — there is no stream to judge yet.
        """
        if self._last_heartbeat_at is None:
            return False
        return now - self._last_heartbeat_at >= self._stall_after_seconds

    @property
    def exhausted(self) -> bool:
        """True once reconnect attempts have hit the budget — stop retrying."""
        return self._reconnect_attempts >= self._max_reconnect_attempts

    def record_reconnect_attempt(self, now: float) -> None:
        """Call once per reconnect attempt, whether it succeeded or not.

        Restarts the heartbeat clock from ``now`` regardless of outcome, so
        a just-reopened stream isn't immediately judged stalled again before
        it has had a chance to deliver its first real callback — the caller
        only re-checks after another full ``stall_after_seconds`` window.
        """
        self._reconnect_attempts += 1
        self._last_heartbeat_at = now
