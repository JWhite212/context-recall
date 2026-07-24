"""API routes for notification management."""

import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.notifications.repository import NotificationRepository

router = APIRouter(prefix="/api/notifications", tags=["notifications"])
_repo: NotificationRepository | None = None


def init(repo: NotificationRepository) -> None:
    global _repo
    _repo = repo


def _get_repo() -> NotificationRepository:
    if _repo is None:
        raise HTTPException(status_code=503, detail="Service not initialized")
    return _repo


class BulkRequest(BaseModel):
    type: str | None = None


class NotificationActionRequest(BaseModel):
    action: str
    snooze_minutes: int | None = None


@router.get("")
async def list_notifications(
    limit: int = 50,
    offset: int = 0,
    type: str | None = None,
    status: str | None = None,
    include_dismissed: bool = False,
):
    items = await _get_repo().list_notifications(
        limit=limit,
        offset=offset,
        type=type,
        status=status,
        include_dismissed=include_dismissed,
    )
    return {"notifications": items}


@router.get("/unread-count")
async def unread_count():
    count = await _get_repo().count_unread()
    return {"count": count}


@router.post("/read-all")
async def read_all(body: BulkRequest):
    updated = await _get_repo().mark_all_read(type=body.type)
    return {"updated": updated}


@router.post("/clear-all")
async def clear_all(body: BulkRequest):
    updated = await _get_repo().dismiss_all(type=body.type)
    return {"updated": updated}


@router.patch("/{notif_id}")
async def update_notification(notif_id: str, body: NotificationActionRequest):
    repo = _get_repo()
    if body.action == "read":
        await repo.mark_read(notif_id)
        return {"status": "read"}
    if body.action == "dismiss":
        await repo.dismiss(notif_id)
        return {"status": "dismissed"}
    if body.action == "snooze":
        minutes = body.snooze_minutes if body.snooze_minutes is not None else 60
        until = time.time() + minutes * 60
        await repo.snooze(notif_id, until)
        return {"status": "unread", "snoozed_until": until}
    raise HTTPException(status_code=422, detail=f"Unknown action: {body.action}")
