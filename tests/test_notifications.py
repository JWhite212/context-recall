"""Tests for the notification dispatcher and repository."""

import json
import time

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


@pytest.mark.asyncio
async def test_list_excludes_dismissed_by_default(notif_repo):
    keep = await notif_repo.create(
        type="insight", title="Keep", body="", priority="high", channels=["in_app"]
    )
    drop = await notif_repo.create(
        type="insight", title="Drop", body="", priority="high", channels=["in_app"]
    )
    await notif_repo.dismiss(drop)

    items = await notif_repo.list_notifications()
    ids = [i["id"] for i in items]
    assert keep in ids and drop not in ids
    assert items[0]["channels"] == ["in_app"]  # channels round-trips as a list

    with_dismissed = await notif_repo.list_notifications(include_dismissed=True)
    assert drop in [i["id"] for i in with_dismissed]


@pytest.mark.asyncio
async def test_list_type_filter(notif_repo):
    await notif_repo.create(
        type="meeting_processed", title="M", body="", priority="normal", channels=["in_app"]
    )
    await notif_repo.create(
        type="task_overdue", title="T", body="", priority="low", channels=["in_app"]
    )
    only = await notif_repo.list_notifications(type="task_overdue")
    assert len(only) == 1 and only[0]["type"] == "task_overdue"


@pytest.mark.asyncio
async def test_count_unread_ignores_read_and_snoozed(notif_repo):
    a = await notif_repo.create(
        type="insight", title="A", body="", priority="high", channels=["in_app"]
    )
    await notif_repo.create(
        type="insight", title="B", body="", priority="high", channels=["in_app"]
    )
    c = await notif_repo.create(
        type="insight", title="C", body="", priority="high", channels=["in_app"]
    )
    assert await notif_repo.count_unread() == 3
    await notif_repo.mark_read(a)
    await notif_repo.snooze(c, time.time() + 3600)  # snoozed into the future
    assert await notif_repo.count_unread() == 1  # only B counts


@pytest.mark.asyncio
async def test_mark_read_only_affects_unread(notif_repo):
    a = await notif_repo.create(
        type="insight", title="A", body="", priority="high", channels=["in_app"]
    )
    await notif_repo.mark_read(a)
    cur = await notif_repo._db.conn.execute(
        "SELECT status, read_at FROM notifications WHERE id=?", (a,)
    )
    row = await cur.fetchone()
    assert row["status"] == "read" and row["read_at"] is not None


@pytest.mark.asyncio
async def test_mark_all_read_with_and_without_type(notif_repo):
    await notif_repo.create(
        type="meeting_processed", title="M", body="", priority="normal", channels=["in_app"]
    )
    await notif_repo.create(
        type="task_overdue", title="T1", body="", priority="low", channels=["in_app"]
    )
    await notif_repo.create(
        type="task_overdue", title="T2", body="", priority="low", channels=["in_app"]
    )
    assert await notif_repo.mark_all_read(type="task_overdue") == 2
    assert await notif_repo.count_unread() == 1  # meeting_processed still unread
    assert await notif_repo.mark_all_read() == 1


@pytest.mark.asyncio
async def test_dismiss_all_is_idempotent(notif_repo):
    await notif_repo.create(
        type="insight", title="A", body="", priority="high", channels=["in_app"]
    )
    await notif_repo.create(
        type="insight", title="B", body="", priority="high", channels=["in_app"]
    )
    assert await notif_repo.dismiss_all() == 2
    assert await notif_repo.list_notifications() == []
    assert await notif_repo.dismiss_all() == 0  # nothing left to dismiss


@pytest.mark.asyncio
async def test_snooze_resets_to_unread(notif_repo):
    a = await notif_repo.create(
        type="insight", title="A", body="", priority="high", channels=["in_app"]
    )
    await notif_repo.mark_read(a)
    future = time.time() + 3600
    await notif_repo.snooze(a, future)
    cur = await notif_repo._db.conn.execute(
        "SELECT status, read_at, snoozed_until FROM notifications WHERE id=?", (a,)
    )
    row = await cur.fetchone()
    assert row["status"] == "unread"
    assert row["read_at"] is None
    assert abs(row["snoozed_until"] - future) < 1


