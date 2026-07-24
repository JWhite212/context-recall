"""Daily digest: builds counts, emits one digest/day, disabled when off."""

import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.action_items.repository import ActionItemRepository
from src.api.server import ApiServer
from src.db.repository import MeetingRepository
from src.notifications.dispatcher import NotificationDispatcher
from src.utils.config import NotificationsConfig


class _RecordingScheduler:
    def __init__(self):
        self.registered = []

    def register(self, name, func, interval):
        self.registered.append((name, interval))


def _sched_config(task_digest="daily"):
    return SimpleNamespace(
        notifications=SimpleNamespace(
            enabled=True, task_digest=task_digest, overdue_recheck_minutes=360
        ),
        analytics=SimpleNamespace(refresh_interval_hours=6),
        series=SimpleNamespace(heuristic_enabled=False),
        calendar=SimpleNamespace(import_enabled=False, sync_interval_minutes=15),
        prep=SimpleNamespace(auto_generate=False, sweep_interval_minutes=15),
    )


@pytest.mark.asyncio
async def test_digest_notifies_with_counts(db, event_bus):
    server = ApiServer()
    server.db = db
    server.event_bus = event_bus
    ai_repo = ActionItemRepository(db)
    meeting_repo = MeetingRepository(db)
    meeting_id = await meeting_repo.create_meeting(started_at=1700000000)
    today = datetime.date.today().isoformat()
    await ai_repo.create(meeting_id=meeting_id, title="Due today", due_date=today, status="open")
    await ai_repo.create(meeting_id=meeting_id, title="Late", due_date="2020-01-01", status="open")

    cfg = SimpleNamespace(
        notifications=NotificationsConfig(
            enabled=True, in_app=True, macos=False, task_digest="daily"
        )
    )
    with patch.object(NotificationDispatcher, "notify", new=AsyncMock(return_value="n1")) as notify:
        with patch("src.api.server.load_config", return_value=cfg):
            await server._emit_daily_digest()

    notify.assert_awaited_once()
    kwargs = notify.await_args.kwargs
    assert kwargs["type"] == "digest"
    assert kwargs["dedup_key"] == f"digest:{today}"
    assert kwargs["priority"] == "low"
    assert "1 due today" in kwargs["body"]
    assert "1 overdue" in kwargs["body"]


@pytest.mark.asyncio
async def test_digest_disabled_when_off(db, event_bus):
    server = ApiServer()
    server.db = db
    server.event_bus = event_bus
    cfg = SimpleNamespace(notifications=NotificationsConfig(enabled=True, task_digest="off"))
    with patch.object(NotificationDispatcher, "notify", new=AsyncMock()) as notify:
        with patch("src.api.server.load_config", return_value=cfg):
            await server._emit_daily_digest()
    notify.assert_not_awaited()


def test_daily_digest_registered_when_enabled():
    server = ApiServer()
    server._scheduler = _RecordingScheduler()
    with patch("src.api.server.load_config", return_value=_sched_config("daily")):
        server._setup_scheduler_jobs()
    assert "daily_digest" in [n for n, _ in server._scheduler.registered]


def test_daily_digest_absent_when_off():
    server = ApiServer()
    server._scheduler = _RecordingScheduler()
    with patch("src.api.server.load_config", return_value=_sched_config("off")):
        server._setup_scheduler_jobs()
    assert "daily_digest" not in [n for n, _ in server._scheduler.registered]
