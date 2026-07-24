"""Tests for src/api/routes/notifications.py — bulk actions, PATCH actions, list filters."""

import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import notifications as notif_routes
from src.db.database import Database
from src.notifications.repository import NotificationRepository


@pytest.fixture
async def notif_client(tmp_path):
    db = Database(db_path=tmp_path / "notif_api.db")
    await db.connect()
    repo = NotificationRepository(db)
    notif_routes.init(repo)

    app = FastAPI()
    app.include_router(notif_routes.router)
    with TestClient(app) as client:
        yield client, repo
    await db.close()


async def _seed(repo, **kw):
    return await repo.create(
        type=kw.get("type", "meeting_processed"),
        title=kw.get("title", "Notes ready"),
        body=kw.get("body", "Your meeting notes are ready"),
        priority=kw.get("priority", "normal"),
        channels=kw.get("channels", ["in_app"]),
        status=kw.get("status", "unread"),
        reference_type=kw.get("reference_type"),
        reference_id=kw.get("reference_id"),
        dedup_key=kw.get("dedup_key"),
        group_key=kw.get("group_key"),
    )


@pytest.mark.asyncio
async def test_read_all_marks_everything_read(notif_client):
    client, repo = notif_client
    await _seed(repo, dedup_key="a")
    await _seed(repo, dedup_key="b")
    resp = client.post("/api/notifications/read-all", json={})
    assert resp.status_code == 200
    assert resp.json()["updated"] == 2
    assert await repo.count_unread() == 0


@pytest.mark.asyncio
async def test_read_all_filtered_by_type(notif_client):
    client, repo = notif_client
    await _seed(repo, type="meeting_processed", dedup_key="a")
    await _seed(repo, type="task_overdue", dedup_key="b")
    resp = client.post("/api/notifications/read-all", json={"type": "task_overdue"})
    assert resp.status_code == 200
    assert resp.json()["updated"] == 1
    assert await repo.count_unread() == 1


@pytest.mark.asyncio
async def test_clear_all_dismisses(notif_client):
    client, repo = notif_client
    await _seed(repo, dedup_key="a")
    resp = client.post("/api/notifications/clear-all", json={})
    assert resp.status_code == 200
    assert resp.json()["updated"] == 1
    items = await repo.list_notifications(include_dismissed=True)
    assert items[0]["status"] == "dismissed"


@pytest.mark.asyncio
async def test_patch_read_action(notif_client):
    client, repo = notif_client
    nid = await _seed(repo, dedup_key="a")
    resp = client.patch(f"/api/notifications/{nid}", json={"action": "read"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "read"
    assert await repo.count_unread() == 0


@pytest.mark.asyncio
async def test_patch_dismiss_action(notif_client):
    client, repo = notif_client
    nid = await _seed(repo, dedup_key="a")
    resp = client.patch(f"/api/notifications/{nid}", json={"action": "dismiss"})
    assert resp.status_code == 200
    items = await repo.list_notifications(include_dismissed=True)
    assert items[0]["status"] == "dismissed"


@pytest.mark.asyncio
async def test_patch_snooze_sets_snoozed_until(notif_client):
    client, repo = notif_client
    nid = await _seed(repo, dedup_key="a")
    resp = client.patch(
        f"/api/notifications/{nid}", json={"action": "snooze", "snooze_minutes": 30}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unread"
    assert body["snoozed_until"] > time.time()
    # A snoozed item is not counted as unread until its snooze expires.
    assert await repo.count_unread() == 0


@pytest.mark.asyncio
async def test_patch_unknown_action_422(notif_client):
    client, repo = notif_client
    nid = await _seed(repo, dedup_key="a")
    resp = client.patch(f"/api/notifications/{nid}", json={"action": "bogus"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_list_excludes_dismissed_by_default(notif_client):
    client, repo = notif_client
    await _seed(repo, dedup_key="a", title="Keep")
    drop = await _seed(repo, dedup_key="b", title="Drop")
    await repo.dismiss(drop)
    resp = client.get("/api/notifications")
    assert [n["title"] for n in resp.json()["notifications"]] == ["Keep"]
    resp2 = client.get("/api/notifications?include_dismissed=true")
    assert len(resp2.json()["notifications"]) == 2


@pytest.mark.asyncio
async def test_list_filters_by_type(notif_client):
    client, repo = notif_client
    await _seed(repo, type="meeting_processed", dedup_key="a", title="M")
    await _seed(repo, type="task_overdue", dedup_key="b", title="T")
    resp = client.get("/api/notifications?type=task_overdue")
    assert [n["title"] for n in resp.json()["notifications"]] == ["T"]


@pytest.mark.asyncio
async def test_list_filters_by_status(notif_client):
    client, repo = notif_client
    await _seed(repo, dedup_key="a", title="unread one")
    rid = await _seed(repo, dedup_key="b", title="read one")
    await repo.mark_read(rid)

    unread = await repo.list_notifications(status="unread")
    read = await repo.list_notifications(status="read")

    assert [r["title"] for r in unread] == ["unread one"]
    assert [r["title"] for r in read] == ["read one"]


@pytest.mark.asyncio
async def test_list_endpoint_filters_by_status(notif_client):
    client, repo = notif_client
    await _seed(repo, dedup_key="a", title="unread one")
    rid = await _seed(repo, dedup_key="b", title="read one")
    await repo.mark_read(rid)

    resp = client.get("/api/notifications?status=unread")
    assert [n["title"] for n in resp.json()["notifications"]] == ["unread one"]
