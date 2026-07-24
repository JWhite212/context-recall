"""Tests for bulk clear-all — repo method + endpoint (v24 schema)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import notifications as notifications_routes
from src.db.database import Database
from src.notifications.repository import NotificationRepository


@pytest.fixture
async def notifications_client(tmp_path):
    db = Database(db_path=tmp_path / "notifications_api.db")
    await db.connect()
    repo = NotificationRepository(db)
    notifications_routes.init(repo)

    app = FastAPI()
    app.include_router(notifications_routes.router)
    with TestClient(app) as client:
        yield client, repo
    await db.close()


@pytest.mark.asyncio
async def test_dismiss_all_dismisses_sent_backlog(notifications_client):
    _client, repo = notifications_client
    await repo.create(type="overdue", title="A", body="", channel="in_app", status="sent")
    await repo.create(type="overdue", title="B", body="", channel="macos", status="sent")
    await repo.create(type="reminder", title="C", body="", channel="in_app", status="sent")
    # Already-dismissed rows must not be counted or re-touched.
    await repo.create(type="overdue", title="D", body="", channel="in_app", status="dismissed")

    updated = await repo.dismiss_all()
    assert updated == 3
    assert await repo.count_unread() == 0


@pytest.mark.asyncio
async def test_dismiss_all_type_filter(notifications_client):
    _client, repo = notifications_client
    await repo.create(type="overdue", title="A", body="", channel="in_app", status="sent")
    await repo.create(type="reminder", title="B", body="", channel="in_app", status="sent")

    updated = await repo.dismiss_all(type="overdue")
    assert updated == 1
    remaining = await repo.list_notifications(limit=10, status="sent")
    assert len(remaining) == 1
    assert remaining[0]["type"] == "reminder"


@pytest.mark.asyncio
async def test_clear_all_endpoint_purges_backlog(notifications_client):
    client, repo = notifications_client
    await repo.create(type="overdue", title="A", body="", channel="in_app", status="sent")
    await repo.create(type="overdue", title="B", body="", channel="macos", status="sent")

    resp = client.post("/api/notifications/clear-all", json={})
    assert resp.status_code == 200
    assert resp.json() == {"updated": 2}
    assert await repo.count_unread() == 0


@pytest.mark.asyncio
async def test_clear_all_endpoint_type_filter(notifications_client):
    client, repo = notifications_client
    await repo.create(type="overdue", title="A", body="", channel="in_app", status="sent")
    await repo.create(type="reminder", title="B", body="", channel="in_app", status="sent")

    resp = client.post("/api/notifications/clear-all", json={"type": "overdue"})
    assert resp.status_code == 200
    assert resp.json() == {"updated": 1}
    assert await repo.count_unread() == 1
