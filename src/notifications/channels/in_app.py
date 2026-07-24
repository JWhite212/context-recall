"""In-app notification via WebSocket event bus."""

import logging

from src.api.events import EventBus

logger = logging.getLogger("contextrecall.notifications.in_app")


async def send(
    event_bus: EventBus,
    title: str,
    body: str,
    type: str,
    reference_id: str | None,
    dedup_key: str | None = None,
) -> None:
    event_bus.emit(
        {
            "type": "notification",
            "notification_type": type,
            "title": title,
            "body": body,
            "reference_id": reference_id,
            "dedup_key": dedup_key,
        }
    )
    logger.debug("In-app notification sent: %s", title)
