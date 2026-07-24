"""_extract_insights fires an opt-in summary notification."""

import asyncio
from unittest.mock import MagicMock

import pytest

from src.db.repository import MeetingRepository
from src.insights.repository import InsightRepository
from src.notifications.repository import NotificationRepository
from src.pipeline_runner import DbBridge, PipelineRunner
from src.utils.config import AppConfig


@pytest.fixture
def pipeline_runner_factory(db):
    """Build a PipelineRunner for insight-notification tests.

    No ``pipeline_runner_factory`` fixture exists elsewhere in the repo, so
    this mirrors the ``DbBridge``/``PipelineRunner`` construction used in
    ``tests/test_pipeline_runner.py`` (real transcriber/summariser default-
    construct cheaply; no diariser/writers needed since we call
    ``_extract_insights`` directly rather than ``run()``). Unlike those
    tests, this uses a *real* ``Database`` (the ``db`` fixture) rather than
    a ``MagicMock`` for ``DbBridge.database``, because ``_extract_insights``
    and ``_notification_dispatcher`` both build repositories directly on
    ``self._db.database`` and await them inline in the calling loop -- the
    ``repo``/``loop`` DbBridge args are never touched on this path, so a
    ``MagicMock`` repo and the current running loop suffice for those.
    """

    def _factory(*, notify_insights: bool) -> PipelineRunner:
        config = AppConfig()
        config.insights.enabled = True
        config.notifications.notify_insights = notify_insights
        bridge = DbBridge(MagicMock(), asyncio.get_event_loop(), database=db)
        return PipelineRunner(config, emit=lambda *a, **k: None, db=bridge)

    return _factory


async def _run(pipeline_runner_factory, db, monkeypatch, *, notify_insights, results):
    import src.insights.extractor as extractor_mod

    # insight_results.meeting_id has a FK to meetings.id -- need a real row.
    meeting_id = await MeetingRepository(db).create_meeting(started_at=1000.0, status="complete")

    # One enabled definition so the extractor path runs.
    repo = InsightRepository(db)
    definition_id = await repo.create(
        name="Decisions", prompt="p", output_mode="list", enabled=True
    )
    # replace_results_for_meeting requires definition_id/definition_name on
    # each row; fill those in here so callers can pass minimal result dicts
    # (mirroring the brief's {"content": ..., "speaker": ...} shape).
    filled_results = [
        {"definition_id": definition_id, "definition_name": "Decisions", **r} for r in results
    ]

    monkeypatch.setattr(
        extractor_mod.InsightExtractor,
        "extract",
        lambda self, transcript, definitions: filled_results,
    )
    runner = pipeline_runner_factory(notify_insights=notify_insights)
    await runner._extract_insights(meeting_id, transcript=object())
    rows = await NotificationRepository(db).list_notifications(limit=10)
    return meeting_id, rows


@pytest.mark.asyncio
async def test_insight_notification_fires_when_opted_in(pipeline_runner_factory, db, monkeypatch):
    meeting_id, rows = await _run(
        pipeline_runner_factory,
        db,
        monkeypatch,
        notify_insights=True,
        results=[{"content": "a", "speaker": None}],
    )
    assert [r["type"] for r in rows] == ["insight"]
    assert rows[0]["priority"] == "low"
    assert rows[0]["reference_id"] == meeting_id


@pytest.mark.asyncio
async def test_no_insight_notification_when_off(pipeline_runner_factory, db, monkeypatch):
    _meeting_id, rows = await _run(
        pipeline_runner_factory,
        db,
        monkeypatch,
        notify_insights=False,
        results=[{"content": "a", "speaker": None}],
    )
    assert rows == []


@pytest.mark.asyncio
async def test_no_insight_notification_when_no_results(pipeline_runner_factory, db, monkeypatch):
    _meeting_id, rows = await _run(
        pipeline_runner_factory,
        db,
        monkeypatch,
        notify_insights=True,
        results=[],
    )
    assert rows == []
