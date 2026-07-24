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

    async def list_notifications(
        self,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
    ) -> list[dict]:
        """Query notifications with optional status filter, ordered by created_at DESC."""
        if status is not None:
            cursor = await self._db.conn.execute(
                """
                SELECT id, type, reference_id, channel, title, body, status,
                       scheduled_at, sent_at, created_at
                FROM notifications
                WHERE status = ?
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (status, limit, offset),
            )
        else:
            cursor = await self._db.conn.execute(
                """
                SELECT id, type, reference_id, channel, title, body, status,
                       scheduled_at, sent_at, created_at
                FROM notifications
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            )
        rows = await cursor.fetchall()
        return [
            {
                "id": r["id"],
                "type": r["type"],
                "reference_id": r["reference_id"],
                "channel": r["channel"],
                "title": r["title"],
                "body": r["body"],
                "status": r["status"],
                "scheduled_at": r["scheduled_at"],
                "sent_at": r["sent_at"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    async def count_unread(self) -> int:
        """Count notifications with status='sent' (i.e. not yet dismissed)."""
        cursor = await self._db.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE status = 'sent'"
        )
        row = await cursor.fetchone()
        return row[0]

    async def dismiss(self, notif_id: str, status: str = "dismissed") -> None:
        """Update a notification's status."""
        await self._db.conn.execute(
            "UPDATE notifications SET status = ? WHERE id = ?",
            (status, notif_id),
        )
        await self._db.conn.commit()

    async def dismiss_all(self, *, type: str | None = None) -> int:
        """Bulk-dismiss the unread backlog (v24 status='sent'); return rows updated.

        Optionally scoped to a single notification type. Used by the Phase 0
        one-time purge and the /clear-all endpoint. v24-compatible: it flips the
        legacy 'sent' status to 'dismissed' and leaves 'dismissed'/'failed' as-is.
        """
        if type is not None:
            cursor = await self._db.conn.execute(
                "UPDATE notifications SET status = 'dismissed' WHERE status = 'sent' AND type = ?",
                (type,),
            )
        else:
            cursor = await self._db.conn.execute(
                "UPDATE notifications SET status = 'dismissed' WHERE status = 'sent'"
            )
        await self._db.conn.commit()
        return cursor.rowcount
