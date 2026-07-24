"""The API server converts terminal pipeline events into governed notifications."""

import pytest

from src.notifications.dispatcher import NotificationDispatcher
from src.notifications.repository import NotificationRepository
from src.utils.config import NotificationsConfig


class _Harness:
    """Minimal stand-in exposing the same dispatcher + subscriber method."""

    def __init__(self, dispatcher):
        self._dispatcher = dispatcher

    def _get_notification_dispatcher(self):
        return self._dispatcher

    # Import the real implementation so the test exercises production code.
    from src.api.server import ApiServer

    _on_pipeline_terminal_event = ApiServer._on_pipeline_terminal_event


@pytest.fixture
def harness(db):
    # macOS off so tests never shell out to osascript; in_app on so a row persists.
    cfg = NotificationsConfig(macos=False, in_app=True)
    disp = NotificationDispatcher(cfg, NotificationRepository(db))
    return _Harness(disp), NotificationRepository(db)


@pytest.mark.asyncio
async def test_pipeline_complete_emits_meeting_processed(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event(
        {"type": "pipeline.complete", "meeting_id": "m1", "title": "Standup"}
    )
    rows = await repo.list_notifications(limit=10)
    assert [r["type"] for r in rows] == ["meeting_processed"]
    assert rows[0]["reference_id"] == "m1"
    assert rows[0]["priority"] == "normal"


@pytest.mark.asyncio
async def test_pipeline_error_emits_meeting_failed_high(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event(
        {"type": "pipeline.error", "meeting_id": "m2", "stage": "transcribing", "error": "boom"}
    )
    rows = await repo.list_notifications(limit=10)
    assert rows[0]["type"] == "meeting_failed"
    assert rows[0]["priority"] == "high"
    assert rows[0]["reference_id"] == "m2"


@pytest.mark.asyncio
async def test_reprocess_does_not_double_notify(harness):
    h, repo = harness
    for _ in range(2):  # two pipeline.complete for the same meeting (e.g. reprocess)
        await h._on_pipeline_terminal_event(
            {"type": "pipeline.complete", "meeting_id": "m3", "title": "X"}
        )
    rows = await repo.list_notifications(limit=10)
    assert len(rows) == 1  # stable dedup key collapsed the second


@pytest.mark.asyncio
async def test_event_without_meeting_id_is_ignored(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event({"type": "pipeline.error", "stage": "capture"})
    assert await repo.list_notifications(limit=10) == []


@pytest.mark.asyncio
async def test_non_terminal_events_ignored(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event({"type": "pipeline.stage", "meeting_id": "m4"})
    assert await repo.list_notifications(limit=10) == []
