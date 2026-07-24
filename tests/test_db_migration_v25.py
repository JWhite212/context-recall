"""Forward-migration test for schema v25 (notifications redesign)."""

import aiosqlite
import pytest

from src.db.database import Database

# The v24-era notifications table (pre-redesign shape).
_V24_NOTIFICATIONS_SQL = """
CREATE TABLE notifications (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    reference_id TEXT,
    channel TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    scheduled_at REAL,
    sent_at REAL,
    created_at REAL NOT NULL
);
"""

# Minimal v24 action_items (includes due_date/status so the idempotent
# idx_action_items_due_status index build is a clean no-op).
_V24_ACTION_ITEMS_SQL = """
CREATE TABLE action_items (
    id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    due_date TEXT,
    reminder_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""


async def _make_v24_db(path):
    conn = await aiosqlite.connect(str(path))
    await conn.executescript(_V24_NOTIFICATIONS_SQL)
    await conn.executescript(_V24_ACTION_ITEMS_SQL)
    # A delivered ('sent') row that must backfill to 'unread', and a
    # 'dismissed' row that must be left untouched.
    await conn.execute(
        "INSERT INTO notifications (id, type, channel, title, body, status, created_at) "
        "VALUES ('n1', 'reminder', 'in_app', 'Old', 'body', 'sent', 100.0)"
    )
    await conn.execute(
        "INSERT INTO notifications (id, type, channel, title, body, status, created_at) "
        "VALUES ('n2', 'reminder', 'macos', 'Old2', 'body', 'dismissed', 100.0)"
    )
    await conn.execute("PRAGMA user_version = 24")
    await conn.commit()
    await conn.close()


async def _columns(db, table):
    cur = await db.conn.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in await cur.fetchall()}


async def _indexes(db, table):
    cur = await db.conn.execute(f"PRAGMA index_list({table})")
    return {row[1] for row in await cur.fetchall()}


_NEW_NOTIF_COLS = (
    "read_at",
    "dedup_key",
    "group_key",
    "reference_type",
    "priority",
    "channels",
    "snoozed_until",
)


@pytest.mark.asyncio
async def test_v24_migrates_to_v25(tmp_path):
    path = tmp_path / "v24.db"
    await _make_v24_db(path)

    db = Database(db_path=path)
    await db.connect()
    try:
        cur = await db.conn.execute("PRAGMA user_version")
        assert (await cur.fetchone())[0] == 25

        cols = await _columns(db, "notifications")
        for c in _NEW_NOTIF_COLS:
            assert c in cols, f"missing notifications column {c}"

        idx = await _indexes(db, "notifications")
        assert "idx_notifications_created_at" in idx
        assert "idx_notifications_dedup" in idx

        assert "overdue_notified_at" in await _columns(db, "action_items")

        # Backfill: delivered 'sent' -> 'unread'; 'dismissed' preserved.
        cur = await db.conn.execute("SELECT status FROM notifications WHERE id='n1'")
        assert (await cur.fetchone())[0] == "unread"
        cur = await db.conn.execute("SELECT status FROM notifications WHERE id='n2'")
        assert (await cur.fetchone())[0] == "dismissed"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_fresh_db_has_v25_schema(db):
    cur = await db.conn.execute("PRAGMA user_version")
    assert (await cur.fetchone())[0] == 25

    cols = await _columns(db, "notifications")
    for c in _NEW_NOTIF_COLS:
        assert c in cols, f"missing notifications column {c}"

    idx = await _indexes(db, "notifications")
    assert "idx_notifications_created_at" in idx
    assert "idx_notifications_dedup" in idx

    assert "overdue_notified_at" in await _columns(db, "action_items")
