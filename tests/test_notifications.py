"""Tests for the notification dispatcher and repository."""

import json

import pytest

from src.db.database import Database
from src.notifications.repository import NotificationRepository


@pytest.fixture
async def notif_repo(db: Database):
    return NotificationRepository(db)


@pytest.mark.asyncio
async def test_create_returns_id_and_persists(notif_repo):
    nid = await notif_repo.create(
        type="meeting_processed",
        title="Notes ready",
        body="Your meeting is processed",
        priority="normal",
        channels=["in_app", "macos"],
        reference_type="meeting",
        reference_id="m-1",
        dedup_key="k-1",
    )
    assert nid is not None
    cur = await notif_repo._db.conn.execute(
        "SELECT channels, channel, priority, status, reference_type FROM notifications WHERE id=?",
        (nid,),
    )
    row = await cur.fetchone()
    assert json.loads(row["channels"]) == ["in_app", "macos"]
    assert row["channel"] == "in_app"  # legacy NOT NULL column = channels[0]
    assert row["priority"] == "normal"
    assert row["status"] == "unread"
    assert row["reference_type"] == "meeting"


@pytest.mark.asyncio
async def test_create_dedup_on_conflict(notif_repo):
    first = await notif_repo.create(
        type="task_overdue",
        title="Overdue",
        body="x",
        priority="low",
        channels=["in_app"],
        reference_id="item-1",
        dedup_key="dup-1",
    )
    second = await notif_repo.create(
        type="task_overdue",
        title="Overdue again",
        body="y",
        priority="low",
        channels=["in_app"],
        reference_id="item-1",
        dedup_key="dup-1",
    )
    assert first is not None
    assert second is None  # deduped -> rowcount 0
    cur = await notif_repo._db.conn.execute("SELECT COUNT(*) FROM notifications")
    assert (await cur.fetchone())[0] == 1  # no second row inserted


@pytest.mark.asyncio
async def test_create_null_dedup_keys_coexist(notif_repo):
    a = await notif_repo.create(
        type="digest", title="A", body="", priority="low", channels=["in_app"], dedup_key=None
    )
    b = await notif_repo.create(
        type="digest", title="B", body="", priority="low", channels=["in_app"], dedup_key=None
    )
    assert a is not None and b is not None and a != b
    cur = await notif_repo._db.conn.execute("SELECT COUNT(*) FROM notifications")
    assert (await cur.fetchone())[0] == 2  # NULL dedup_keys are distinct
