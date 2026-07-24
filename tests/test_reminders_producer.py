"""Producer tests: overdue notifies once per transition; reminders clear."""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.action_items.repository import ActionItemRepository
from src.api.server import ApiServer
from src.db.repository import MeetingRepository
from src.notifications.dispatcher import NotificationDispatcher
from src.utils.config import NotificationsConfig


def _cfg():
    # in_app on, macos off → no osascript ever runs in the suite.
    return SimpleNamespace(
        notifications=NotificationsConfig(enabled=True, in_app=True, macos=False)
    )


@pytest.mark.asyncio
async def test_overdue_notifies_once_across_two_sweeps(db, event_bus):
    server = ApiServer()
    server.db = db
    server.event_bus = event_bus
    ai_repo = ActionItemRepository(db)
    meeting_id = await MeetingRepository(db).create_meeting(started_at=time.time())
    item_id = await ai_repo.create(
        meeting_id=meeting_id, title="Ship release", due_date="2020-01-01", status="open"
    )

    with patch.object(NotificationDispatcher, "notify", new=AsyncMock(return_value="n1")) as notify:
        with patch("src.api.server.load_config", return_value=_cfg()):
            await server._check_reminders()
            await server._check_reminders()

    overdue_calls = [c for c in notify.await_args_list if c.kwargs.get("type") == "task_overdue"]
    assert len(overdue_calls) == 1  # once, not once-per-sweep
    assert overdue_calls[0].kwargs["priority"] == "low"
    assert overdue_calls[0].kwargs["reference_type"] == "action_item"
    assert overdue_calls[0].kwargs["reference_id"] == item_id
    row = await ai_repo.get(item_id)
    assert row["overdue_notified_at"] is not None


@pytest.mark.asyncio
async def test_reminder_fires_and_clears_reminder_at(db, event_bus):
    server = ApiServer()
    server.db = db
    server.event_bus = event_bus
    ai_repo = ActionItemRepository(db)
    meeting_id = await MeetingRepository(db).create_meeting(started_at=time.time())
    item_id = await ai_repo.create(
        meeting_id=meeting_id, title="Call client", reminder_at=time.time() - 60, status="open"
    )

    with patch.object(NotificationDispatcher, "notify", new=AsyncMock(return_value="n1")) as notify:
        with patch("src.api.server.load_config", return_value=_cfg()):
            await server._check_reminders()

    reminder_calls = [c for c in notify.await_args_list if c.kwargs.get("type") == "task_reminder"]
    assert len(reminder_calls) == 1
    assert reminder_calls[0].kwargs["priority"] == "low"
    row = await ai_repo.get(item_id)
    assert row["reminder_at"] is None  # cleared so the next sweep won't re-select it


@pytest.mark.asyncio
async def test_rate_capped_overdue_items_stay_eligible(db, event_bus):
    """Items dropped by the hourly rate cap must NOT be marked notified — they
    stay eligible so they drain on a later sweep instead of being silently lost."""
    server = ApiServer()
    server.db = db
    server.event_bus = event_bus
    ai_repo = ActionItemRepository(db)
    meeting_id = await MeetingRepository(db).create_meeting(started_at=time.time())
    item_ids = [
        await ai_repo.create(
            meeting_id=meeting_id, title=f"Overdue {i}", due_date="2020-01-01", status="open"
        )
        for i in range(8)
    ]

    # Real dispatcher (notify NOT mocked) so the rate-limit gate actually drops
    # the tail once the hourly cap is hit.
    cfg = SimpleNamespace(
        notifications=NotificationsConfig(enabled=True, in_app=True, macos=False, max_per_hour=5)
    )
    with patch("src.api.server.load_config", return_value=cfg):
        await server._check_reminders()

    marked = 0
    for iid in item_ids:
        row = await ai_repo.get(iid)
        if row["overdue_notified_at"] is not None:
            marked += 1
    # Exactly the cap were delivered+marked; the remaining 3 stay eligible (not lost).
    assert marked == 5