async def _insert_notif(
    repo, *, nid, ntype="task_overdue", status="unread", channels='["in_app"]', created_at=0.0
):
    """Insert a row with a controlled created_at/status/channels (NULL dedup_key)."""
    await repo._db.conn.execute(
        "INSERT INTO notifications "
        "(id, type, channel, channels, title, body, priority, status, created_at) "
        "VALUES (?, ?, 'in_app', ?, 't', 'b', 'normal', ?, ?)",
        (nid, ntype, channels, status, created_at),
    )
    await repo._db.conn.commit()


@pytest.mark.asyncio
async def test_count_recent(notif_repo):
    now = 5_000_000_000.0
    await _insert_notif(notif_repo, nid="r1", ntype="task_overdue", created_at=now - 100)
    await _insert_notif(notif_repo, nid="r2", ntype="task_overdue", created_at=now - 5000)
    await _insert_notif(notif_repo, nid="r3", ntype="insight", created_at=now - 50)
    # Last hour, type task_overdue -> only r1 (r2 too old, r3 wrong type).
    assert await notif_repo.count_recent("task_overdue", now - 3600) == 1


@pytest.mark.asyncio
async def test_count_channel_since(notif_repo):
    now = 5_000_000_000.0
    await _insert_notif(notif_repo, nid="e1", channels='["email","in_app"]', created_at=now - 10)
    await _insert_notif(notif_repo, nid="e2", channels='["in_app"]', created_at=now - 10)
    await _insert_notif(
        notif_repo, nid="e3", channels='["email"]', status="failed", created_at=now - 10
    )
    # e1 counts; e2 has no email; e3 failed doesn't count.
    assert await notif_repo.count_channel_since("email", now - 3600) == 1
    # Substring must not false-match ("app" vs "in_app").
    assert await notif_repo.count_channel_since("app", now - 3600) == 0


@pytest.mark.asyncio
async def test_prune_dismissed_retention(notif_repo):
    now = 5_000_000_000.0
    await _insert_notif(notif_repo, nid="d_old", status="dismissed", created_at=now - 10 * 86400)
    await _insert_notif(notif_repo, nid="d_new", status="dismissed", created_at=now - 2 * 86400)
    deleted = await notif_repo.prune(
        now=now, retention_days=365, dismissed_retention_days=7, max_rows=500
    )
    assert deleted == 1
    cur = await notif_repo._db.conn.execute("SELECT id FROM notifications")
    assert {r[0] for r in await cur.fetchall()} == {"d_new"}


@pytest.mark.asyncio
async def test_prune_age_retention(notif_repo):
    now = 5_000_000_000.0
    await _insert_notif(notif_repo, nid="old", status="unread", created_at=now - 40 * 86400)
    await _insert_notif(notif_repo, nid="fresh", status="unread", created_at=now - 5 * 86400)
    deleted = await notif_repo.prune(
        now=now, retention_days=30, dismissed_retention_days=7, max_rows=500
    )
    assert deleted == 1
    cur = await notif_repo._db.conn.execute("SELECT id FROM notifications")
    assert {r[0] for r in await cur.fetchall()} == {"fresh"}


@pytest.mark.asyncio
async def test_prune_max_rows_cap(notif_repo):
    now = 5_000_000_000.0
    for i in range(5):  # m0 newest ... m4 oldest
        await _insert_notif(notif_repo, nid=f"m{i}", status="unread", created_at=now - i * 100)
    # All recent, none dismissed -> only the hard cap deletes.
    deleted = await notif_repo.prune(
        now=now, retention_days=365, dismissed_retention_days=365, max_rows=2
    )
    assert deleted == 3
    cur = await notif_repo._db.conn.execute("SELECT id FROM notifications ORDER BY created_at DESC")
    assert [r[0] for r in await cur.fetchall()] == ["m0", "m1"]  # two newest survive
