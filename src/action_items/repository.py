"""Data access for action items."""

import logging
import time
import uuid
from datetime import date

from src.db.database import Database

logger = logging.getLogger("contextrecall.action_items")

_VALID_STATUSES = frozenset({"open", "in_progress", "done", "cancelled"})
_VALID_PRIORITIES = frozenset({"low", "medium", "high", "urgent"})

# Columns that update() is allowed to write.
_MUTABLE_COLUMNS = frozenset(
    {
        "title",
        "description",
        "assignee",
        "status",
        "priority",
        "due_date",
        "reminder_at",
        "source",
        "extracted_text",
        "client_id",
        "project_id",
        "tag_source",
    }
)


class ActionItemRepository:
    """Async CRUD for the action_items table."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(
        self,
        meeting_id: str,
        title: str,
        description: str | None = None,
        assignee: str | None = None,
        status: str = "open",
        priority: str = "medium",
        due_date: str | None = None,
        reminder_at: float | None = None,
        source: str = "manual",
        extracted_text: str | None = None,
        client_id: str | None = None,
        project_id: str | None = None,
        tag_source: str = "inherited",
    ) -> str:
        """Insert a new action item and return its ID."""
        if status not in _VALID_STATUSES:
            raise ValueError(f"Invalid status: {status!r}")
        if priority not in _VALID_PRIORITIES:
            raise ValueError(f"Invalid priority: {priority!r}")

        item_id = str(uuid.uuid4())
        now = time.time()
        completed_at = now if status == "done" else None
        async with self._db.write_lock:
            await self._db.conn.execute(
                """
                INSERT INTO action_items
                    (id, meeting_id, title, description, assignee, status, priority,
                     due_date, reminder_at, source, extracted_text,
                     client_id, project_id, tag_source,
                     created_at, updated_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    meeting_id,
                    title,
                    description,
                    assignee,
                    status,
                    priority,
                    due_date,
                    reminder_at,
                    source,
                    extracted_text,
                    client_id,
                    project_id,
                    tag_source,
                    now,
                    now,
                    completed_at,
                ),
            )
            await self._db.conn.commit()
        logger.debug("Created action item %s for meeting %s", item_id, meeting_id)
        return item_id

    async def get(self, item_id: str) -> dict | None:
        """Fetch a single action item by ID."""
        cursor = await self._db.conn.execute("SELECT * FROM action_items WHERE id = ?", (item_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def update(self, item_id: str, **fields) -> None:
        """Update one or more fields on an action item.

        Automatically manages ``completed_at``:
        - Setting status to ``"done"`` sets ``completed_at`` to now.
        - Setting status to ``"open"`` or ``"in_progress"`` clears ``completed_at``.
        """
        if not fields:
            return

        invalid = set(fields) - _MUTABLE_COLUMNS
        if invalid:
            raise ValueError(f"Cannot update column(s): {invalid}")

        if "status" in fields:
            status = fields["status"]
            if status not in _VALID_STATUSES:
                raise ValueError(f"Invalid status: {status!r}")
            if status == "done":
                fields["completed_at"] = time.time()
            elif status in ("open", "in_progress"):
                fields["completed_at"] = None

        if "priority" in fields and fields["priority"] not in _VALID_PRIORITIES:
            raise ValueError(f"Invalid priority: {fields['priority']!r}")

        fields["updated_at"] = time.time()
        pairs = list(fields.items())
        set_clause = ", ".join(f"{k} = ?" for k, _ in pairs)
        values = [v for _, v in pairs] + [item_id]

        async with self._db.write_lock:
            await self._db.conn.execute(
                f"UPDATE action_items SET {set_clause} WHERE id = ?",
                values,
            )
            await self._db.conn.commit()

    async def delete(self, item_id: str) -> None:
        """Delete an action item by ID."""
        async with self._db.write_lock:
            await self._db.conn.execute("DELETE FROM action_items WHERE id = ?", (item_id,))
            await self._db.conn.commit()

    async def delete_extracted_for_meeting(self, meeting_id: str) -> int:
        """Delete a meeting's LLM-extracted action items; keep manual ones.

        Reprocessing re-runs extraction against the fresh transcript, so
        the previous extraction round is replaced rather than duplicated.
        Rows the user has manually tagged (``tag_source='manual'``, set
        via a PATCH) are spared even though their ``source`` is still
        'extracted' — a reprocess must not clobber a user's manual
        client/project tag. Returns the number of rows deleted.
        """
        async with self._db.write_lock:
            cursor = await self._db.conn.execute(
                "DELETE FROM action_items "
                "WHERE meeting_id = ? AND source = 'extracted' "
                "AND (tag_source IS NULL OR tag_source != 'manual')",
                (meeting_id,),
            )
            await self._db.conn.commit()
            return cursor.rowcount

    async def list_items(
        self,
        status: str | None = None,
        assignee: str | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        client_id: str | None = None,
        project_id: str | None = None,
        priority: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """List action items with optional filters.

        Args:
            status: Filter by status (open, in_progress, done, cancelled).
            assignee: Filter by assignee name.
            due_before: Filter items due before this ISO date string.
            due_after: Filter items due after this ISO date string.
            client_id: Filter by client ID.
            project_id: Filter by project ID.
            priority: Filter by priority (low, medium, high, urgent).
            limit: Maximum number of results.
            offset: Number of results to skip.
        """
        conditions: list[str] = []
        params: list = []

        if status is not None:
            conditions.append("status = ?")
            params.append(status)
        if assignee is not None:
            conditions.append("assignee = ?")
            params.append(assignee)
        if due_before is not None:
            conditions.append("due_date < ?")
            params.append(due_before)
        if due_after is not None:
            conditions.append("due_date > ?")
            params.append(due_after)
        if client_id is not None:
            conditions.append("client_id = ?")
            params.append(client_id)
        if project_id is not None:
            conditions.append("project_id = ?")
            params.append(project_id)
        if priority is not None:
            conditions.append("priority = ?")
            params.append(priority)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.extend([limit, offset])

        cursor = await self._db.conn.execute(
            f"SELECT * FROM action_items {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params,
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def list_by_meeting(self, meeting_id: str) -> list[dict]:
        """List all action items for a specific meeting."""
        cursor = await self._db.conn.execute(
            "SELECT * FROM action_items WHERE meeting_id = ? ORDER BY created_at ASC",
            (meeting_id,),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def list_overdue(self, limit: int = 100) -> list[dict]:
        """List action items that are overdue (open/in_progress with due_date in the past)."""
        today = date.today().isoformat()
        cursor = await self._db.conn.execute(
            "SELECT * FROM action_items "
            "WHERE status IN ('open', 'in_progress') AND due_date < ? "
            "ORDER BY due_date ASC LIMIT ?",
            (today, limit),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def list_due_reminders(self, limit: int = 100) -> list[dict]:
        """List action items with reminders that are due now or in the past."""
        now = time.time()
        cursor = await self._db.conn.execute(
            "SELECT * FROM action_items "
            "WHERE status IN ('open', 'in_progress') AND reminder_at <= ? "
            "ORDER BY reminder_at ASC LIMIT ?",
            (now, limit),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def mark_overdue_notified(self, item_id: str, now: float) -> None:
        """Record that the one-time overdue notification for *item_id* has fired."""
        async with self._db.write_lock:
            await self._db.conn.execute(
                "UPDATE action_items SET overdue_notified_at = ? WHERE id = ?",
                (now, item_id),
            )
            await self._db.conn.commit()

    async def clear_reminder(self, item_id: str) -> None:
        """Clear a fired reminder so ``list_due_reminders`` stops re-selecting it."""
        async with self._db.write_lock:
            await self._db.conn.execute(
                "UPDATE action_items SET reminder_at = NULL WHERE id = ?",
                (item_id,),
            )
            await self._db.conn.commit()
