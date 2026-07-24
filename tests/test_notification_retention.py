"""Retention prune task + single reused dispatcher instance."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.api.server import ApiServer
from src.notifications.dispatcher import NotificationDispatcher
from src.notifications.repository import NotificationRepository
from src.utils.config import NotificationsConfig


@pytest.mark.asyncio
async def test_prune_task_calls_repo_with_configured_windows(db):
    server = ApiServer()
    server.db = db
    cfg = SimpleNamespace(
        notifications=NotificationsConfig(
            enabled=True, retention_days=30, dismissed_retention_days=7, max_rows=500
        )
    )
    with patch.object(NotificationRepository, "prune", new=AsyncMock(return_value=4)) as prune:
        with patch("src.api.server.load_config", return_value=cfg):
            await server._prune_notifications()

    prune.assert_awaited_once()
    kwargs = prune.await_args.kwargs
    assert kwargs["retention_days"] == 30
    assert kwargs["dismissed_retention_days"] == 7
    assert kwargs["max_rows"] == 500
    assert "now" in kwargs


@pytest.mark.asyncio
async def test_dispatcher_built_once_and_reused(db, event_bus):
    server = ApiServer()
    server.db = db
    server.event_bus = event_bus
    cfg = SimpleNamespace(notifications=NotificationsConfig(enabled=True, in_app=True, macos=False))
    with patch("src.api.server.load_config", return_value=cfg):
        d1 = server._get_notification_dispatcher()
        d2 = server._get_notification_dispatcher()
    assert isinstance(d1, NotificationDispatcher)
    assert d1 is d2
