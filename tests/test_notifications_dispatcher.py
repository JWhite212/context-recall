"""Gate-by-gate tests for the rewritten NotificationDispatcher (one test per gate)."""

import time

import pytest

from src.notifications.channels import external, macos
from src.notifications.dispatcher import NotificationDispatcher
from src.notifications.repository import NotificationRepository
from src.utils.config import (
    EmailChannelConfig,
    NotificationsConfig,
    WebhookChannelConfig,
)


def _local_epoch_at(hour: int, minute: int = 0) -> float:
    """Epoch for today at the given LOCAL wall-clock hour:minute (tz-independent)."""
    lt = list(time.localtime())
    lt[3] = hour
    lt[4] = minute
    lt[5] = 0
    return time.mktime(time.struct_time(tuple(lt)))


@pytest.fixture
async def notif_repo(db):
    return NotificationRepository(db)


def _make(config, notif_repo, event_bus):
    return NotificationDispatcher(config=config, repo=notif_repo, event_bus=event_bus)


@pytest.fixture(autouse=True)
def stub_channels(monkeypatch):
    """Record macOS/webhook/email sends instead of hitting osascript/SMTP/HTTP."""
    calls = {"macos": [], "webhook": [], "email": []}

    async def fake_macos(title, body, *, sound=False, subtitle=""):
        calls["macos"].append((title, body, sound))
        return True

    async def fake_webhook(config, title, body, type):
        calls["webhook"].append((title, body))
        return True

    async def fake_email(config, title, body):
        calls["email"].append((title, body))
        return True

    monkeypatch.setattr(macos, "send", fake_macos)
    monkeypatch.setattr(external, "send_webhook", fake_webhook)
    monkeypatch.setattr(external, "send_email", fake_email)
    return calls


# --- Gate 1: master off / muted ------------------------------------------------
@pytest.mark.asyncio
async def test_master_off_returns_none(notif_repo, event_bus):
    d = _make(NotificationsConfig(enabled=False), notif_repo, event_bus)
    assert await d.notify(type="meeting_processed", title="x", body="y", reference_id="m1") is None
    assert await notif_repo.count_unread() == 0


@pytest.mark.asyncio
async def test_muted_type_returns_none(notif_repo, event_bus):
    d = _make(NotificationsConfig(enabled=True, muted_types=["automation"]), notif_repo, event_bus)
    assert await d.notify(type="automation", title="x", body="y", reference_id="m1") is None
    assert await notif_repo.count_unread() == 0


# --- Gate 2: DB-level dedup ----------------------------------------------------
@pytest.mark.asyncio
async def test_dedup_returns_none_on_second(notif_repo, event_bus):
    d = _make(NotificationsConfig(enabled=True, in_app=True, macos=False), notif_repo, event_bus)
    first = await d.notify(type="meeting_processed", title="Done", body="ready", reference_id="m1")
    second = await d.notify(type="meeting_processed", title="Done", body="ready", reference_id="m1")
    assert first is not None
    assert second is None
    assert len(await notif_repo.list_notifications(limit=10)) == 1


# --- Gate 3: rate limit --------------------------------------------------------
@pytest.mark.asyncio
async def test_rate_limit_returns_none_past_cap(notif_repo, event_bus):
    config = NotificationsConfig(
        enabled=True,
        in_app=True,
        macos=False,
        per_type_max_per_hour={"meeting_processed": 1},
    )
    d = _make(config, notif_repo, event_bus)
    first = await d.notify(type="meeting_processed", title="a", body="b", reference_id="m1")
    second = await d.notify(type="meeting_processed", title="c", body="d", reference_id="m2")
    assert first is not None
    assert second is None
    assert len(await notif_repo.list_notifications(limit=10)) == 1


# --- Gate 4/5: priority + quiet-hours routing ----------------------------------
@pytest.mark.asyncio
async def test_low_priority_does_not_resolve_macos(notif_repo, event_bus, stub_channels):
    config = NotificationsConfig(
        enabled=True,
        in_app=True,
        macos=True,
        macos_min_priority="normal",
        quiet_hours_enabled=False,
    )
    d = _make(config, notif_repo, event_bus)
    await d.notify(
        type="task_overdue", title="Overdue", body="do it", priority="low", reference_id="a1"
    )
    assert stub_channels["macos"] == []
    items = await notif_repo.list_notifications(limit=10)
    assert items[0]["channels"] == ["in_app"]


@pytest.mark.asyncio
async def test_quiet_hours_suppresses_macos(notif_repo, event_bus, stub_channels):
    config = NotificationsConfig(
        enabled=True,
        in_app=True,
        macos=True,
        macos_min_priority="normal",
        quiet_hours_enabled=True,
        quiet_start="22:00",
        quiet_end="08:00",
    )
    d = _make(config, notif_repo, event_bus)
    # 23:00 local is inside a 22:00->08:00 (wrapping) quiet window.
    await d.notify(
        type="meeting_processed",
        title="Done",
        body="ready",
        priority="normal",
        reference_id="m1",
        now=_local_epoch_at(23, 0),
    )
    assert stub_channels["macos"] == []
    # ...but at noon (outside quiet hours) the banner resolves.
    await d.notify(
        type="meeting_processed",
        title="Done2",
        body="ready2",
        priority="normal",
        reference_id="m2",
        now=_local_epoch_at(12, 0),
    )
    assert len(stub_channels["macos"]) == 1


