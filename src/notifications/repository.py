"""Async CRUD for the notifications table."""

import json
import logging
import time
import uuid

from src.db.database import Database

logger = logging.getLogger("contextrecall.notifications.repo")


class NotificationRepository:
    """Data access layer for notification records."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(
        self,
        *,
        type: str,
        title: str,
        body: str,
        priority: str,
        channels: list[str],
        status: str = "unread",
        reference_type: str | None = None,
        reference_id: str | None = None,
        dedup_key: str | None = None,
        group_key: str | None = None,
    ) -> str | None:
        """Insert a single notification row (one per logical event).

        Channels are stored as a JSON array; the legacy NOT NULL ``channel``
        column keeps ``channels[0]`` (or ``in_app``) for back-compat. Dedup is
        atomic at the DB level via ``ON CONFLICT(dedup_key) DO NOTHING``.
        Returns the new id, or ``None`` when the insert was deduped.
        """
        notif_id = str(uuid.uuid4())
        now = time.time()
        sent_at = now if status != "failed" else None
        channel = channels[0] if channels else "in_app"
        cursor = await self._db.conn.execute(
            """
            INSERT INTO notifications
                (id, type, reference_type, reference_id, channel, channels,
                 title, body, priority, status, dedup_key, group_key,
                 sent_at, read_at, snoozed_until, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dedup_key) DO NOTHING
            """,
            (
                notif_id,
                type,
                reference_type,
                reference_id,
                channel,
                json.dumps(channels),
                title,
                body,
                priority,
                status,
                dedup_key,
                group_key,
                sent_at,
                None,
                None,
                now,
            ),
        )
        await self._db.conn.commit()
        if cursor.rowcount == 0:
            logger.debug("Notification deduped (dedup_key=%s)", dedup_key)
            return None
        logger.debug("Created notification %s (type=%s)", notif_id, type)
        return notif_id

    async def exists_by_dedup_key(self, dedup_key: str) -> bool:
        """True if a notification with this dedup_key already exists (any status)."""
        cursor = await self._db.conn.execute(
            "SELECT 1 FROM notifications WHERE dedup_key = ? LIMIT 1", (dedup_key,)
        )
        return await cursor.fetchone() is not None

    async def list_notifications(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        type: str | None = None,
        status: str | None = None,
        include_dismissed: bool = False,
    ) -> list[dict]:
        """List notifications newest-first. Hides dismissed unless asked.

        ``status`` filters to an exact status and takes precedence over
        ``include_dismissed`` (which only governs the default hide-dismissed
        behaviour when ``status`` is not given).
        """
        clauses: list[str] = []
        params: list = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        elif not include_dismissed:
            clauses.append("status != 'dismissed'")
        if type is not None:
            clauses.append("type = ?")
            params.append(type)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.extend([limit, offset])
        cursor = await self._db.conn.execute(
            f"""
            SELECT id, type, priority, reference_type, reference_id, channels,
                   group_key, title, body, status, read_at, snoozed_until,
                   created_at, sent_at
            FROM notifications
            {where}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params),
        )
        rows = await cursor.fetchall()
        return [
            {
                "id": r["id"],
                "type": r["type"],
                "priority": r["priority"],
                "reference_type": r["reference_type"],
                "reference_id": r["reference_id"],
                "channels": json.loads(r["channels"]) if r["channels"] else [],
                "group_key": r["group_key"],
                "title": r["title"],
                "body": r["body"],
                "status": r["status"],
                "read_at": r["read_at"],
                "snoozed_until": r["snoozed_until"],
                "created_at": r["created_at"],
                "sent_at": r["sent_at"],
            }
            for r in rows
        ]

    async def count_unread(self, now: float | None = None) -> int:
        """Count unread notifications that are not currently snoozed."""
        if now is None:
            now = time.time()
        cursor = await self._db.conn.execute(
            "SELECT COUNT(*) FROM notifications "
            "WHERE status = 'unread' AND (snoozed_until IS NULL OR snoozed_until <= ?)",
            (now,),
        )
        row = await cursor.fetchone()
        return row[0]

    async def mark_read(self, notif_id: str) -> None:
        """Flip a single unread notification to read (no-op if already read)."""
        await self._db.conn.execute(
            "UPDATE notifications SET status='read', read_at=? WHERE id=? AND status='unread'",
            (time.time(), notif_id),
        )
        await self._db.conn.commit()

    async def mark_all_read(self, *, type: str | None = None) -> int:
        """Mark all unread (optionally of one type) read; return rows affected."""
        now = time.time()
        if type is not None:
            cursor = await self._db.conn.execute(
                "UPDATE notifications SET status='read', read_at=? "
                "WHERE status='unread' AND type=?",
                (now, type),
            )
        else:
            cursor = await self._db.conn.execute(
                "UPDATE notifications SET status='read', read_at=? WHERE status='unread'",
                (now,),
            )
        await self._db.conn.commit()
        return cursor.rowcount

    async def dismiss(self, notif_id: str) -> None:
        """Dismiss a single notification (removes it from the default view)."""
        await self._db.conn.execute(
            "UPDATE notifications SET status='dismissed' WHERE id=?",
            (notif_id,),
        )
        await self._db.conn.commit()

    async def dismiss_all(self, *, type: str | None = None) -> int:
        """Dismiss all non-dismissed (optionally of one type); return rows affected.

        Also serves the Phase-0 one-time purge (call with no type).
        """
        if type is not None:
            cursor = await self._db.conn.execute(
                "UPDATE notifications SET status='dismissed' "
                "WHERE status != 'dismissed' AND type=?",
                (type,),
            )
        else:
            cursor = await self._db.conn.execute(
                "UPDATE notifications SET status='dismissed' WHERE status != 'dismissed'"
            )
        await self._db.conn.commit()
        return cursor.rowcount

    async def snooze(self, notif_id: str, until: float) -> None:
        """Snooze until ``until``; the row returns to unread and clears read_at."""
        await self._db.conn.execute(
            "UPDATE notifications SET snoozed_until=?, status='unread', read_at=NULL WHERE id=?",
            (until, notif_id),
        )
        await self._db.conn.commit()

    async def count_recent(self, type: str, since: float) -> int:
        """Count notifications of ``type`` created at/after ``since`` (rate limit)."""
        cursor = await self._db.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE type=? AND created_at>=?",
            (type, since),
        )
        row = await cursor.fetchone()
        return row[0]

    async def count_channel_since(self, channel: str, since: float) -> int:
        """Count non-failed notifications delivered on ``channel`` since ``since``.

        ``channels`` is a JSON array string; membership is matched by the
        quoted channel token so substrings ('app' vs 'in_app') never collide.
        """
        cursor = await self._db.conn.execute(
            "SELECT COUNT(*) FROM notifications "
            "WHERE created_at >= ? AND status != 'failed' "
            "AND channels LIKE '%\"' || ? || '\"%'",
            (since, channel),
        )
        row = await cursor.fetchone()
        return row[0]

    async def prune(
        self,
        *,
        now: float,
        retention_days: int,
        dismissed_retention_days: int,
        max_rows: int,
    ) -> int:
        """Three-pass retention prune; return the total rows deleted.

        1. dismissed rows older than ``dismissed_retention_days``,
        2. any row older than ``retention_days``,
        3. the oldest rows beyond a hard ``max_rows`` cap.
        """
        total = 0
        cursor = await self._db.conn.execute(
            "DELETE FROM notifications WHERE status='dismissed' AND created_at < ?",
            (now - dismissed_retention_days * 86400,),
        )
        total += cursor.rowcount
        cursor = await self._db.conn.execute(
            "DELETE FROM notifications WHERE created_at < ?",
            (now - retention_days * 86400,),
        )
        total += cursor.rowcount
        cursor = await self._db.conn.execute(
            "DELETE FROM notifications WHERE id IN ("
            "  SELECT id FROM notifications ORDER BY created_at DESC LIMIT -1 OFFSET ?"
            ")",
            (max_rows,),
        )
        total += cursor.rowcount
        await self._db.conn.commit()
        return total
