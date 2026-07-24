"""Notification dispatcher — the single governed chokepoint for all producers."""

import asyncio
import logging
import time

from src.api.events import EventBus
from src.notifications.channels import external, in_app, macos
from src.notifications.repository import NotificationRepository
from src.utils.config import NotificationsConfig

logger = logging.getLogger("contextrecall.notifications.dispatcher")

_PRIORITY_ORDER = {"low": 0, "normal": 1, "high": 2}


def _start_of_day(now: float) -> float:
    """Return the local-midnight epoch for the day containing ``now``."""
    lt = time.localtime(now)
    midnight = time.struct_time(
        (lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, lt.tm_wday, lt.tm_yday, lt.tm_isdst)
    )
    return time.mktime(midnight)


class NotificationDispatcher:
    """Fan-out delivery behind a fixed gate pipeline: mute -> dedup -> rate limit
    -> priority/quiet-hours routing -> email cap -> gather delivery -> single persist."""

    def __init__(
        self,
        config: NotificationsConfig,
        repo: NotificationRepository,
        event_bus: EventBus | None = None,
    ) -> None:
        self._config = config
        self._repo = repo
        self._event_bus = event_bus

    async def notify(
        self,
        *,
        type: str,
        title: str,
        body: str,
        priority: str = "normal",
        reference_type: str | None = None,
        reference_id: str | None = None,
        dedup_key: str | None = None,
        group_key: str | None = None,
        now: float | None = None,
    ) -> str | None:
        # 1. clock
        if now is None:
            now = time.time()

        # 2. master + per-type mute
        if not self._config.enabled or type in self._config.muted_types:
            return None

        # 3. dedup key (stable per type+reference+day-bucket)
        if dedup_key is None:
            dedup_key = f"{type}:{reference_id}:{int(now // 86400)}"

        # Dedup gate BEFORE any channel delivery: a row with this key already
        # exists (e.g. a reprocess re-emitting pipeline.complete), so short-circuit
        # so we never re-banner / re-POST a webhook / re-email. create()'s
        # ON CONFLICT below remains the atomic backstop for a rare concurrent claim.
        if await self._repo.exists_by_dedup_key(dedup_key):
            return None

        # 4. rate limit (per-type override, else global)
        cap = self._config.per_type_max_per_hour.get(type, self._config.max_per_hour)
        if await self._repo.count_recent(type, now - 3600) >= cap:
            logger.info("Rate limit hit for type=%s (cap=%d); dropping notification", type, cap)
            return None

        # 5. priority -> channel routing (quiet hours applied to macOS)
        channels = self._resolve_channels(priority, now)

        # 6. email per-day cap
        if "email" in channels and (
            await self._repo.count_channel_since("email", _start_of_day(now))
            >= self._config.email.max_per_day
        ):
            channels.remove("email")

        # 7. in-app fallback
        if not channels:
            channels = ["in_app"] if self._config.in_app else []
            if not channels:
                return None

        # 8. deliver concurrently, collect successes
        results = await asyncio.gather(
            *(self._send_channel(c, type, title, body, reference_id, dedup_key) for c in channels),
            return_exceptions=True,
        )
        delivered = [c for c, ok in zip(channels, results) if ok is True]

        # 9. single persistent row
        status = "unread" if delivered else "failed"
        return await self._repo.create(
            type=type,
            title=title,
            body=body,
            priority=priority,
            channels=delivered or channels,
            status=status,
            reference_type=reference_type,
            reference_id=reference_id,
            dedup_key=dedup_key,
            group_key=group_key,
        )

    # --- helpers ---------------------------------------------------------------
    def _resolve_channels(self, priority: str, now: float) -> list[str]:
        channels: list[str] = []
        if self._config.in_app:
            channels.append("in_app")
        if self._config.macos and self._priority_ge(priority, self._config.macos_min_priority):
            overrides_quiet = self._priority_ge(
                priority, self._config.quiet_hours_override_priority
            )
            if overrides_quiet or not self._in_quiet_hours(now):
                channels.append("macos")
        if self._config.webhook.enabled and self._priority_ge(
            priority, self._config.external_min_priority
        ):
            channels.append("webhook")
        if self._config.email.enabled and self._priority_ge(
            priority, self._config.external_min_priority
        ):
            channels.append("email")
        return channels

    @staticmethod
    def _priority_ge(a: str, b: str) -> bool:
        return _PRIORITY_ORDER.get(a, 1) >= _PRIORITY_ORDER.get(b, 1)

    def _in_quiet_hours(self, now: float) -> bool:
        if not self._config.quiet_hours_enabled:
            return False
        start = self._parse_hhmm(self._config.quiet_start)
        end = self._parse_hhmm(self._config.quiet_end)
        lt = time.localtime(now)
        cur = lt.tm_hour * 60 + lt.tm_min
        if start <= end:
            return start <= cur < end
        # window wraps past midnight (e.g. 22:00 -> 08:00)
        return cur >= start or cur < end

    @staticmethod
    def _parse_hhmm(value: str) -> int:
        try:
            hh, mm = value.split(":")
            return int(hh) * 60 + int(mm)
        except (ValueError, AttributeError):
            return 0

    async def _send_channel(
        self,
        channel: str,
        type: str,
        title: str,
        body: str,
        reference_id: str | None,
        dedup_key: str | None = None,
    ) -> bool:
        """Dispatch to a single channel. Returns True only on real success."""
        try:
            if channel == "in_app":
                if self._event_bus is not None:
                    await in_app.send(self._event_bus, title, body, type, reference_id, dedup_key)
                    return True
                logger.warning("in_app channel requested but no EventBus available")
                return False
            if channel == "macos":
                return await macos.send(title, body, sound=self._config.macos_sound)
            if channel == "webhook":
                return await external.send_webhook(self._config.webhook, title, body, type)
            if channel == "email":
                return await external.send_email(self._config.email, title, body)
            logger.warning("Unknown notification channel: %s", channel)
            return False
        except Exception:
            logger.exception("Failed to send via channel %s", channel)
            return False