@pytest.mark.asyncio
async def test_high_priority_overrides_quiet_hours(db):
    # Quiet hours that cover the entire day so `now` is always inside them.
    cfg = NotificationsConfig(
        macos=True,
        macos_min_priority="low",
        quiet_hours_enabled=True,
        quiet_start="00:00",
        quiet_end="23:59",
        quiet_hours_override_priority="high",
    )
    disp = NotificationDispatcher(cfg, NotificationRepository(db))

    low = disp._resolve_channels("low", now=0.0)
    high = disp._resolve_channels("high", now=0.0)

    assert "macos" not in low  # suppressed in quiet hours
    assert "macos" in high  # high clears the override -> banner allowed


@pytest.mark.asyncio
async def test_high_priority_resolves_webhook_and_email(notif_repo, event_bus, stub_channels):
    config = NotificationsConfig(
        enabled=True,
        in_app=True,
        macos=False,
        webhook=WebhookChannelConfig(enabled=True, url="https://example.com/hook"),
        email=EmailChannelConfig(
            enabled=True, smtp_host="smtp.test", to_address="x@y.z", max_per_day=5
        ),
        external_min_priority="high",
        quiet_hours_enabled=False,
    )
    d = _make(config, notif_repo, event_bus)
    await d.notify(type="insight", title="Risk", body="flagged", priority="high", reference_id="i1")
    assert len(stub_channels["webhook"]) == 1
    assert len(stub_channels["email"]) == 1
    items = await notif_repo.list_notifications(limit=10)
    assert set(items[0]["channels"]) == {"in_app", "webhook", "email"}


# --- Gate 6: email per-day cap -------------------------------------------------
@pytest.mark.asyncio
async def test_email_cap_drops_email_past_max_per_day(notif_repo, event_bus, stub_channels):
    config = NotificationsConfig(
        enabled=True,
        in_app=True,
        macos=False,
        webhook=WebhookChannelConfig(enabled=False),
        email=EmailChannelConfig(
            enabled=True, smtp_host="smtp.test", to_address="x@y.z", max_per_day=1
        ),
        external_min_priority="high",
        quiet_hours_enabled=False,
    )
    d = _make(config, notif_repo, event_bus)
    first = await d.notify(type="insight", title="A", body="a", priority="high", reference_id="i1")
    second = await d.notify(type="insight", title="B", body="b", priority="high", reference_id="i2")
    assert first is not None
    assert second is not None
    assert len(stub_channels["email"]) == 1
    items = await notif_repo.list_notifications(limit=10)  # newest first
    assert "email" not in items[0]["channels"]
    assert "email" in items[1]["channels"]


# --- Fix 1: dedup gate BEFORE channel delivery ---------------------------------
@pytest.mark.asyncio
async def test_reprocess_does_not_redeliver_to_macos(notif_repo, event_bus, stub_channels):
    """A second notify() call carrying the same dedup_key (e.g. a reprocess
    re-emitting pipeline.complete/pipeline.error) must short-circuit BEFORE any
    channel delivery. The DB-level ON CONFLICT(dedup_key) alone only prevents a
    duplicate row -- it does not stop a duplicate macOS banner/webhook/email,
    because delivery currently happens before the row is created."""
    config = NotificationsConfig(enabled=True, in_app=True, macos=True, macos_min_priority="low")
    d = _make(config, notif_repo, event_bus)
    kwargs = dict(
        type="meeting_failed",
        title="Failed",
        body="boom",
        priority="high",
        reference_id="m1",
        dedup_key="meeting_failed:m1:reprocess",
    )
    first = await d.notify(**kwargs)
    second = await d.notify(**kwargs)
    assert first is not None
    assert second is None
    assert len(stub_channels["macos"]) == 1


# --- Fix 3: pin the server -> client in-app WS payload contract ----------------
@pytest.mark.asyncio
async def test_in_app_ws_payload_contract(notif_repo, event_bus):
    """Locks the exact shape of the in-app WS event the UI toast/badge/routing
    depend on: a stable ``dedup_key`` must ride along with the rest of the
    fields the frontend already keys off of."""
    captured: list[dict] = []
    event_bus.subscribe_sync(captured.append)

    config = NotificationsConfig(enabled=True, in_app=True, macos=False)
    d = _make(config, notif_repo, event_bus)
    notif_id = await d.notify(type="meeting_processed", title="T", body="B", reference_id="m1")

    assert notif_id is not None
    assert len(captured) == 1
    event = dict(captured[0])
    timestamp = event.pop("timestamp", None)
    assert timestamp is not None
    dedup_key = event.get("dedup_key")
    assert dedup_key is not None
    assert event == {
        "type": "notification",
        "notification_type": "meeting_processed",
        "title": "T",
        "body": "B",
        "reference_id": "m1",
        "dedup_key": dedup_key,
    }
