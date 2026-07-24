# Notifications Redesign — Phase 2 ("Useful & integrated") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the now-correct notifications system with first-class events (`meeting_processed`, `meeting_failed`, gated `insight`, `prep_ready`), a genuinely useful inbox (icons, severity, buckets, click-through, per-item read, snooze/mark-done), a digest card, and a single governed model across all three surfaces (panel / macOS-native / toast).

**Architecture:** Phase 0+1 (merged) already built the governed backbone: a single `NotificationDispatcher.notify()` chokepoint (9 gates), a v25 `notifications` table with `reference_type/id`, `priority`, `group_key`, `status`, `snoozed_until`, `read_at`, a `NotificationRepository` (create/list/snooze/prune/mark-read), a REST surface (list/read-all/clear-all/PATCH read·dismiss·snooze), config knobs, and a UI panel with filter chips + bulk actions + single-source badge + per-type mute settings. Phase 2 **only adds producers and UX** on top of that backbone — no schema migration, no new dependencies. New events attach through the **existing dispatcher** so mute/dedup/rate-limit/quiet-hours/routing apply automatically. `meeting_processed`/`meeting_failed` are produced by **one backend `EventBus` async subscriber** that maps terminal `pipeline.complete`/`pipeline.error` events → governed notifications (runs on the API loop; no thread-marshalling). The ungoverned frontend macOS path (`useNotifications.ts`) is **deleted** to prevent a double-banner regression, and the in-app channel is finally wired WS→toast.

**Tech Stack:** Python 3 (async, `aiosqlite`), FastAPI, SQLite (`PRAGMA user_version` migrations — **unchanged at 25**); React 19 + TypeScript + Vite + `@tanstack/react-query` + Zustand + framer-motion; pytest + pytest-asyncio (backend), vitest + @testing-library/react (frontend).

## Global Constraints

- **No new third-party dependencies** — backend or frontend.
- **No schema migration.** `SCHEMA_VERSION` stays **25**. The `notifications` table already carries every column Phase 2 needs (`reference_type`, `reference_id`, `priority`, `group_key`, `status`, `read_at`, `snoozed_until`, `channels`). Do **not** bump the version or add columns.
- **All new notifications flow through `NotificationDispatcher.notify(...)`** (`src/notifications/dispatcher.py:40`) — never call `NotificationRepository.create` directly from a producer. The signature is keyword-only: `notify(*, type, title, body, priority="normal", reference_type=None, reference_id=None, dedup_key=None, group_key=None, now=None) -> str | None`. It returns the new row id, or `None` when muted / rate-limited / deduped.
- **Canonical notification types & default priorities** (product-owner approved):
  | type                                        | priority | reference_type | notes                                                                                   |
  | ------------------------------------------- | -------- | -------------- | --------------------------------------------------------------------------------------- |
  | `meeting_processed`                         | `normal` | `meeting`      | one banner on completion; **never** re-notifies on reprocess (stable dedup key)         |
  | `meeting_failed`                            | `high`   | `meeting`      | **bypasses quiet hours**; one per meeting                                               |
  | `insight`                                   | `low`    | `meeting`      | **opt-in** (`notify_insights`, default off); one summary per meeting; in-app/badge only |
  | `prep_ready`                                | `normal` | `prep`         | one per newly-generated briefing                                                        |
  | `task_overdue` / `task_reminder` / `digest` | `low`    | `action_item`  | existing                                                                                |
  | `automation`                                | `normal` | `meeting`      | existing                                                                                |
- **`meeting_failed` bypasses quiet hours** via a new `quiet_hours_override_priority` config field (default `"high"`): macOS banners are suppressed in quiet hours **unless** the notification's priority ≥ this threshold.
- **Insight notifications are opt-in.** New `notify_insights: bool = False` config field. When on, fire **one** `insight` summary per meeting ("N insights from …"), never one-per-insight.
- **Drop the ungoverned start/end banners.** Delete `ui/src/hooks/useNotifications.ts` and its call site; `meeting.started`/`meeting.ended` no longer raise native banners (they remain live in-app pipeline UI). Only governed `meeting_processed`/`meeting_failed` produce native banners now (via the backend dispatcher's macOS channel).
- **Stable dedup keys for lifecycle events** so a reprocess never re-notifies: `meeting_processed:{meeting_id}`, `meeting_failed:{meeting_id}`, `insight:{meeting_id}`, `prep_ready:{event_uid}:{signature}` (a changed briefing re-notifies; an identical one does not).
- **TDD:** write the failing test first, watch it fail, implement minimally, watch it pass, commit. Keep both suites green (`python -m pytest tests/ -q`; `cd ui && npm test`).
- **Commits:** conventional commits. **No AI/Claude attribution of any kind** — no session trailer, no `Co-Authored-By`, no "Generated with" line.
- **Follow existing patterns:** async DB via `self._db.conn.execute(...)` + `await self._db.conn.commit()`; timestamps `time.time()`; ids `str(uuid.uuid4())`. Mirror `tests/test_notifications_dispatcher.py`, `tests/test_api_notifications.py`, and `ui/src/components/notifications/__tests__/NotificationPanel.test.tsx`.

---

## Execution Reconciliation Notes

Read before executing — cross-task ordering and conscious design calls:

1. **Merge chunks.** Tasks are grouped: **A** backend events + governance (1–6), **B** API surface (7–8), **C** surface unification (9), **D** inbox UX (10–14), **E** actionability (15), **F** docs (16). The whole plan ships as one branch/PR, but the chunk order matters: **Task 9 (delete the ungoverned macOS path) must land in the same PR as Task 4 (backend `meeting_processed`/`meeting_failed`)** — the moment Task 4 emits governed native banners, Task 9's deletion is what prevents the user seeing two banners per event. Do not merge Task 4 without Task 9.
2. **No `is_reprocess` plumbing needed.** Reprocess drives the same `PipelineRunner.run` (so it re-emits `pipeline.complete`) and re-runs `_extract_insights`. Stable dedup keys (above) make the dispatcher idempotent: the existing row's `dedup_key` collides via `ON CONFLICT(dedup_key) DO NOTHING`, so `notify()` returns `None` and no duplicate appears. **This is the mechanism that stops reprocess double-notifying — do not add per-call reprocess guards.**
3. **Dispatcher on the API loop.** The `EventBus` async subscriber (Task 4) and `_extract_insights` (Task 5) both run on the API event loop, so they may `await dispatcher.notify(...)` directly. `_sweep_prep` (Task 6) also runs on the API loop. **No `run_coroutine_threadsafe` is required anywhere in this plan** — that is the whole reason we hook at the subscriber / post-processing layer rather than the pipeline threads.
4. **`notif_repo` fixture is file-local** to `tests/test_notifications.py`. New test files (Task 4's `tests/test_pipeline_notifications.py`, etc.) must build their own repo/dispatcher from `db` (the `conftest.py` fixture provides `db`, `event_bus`, `repo`, `tmp_path`). Mirror the setup at the top of `tests/test_notifications_dispatcher.py`.
5. **Config round-trips for free.** `src/api/routes/config.py:_full_config_dict` auto-derives the notifications section from the dataclass, so new scalar fields (`quiet_hours_override_priority`, `notify_insights`) round-trip through GET/PUT `/api/config` with **zero route changes**. Only the dataclass + `config.example.yaml` need edits.

---

## Chunk A — Backend event emission + governance

### Task 1: Notification type registry

**Files:**

- Create: `src/notifications/types.py`
- Test: `tests/test_notification_types.py`

**Interfaces:**

- Produces: `NOTIFICATION_TYPES: dict[str, str]` mapping each canonical type → default priority; `default_priority(type: str) -> str` returning the mapped priority or `"normal"` for unknown types. Later tasks import `default_priority` so producers don't hard-code priority strings.

- [ ] **Step 1: Write the failing test** — create `tests/test_notification_types.py`:

```python
"""Tests for the canonical notification type registry."""

from src.notifications.types import NOTIFICATION_TYPES, default_priority


def test_registry_contains_phase2_types():
    for t in ("meeting_processed", "meeting_failed", "insight", "prep_ready"):
        assert t in NOTIFICATION_TYPES


def test_registry_contains_existing_types():
    for t in ("task_overdue", "task_reminder", "digest", "automation"):
        assert t in NOTIFICATION_TYPES


def test_default_priorities():
    assert default_priority("meeting_failed") == "high"
    assert default_priority("meeting_processed") == "normal"
    assert default_priority("insight") == "low"
    assert default_priority("prep_ready") == "normal"


def test_unknown_type_defaults_to_normal():
    assert default_priority("something_new") == "normal"
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_notification_types.py -q`
  - Expected: `ModuleNotFoundError: No module named 'src.notifications.types'`.

- [ ] **Step 3: Write minimal implementation** — create `src/notifications/types.py`:

```python
"""Canonical notification type registry.

The single source of truth for the notification types the app produces and
their default priority. Producers import ``default_priority`` instead of
hard-coding priority strings; the UI mirrors these type strings in
``NotificationsSection`` (settings toggles) and ``NotificationPanel`` (filter
chips). ``type`` on the dispatcher remains a free-form string — this registry
is advisory, not enforced — so a new type still works before it is listed.
"""

# type -> default priority ("low" | "normal" | "high")
NOTIFICATION_TYPES: dict[str, str] = {
    # Phase 2 first-class events
    "meeting_processed": "normal",
    "meeting_failed": "high",
    "insight": "low",
    "prep_ready": "normal",
    # Existing (Phase 0/1) events
    "task_overdue": "low",
    "task_reminder": "low",
    "digest": "low",
    "automation": "normal",
}


def default_priority(type: str) -> str:
    """Return the registered default priority for ``type`` (``"normal"`` if unknown)."""
    return NOTIFICATION_TYPES.get(type, "normal")
```

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_notification_types.py -q`
  - Expected: `4 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/notifications/types.py tests/test_notification_types.py
git commit -m "feat(notifications): canonical type registry with default priorities"
```

---

### Task 2: Quiet-hours priority override (config + dispatcher)

Lets a `high`-priority `meeting_failed` raise a macOS banner even inside quiet hours, while everything else stays suppressed overnight.

**Files:**

- Modify: `src/utils/config.py:363-366` — add `quiet_hours_override_priority: str = "high"` to `NotificationsConfig`, in the quiet-hours block.
- Modify: `config.example.yaml` — add `quiet_hours_override_priority: high` to the notifications block near the quiet-hours keys.
- Modify: `src/notifications/dispatcher.py:110-128` — in `_resolve_channels`, allow macOS when the priority clears the override even during quiet hours.
- Test: `tests/test_notifications_dispatcher.py` (append).

**Interfaces:**

- Consumes: `NotificationsConfig.quiet_hours_enabled`, `.quiet_start`, `.quiet_end`, `._priority_ge`.
- Produces: `NotificationsConfig.quiet_hours_override_priority: str` (default `"high"`); unchanged `_resolve_channels` signature — behavior change only.

- [ ] **Step 1: Write the failing test** — append to `tests/test_notifications_dispatcher.py`. Mirror that file's existing dispatcher/repo construction (build a `NotificationsConfig`, a `NotificationRepository(db)`, and a `NotificationDispatcher`). Use a fixed `now` inside the quiet window (22:00–08:00). A robust way to land inside quiet hours regardless of the test host's timezone is to set the window to always-on:

```python
@pytest.mark.asyncio
async def test_high_priority_overrides_quiet_hours(db):
    from src.notifications.dispatcher import NotificationDispatcher
    from src.notifications.repository import NotificationRepository
    from src.utils.config import NotificationsConfig

    # Quiet hours that cover the entire day so `now` is always inside them.
    cfg = NotificationsConfig(
        macos=True,
        macos_min_priority="low",
        quiet_hours_enabled=True,
        quiet_start="00:00",
        quiet_end="23:59",
        quiet_hours_override_priority="high",
    )
    disp = NotificationDispatcher(cfg, NotificationRepository(db))

    low = disp._resolve_channels("low", now=0.0)
    high = disp._resolve_channels("high", now=0.0)

    assert "macos" not in low  # suppressed in quiet hours
    assert "macos" in high  # high clears the override -> banner allowed
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_notifications_dispatcher.py::test_high_priority_overrides_quiet_hours -q`
  - Expected: `TypeError: __init__() got an unexpected keyword argument 'quiet_hours_override_priority'` (field not yet added).

- [ ] **Step 3a: Add the config field** — in `src/utils/config.py`, inside the quiet-hours block of `NotificationsConfig`:

```python
    # quiet hours
    quiet_hours_enabled: bool = True
    quiet_start: str = "22:00"
    quiet_end: str = "08:00"
    # notifications at or above this priority still raise a macOS banner
    # during quiet hours (e.g. a failed recording).
    quiet_hours_override_priority: str = "high"
```

- [ ] **Step 3b: Add to `config.example.yaml`** — under the notifications quiet-hours keys:

```yaml
quiet_hours_override_priority: high # priority that still banners in quiet hours
```

- [ ] **Step 3c: Apply the override in the dispatcher** — replace the macOS branch in `_resolve_channels` (`src/notifications/dispatcher.py`, currently lines 114-119):

```python
        if self._config.macos and self._priority_ge(priority, self._config.macos_min_priority):
            overrides_quiet = self._priority_ge(
                priority, self._config.quiet_hours_override_priority
            )
            if overrides_quiet or not self._in_quiet_hours(now):
                channels.append("macos")
```

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_notifications_dispatcher.py -q`
  - Expected: all pass (existing quiet-hours tests unaffected — they use `normal`/`low` priorities which do not clear the `"high"` override). Also run `python -m pytest tests/test_notifications_config.py -q` → still passes.

- [ ] **Step 5: Commit**

```bash
git add src/utils/config.py config.example.yaml src/notifications/dispatcher.py tests/test_notifications_dispatcher.py
git commit -m "feat(notifications): high-priority banners break through quiet hours

Adds quiet_hours_override_priority (default 'high') so a failed-recording
notification still raises a macOS banner overnight while normal/low events
stay suppressed."
```

---

### Task 3: `notify_insights` opt-in config flag

**Files:**

- Modify: `src/utils/config.py` — add `notify_insights: bool = False` to `NotificationsConfig` (after `task_digest`/`digest_time`).
- Modify: `config.example.yaml` — add `notify_insights: false` to the notifications block.
- Test: `tests/test_notifications_config.py` (append).

**Interfaces:**

- Produces: `NotificationsConfig.notify_insights: bool` (default `False`) — read by Task 5's insight producer.

- [ ] **Step 1: Write the failing test** — append to `tests/test_notifications_config.py`:

```python
def test_notify_insights_defaults_off():
    from src.utils.config import NotificationsConfig

    assert NotificationsConfig().notify_insights is False
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_notifications_config.py::test_notify_insights_defaults_off -q`
  - Expected: `AttributeError: 'NotificationsConfig' object has no attribute 'notify_insights'`.

- [ ] **Step 3a: Add the field** — in `NotificationsConfig`, after the digest block:

```python
    # digest
    task_digest: str = "daily"
    digest_time: str = "08:00"
    # opt-in: fire one summary notification per meeting when insights are extracted
    notify_insights: bool = False
```

- [ ] **Step 3b: Add to `config.example.yaml`** under the notifications block:

```yaml
notify_insights: false # opt-in: notify once per meeting when insights are extracted
```

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_notifications_config.py -q`
  - Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/utils/config.py config.example.yaml tests/test_notifications_config.py
git commit -m "feat(notifications): add opt-in notify_insights config flag (default off)"
```

---

### Task 4: Backend subscriber — `meeting_processed` + `meeting_failed`

One `EventBus` async subscriber on the API server maps terminal pipeline events → governed notifications. Runs on the API loop; reuses the process-wide dispatcher; stable dedup keys make it reprocess-idempotent.

**Files:**

- Modify: `src/api/server.py` — add async method `_on_pipeline_terminal_event(self, event: dict) -> None` (place it beside `_get_notification_dispatcher`, ~line 553) and register it at startup right after the existing `self.event_bus.subscribe_async(self.ws_manager.broadcast)` (line 371).
- Test: `tests/test_pipeline_notifications.py` (new).

**Interfaces:**

- Consumes: `self._get_notification_dispatcher()` (`src/api/server.py:538`); `EventBus.subscribe_async` (`src/api/events.py:55`); the dispatcher `notify(...)` signature; `default_priority` (Task 1).
- Produces: `ApiServer._on_pipeline_terminal_event(event: dict)` — awaits `dispatcher.notify(type="meeting_processed"|"meeting_failed", ...)`. `pipeline.complete` → `meeting_processed` (priority normal, dedup `meeting_processed:{meeting_id}`); `pipeline.error` → `meeting_failed` (priority high, dedup `meeting_failed:{meeting_id}`). No-ops when the event carries no `meeting_id`.

- [ ] **Step 1: Write the failing test** — create `tests/test_pipeline_notifications.py`. Drive the subscriber directly (no need to boot uvicorn): build a tiny stand-in with the real method via a lightweight harness, OR construct an `ApiServer` and call the method. Simplest and hermetic — call the method on a minimal object holding a real dispatcher:

```python
"""The API server converts terminal pipeline events into governed notifications."""

import pytest

from src.notifications.dispatcher import NotificationDispatcher
from src.notifications.repository import NotificationRepository
from src.utils.config import NotificationsConfig


class _Harness:
    """Minimal stand-in exposing the same dispatcher + subscriber method."""

    def __init__(self, dispatcher):
        self._dispatcher = dispatcher

    def _get_notification_dispatcher(self):
        return self._dispatcher

    # Import the real implementation so the test exercises production code.
    from src.api.server import ApiServer

    _on_pipeline_terminal_event = ApiServer._on_pipeline_terminal_event


@pytest.fixture
def harness(db):
    # macOS off so tests never shell out to osascript; in_app on so a row persists.
    cfg = NotificationsConfig(macos=False, in_app=False)
    disp = NotificationDispatcher(cfg, NotificationRepository(db))
    return _Harness(disp), NotificationRepository(db)


@pytest.mark.asyncio
async def test_pipeline_complete_emits_meeting_processed(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event(
        {"type": "pipeline.complete", "meeting_id": "m1", "title": "Standup"}
    )
    rows = await repo.list_notifications(limit=10)
    assert [r["type"] for r in rows] == ["meeting_processed"]
    assert rows[0]["reference_id"] == "m1"
    assert rows[0]["priority"] == "normal"


@pytest.mark.asyncio
async def test_pipeline_error_emits_meeting_failed_high(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event(
        {"type": "pipeline.error", "meeting_id": "m2", "stage": "transcribing", "error": "boom"}
    )
    rows = await repo.list_notifications(limit=10)
    assert rows[0]["type"] == "meeting_failed"
    assert rows[0]["priority"] == "high"
    assert rows[0]["reference_id"] == "m2"


@pytest.mark.asyncio
async def test_reprocess_does_not_double_notify(harness):
    h, repo = harness
    for _ in range(2):  # two pipeline.complete for the same meeting (e.g. reprocess)
        await h._on_pipeline_terminal_event(
            {"type": "pipeline.complete", "meeting_id": "m3", "title": "X"}
        )
    rows = await repo.list_notifications(limit=10)
    assert len(rows) == 1  # stable dedup key collapsed the second


@pytest.mark.asyncio
async def test_event_without_meeting_id_is_ignored(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event({"type": "pipeline.error", "stage": "capture"})
    assert await repo.list_notifications(limit=10) == []


@pytest.mark.asyncio
async def test_non_terminal_events_ignored(harness):
    h, repo = harness
    await h._on_pipeline_terminal_event({"type": "pipeline.stage", "meeting_id": "m4"})
    assert await repo.list_notifications(limit=10) == []
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_pipeline_notifications.py -q`
  - Expected: `AttributeError: type object 'ApiServer' has no attribute '_on_pipeline_terminal_event'`.

- [ ] **Step 3a: Add the subscriber method** — in `src/api/server.py`, next to `_get_notification_dispatcher` (~line 553):

```python
    async def _on_pipeline_terminal_event(self, event: dict) -> None:
        """Map terminal pipeline events to governed notifications.

        Runs on the API loop as an EventBus async subscriber. Stable dedup
        keys keep a reprocess (which re-emits pipeline.complete) idempotent.
        """
        from src.notifications.types import default_priority

        event_type = event.get("type")
        meeting_id = event.get("meeting_id")
        if not meeting_id:
            return
        dispatcher = self._get_notification_dispatcher()
        if event_type == "pipeline.complete":
            title = event.get("title") or "your meeting"
            await dispatcher.notify(
                type="meeting_processed",
                title="Meeting processed",
                body=f'"{title}" is ready to review.',
                priority=default_priority("meeting_processed"),
                reference_type="meeting",
                reference_id=meeting_id,
                dedup_key=f"meeting_processed:{meeting_id}",
            )
        elif event_type == "pipeline.error":
            err = event.get("error") or "Processing failed."
            await dispatcher.notify(
                type="meeting_failed",
                title="Meeting processing failed",
                body=str(err),
                priority=default_priority("meeting_failed"),
                reference_type="meeting",
                reference_id=meeting_id,
                dedup_key=f"meeting_failed:{meeting_id}",
            )
```

- [ ] **Step 3b: Register the subscriber** — in `src/api/server.py`, immediately after `self.event_bus.subscribe_async(self.ws_manager.broadcast)` (line 371):

```python
        self.event_bus.subscribe_async(self.ws_manager.broadcast)
        # Governed lifecycle notifications: terminal pipeline events -> dispatcher.
        self.event_bus.subscribe_async(self._on_pipeline_terminal_event)
```

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_pipeline_notifications.py -q`
  - Expected: `5 passed`. Also `python -m pytest tests/test_api_server*.py tests/test_orchestrator.py -q` (or the server/orchestrator suites) → still green (registration is additive).

- [ ] **Step 5: Commit**

```bash
git add src/api/server.py tests/test_pipeline_notifications.py
git commit -m "feat(notifications): emit meeting_processed/meeting_failed from pipeline events

A single EventBus async subscriber on the API server maps terminal
pipeline.complete -> meeting_processed (normal) and pipeline.error ->
meeting_failed (high, bypasses quiet hours). Stable dedup keys keep
reprocess idempotent; events without a meeting_id are ignored."
```

---

### Task 5: `insight` summary notification (opt-in)

**Files:**

- Modify: `src/pipeline_runner.py` — extract a `_notification_dispatcher()` helper from the inline construction in `_run_automations` (line 1189), and in `_extract_insights` (line 1100) fire one `insight` notification when `notify_insights` is on and results are non-empty.
- Test: `tests/test_pipeline_insight_notification.py` (new).

**Interfaces:**

- Consumes: `self._config.notifications.notify_insights`; `NotificationDispatcher`; `default_priority` (Task 1); `self._db.database`, `self._event_bus`.
- Produces: `PipelineRunner._notification_dispatcher() -> NotificationDispatcher | None` (None when `self._db.database` is unavailable). `_run_automations` is refactored to use it (behavior unchanged). `_extract_insights` gains a trailing gated `notify` call.

- [ ] **Step 1: Write the failing test** — create `tests/test_pipeline_insight_notification.py`. Construct a `PipelineRunner` with a real `db`-backed `DbBridge` and stub the insight extractor. Simplest robust approach: call `_extract_insights` with a monkeypatched `InsightExtractor.extract` returning fixed results, and assert a notification row appears only when `notify_insights=True`.

```python
"""_extract_insights fires an opt-in summary notification."""

import pytest

from src.notifications.repository import NotificationRepository


async def _run(pipeline_runner_factory, db, monkeypatch, *, notify_insights, results):
    import src.insights.extractor as extractor_mod

    monkeypatch.setattr(
        extractor_mod.InsightExtractor, "extract",
        lambda self, transcript, definitions: results,
    )
    runner = pipeline_runner_factory(notify_insights=notify_insights)
    # One enabled definition so the extractor path runs.
    from src.insights.repository import InsightRepository
    repo = InsightRepository(db)
    await repo.create_definition(name="Decisions", prompt="p", output_mode="list", enabled=True)
    await runner._extract_insights("m1", transcript=object())
    return await NotificationRepository(db).list_notifications(limit=10)


@pytest.mark.asyncio
async def test_insight_notification_fires_when_opted_in(pipeline_runner_factory, db, monkeypatch):
    rows = await _run(
        pipeline_runner_factory, db, monkeypatch,
        notify_insights=True, results=[{"content": "a", "speaker": None}],
    )
    assert [r["type"] for r in rows] == ["insight"]
    assert rows[0]["priority"] == "low"
    assert rows[0]["reference_id"] == "m1"


@pytest.mark.asyncio
async def test_no_insight_notification_when_off(pipeline_runner_factory, db, monkeypatch):
    rows = await _run(
        pipeline_runner_factory, db, monkeypatch,
        notify_insights=False, results=[{"content": "a", "speaker": None}],
    )
    assert rows == []


@pytest.mark.asyncio
async def test_no_insight_notification_when_no_results(pipeline_runner_factory, db, monkeypatch):
    rows = await _run(
        pipeline_runner_factory, db, monkeypatch,
        notify_insights=True, results=[],
    )
    assert rows == []
```

> **Note on `pipeline_runner_factory`:** if no such fixture exists, define one locally in this test file that builds `PipelineRunner.from_config(cfg, emit=lambda *a, **k: None, event_bus=None, db=DbBridge(repo, loop, database=db))` where `cfg.notifications.notify_insights` is set per the `notify_insights` arg and `cfg.insights.enabled=True`. Mirror the `DbBridge` construction used in `tests/test_pipeline_runner*.py`; the `loop` can be `asyncio.get_event_loop()` since these calls run inline in the test loop.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_pipeline_insight_notification.py -q`
  - Expected: FAIL — no `insight` row is created (the producer doesn't exist yet).

- [ ] **Step 3a: Extract the dispatcher helper** — in `src/pipeline_runner.py`, add a method (near `_run_automations`) and use it there:

```python
    def _notification_dispatcher(self):
        """Build a dispatcher for pipeline-side producers, or None if no DB."""
        if self._db.database is None:
            return None
        from src.notifications.dispatcher import NotificationDispatcher
        from src.notifications.repository import NotificationRepository

        return NotificationDispatcher(
            config=self._config.notifications,
            repo=NotificationRepository(self._db.database),
            event_bus=self._event_bus,
        )
```

Then in `_run_automations`, replace the inline `NotificationDispatcher(...)` in the `services` dict with `self._notification_dispatcher()` (drop the now-unused local imports there). Behavior is unchanged.

- [ ] **Step 3b: Fire the insight notification** — at the end of `_extract_insights` (after the existing `self._emit("insights.extracted", ...)` at line 1135):

```python
        if results:
            self._emit("insights.extracted", meeting_id=meeting_id, count=len(results))
            if self._config.notifications.notify_insights:
                dispatcher = self._notification_dispatcher()
                if dispatcher is not None:
                    from src.notifications.types import default_priority

                    await dispatcher.notify(
                        type="insight",
                        title="New insights",
                        body=f"{len(results)} insight(s) extracted from this meeting.",
                        priority=default_priority("insight"),
                        reference_type="meeting",
                        reference_id=meeting_id,
                        dedup_key=f"insight:{meeting_id}",
                    )
```

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_pipeline_insight_notification.py -q`
  - Expected: `3 passed`. Also run the existing automations test to confirm the refactor is safe: `python -m pytest tests/test_automations_executor.py tests/test_pipeline_runner*.py -q` → green.

- [ ] **Step 5: Commit**

```bash
git add src/pipeline_runner.py tests/test_pipeline_insight_notification.py
git commit -m "feat(notifications): opt-in insight summary notification per meeting

Extracts a _notification_dispatcher() helper (reused by automations) and,
when notify_insights is enabled, fires one low-priority 'insight'
notification per meeting with a non-empty result set. Stable dedup key
keeps reprocess idempotent."
```

---

### Task 6: `prep_ready` notification

**Files:**

- Modify: `src/prep/sweep.py` — `PrepSweep.__init__` gains an optional `dispatcher=None`; after a successful `generate`, fire `prep_ready`.
- Modify: `src/api/server.py:_sweep_prep` (line 721) — pass `dispatcher=self._get_notification_dispatcher()` into `PrepSweep(...)`.
- Test: `tests/test_prep_sweep.py` (append; create if absent) covering the notify hook with a fake dispatcher.

**Interfaces:**

- Consumes: `NotificationDispatcher.notify(...)`; `default_priority` (Task 1).
- Produces: `PrepSweep(generator, cal_event_repo, meeting_repo, series_repo, prep_repo, config, dispatcher=None)`. On each newly generated briefing it awaits `dispatcher.notify(type="prep_ready", priority=normal, reference_type="prep", reference_id=event_uid, dedup_key=f"prep_ready:{uid}:{sig}")` when `dispatcher` is not None.

- [ ] **Step 1: Write the failing test** — add to `tests/test_prep_sweep.py`. Use a fake dispatcher recording calls and a fake generator/repos mirroring the existing prep-sweep tests (if the file is new, model the fakes on `src/prep/sweep.py`'s dependencies):

```python
@pytest.mark.asyncio
async def test_prep_ready_notification_on_generate(monkeypatch):
    from src.prep.sweep import PrepSweep

    calls = []

    class FakeDispatcher:
        async def notify(self, **kwargs):
            calls.append(kwargs)
            return "id"

    class FakeGen:
        async def generate(self, **kwargs):
            return None

    # One event that qualifies (attendee history match) and has no current briefing.
    event = {
        "event_uid": "u1",
        "title": "Sync",
        "attendees": [{"email": "a@x.com", "name": "A"}],
        "end_ts": 0,
    }

    class FakeCalRepo:
        async def list_by_range(self, a, b):
            return [event]

    class FakeMeetingRepo:
        async def list_recent_complete_with_attendees(self, limit):
            return [{"attendees_json": '[{"email": "a@x.com"}]'}]

    class FakeSeriesRepo:
        async def list_all(self):
            return []

    class FakePrepRepo:
        async def has_current_for_event(self, uid, sig):
            return False

    class Cfg:
        lookahead_hours = 24
        max_per_sweep = 5

    sweep = PrepSweep(
        generator=FakeGen(),
        cal_event_repo=FakeCalRepo(),
        meeting_repo=FakeMeetingRepo(),
        series_repo=FakeSeriesRepo(),
        prep_repo=FakePrepRepo(),
        config=Cfg(),
        dispatcher=FakeDispatcher(),
    )
    generated = await sweep.run(now=0.0)
    assert generated == 1
    assert len(calls) == 1
    assert calls[0]["type"] == "prep_ready"
    assert calls[0]["reference_id"] == "u1"
    assert calls[0]["priority"] == "normal"
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_prep_sweep.py::test_prep_ready_notification_on_generate -q`
  - Expected: `TypeError: __init__() got an unexpected keyword argument 'dispatcher'`.

- [ ] **Step 3a: Add `dispatcher` + notify to `PrepSweep`** — modify `src/prep/sweep.py`:

```python
    def __init__(
        self, generator, cal_event_repo, meeting_repo, series_repo, prep_repo, config,
        dispatcher=None,
    ):
        self._generator = generator
        self._cal_event_repo = cal_event_repo
        self._meeting_repo = meeting_repo
        self._series_repo = series_repo
        self._prep_repo = prep_repo
        self._config = config
        self._dispatcher = dispatcher
```

In the generate loop, immediately after `generated += 1` (inside the `try`, after the successful `await self._generator.generate(...)`):

```python
                generated += 1
                if self._dispatcher is not None:
                    from src.notifications.types import default_priority

                    await self._dispatcher.notify(
                        type="prep_ready",
                        title="Meeting prep ready",
                        body=f'Briefing ready for "{event.get("title", "an upcoming meeting")}".',
                        priority=default_priority("prep_ready"),
                        reference_type="prep",
                        reference_id=uid,
                        dedup_key=f"prep_ready:{uid}:{sig}",
                    )
```

- [ ] **Step 3b: Wire the dispatcher in `_sweep_prep`** — in `src/api/server.py:734`, add `dispatcher=self._get_notification_dispatcher()` to the `PrepSweep(...)` call.

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_prep_sweep.py -q`
  - Expected: pass. Existing prep-sweep tests still green (dispatcher defaults to `None` → no behavior change when omitted).

- [ ] **Step 5: Commit**

```bash
git add src/prep/sweep.py src/api/server.py tests/test_prep_sweep.py
git commit -m "feat(notifications): emit prep_ready when a briefing is generated

PrepSweep takes an optional dispatcher and notifies once per newly
generated briefing (dedup keyed by event uid + attendee signature, so a
changed briefing re-notifies but an identical one does not)."
```

---

## Chunk B — API surface for inbox + digest

### Task 7: Server-side `status` filter on `GET /api/notifications`

Lets the panel request unread-only rows and (later) read rows for a "read" view, instead of over-fetching and filtering client-side.

**Files:**

- Modify: `src/notifications/repository.py:list_notifications` (line 79) — add `status: str | None = None` and filter on it.
- Modify: `src/api/routes/notifications.py:list_notifications` (line 34) — add `status: str | None = None` query param, forward it.
- Test: `tests/test_api_notifications.py` (append).

**Interfaces:**

- Consumes: existing `list_notifications` shape.
- Produces: `NotificationRepository.list_notifications(*, limit=50, offset=0, type=None, status=None, include_dismissed=False)`; `GET /api/notifications?status=unread` filters to that status. `status` and `include_dismissed` compose (an explicit `status` wins; `include_dismissed` only affects the default hide-dismissed behavior when `status` is None).

- [ ] **Step 1: Write the failing test** — append to `tests/test_api_notifications.py` (mirror its existing fixture that wires the repo + TestClient):

```python
@pytest.mark.asyncio
async def test_list_filters_by_status(notif_api_repo):
    repo = notif_api_repo
    await repo.create(type="a", title="unread one", body="", priority="normal", channels=["in_app"])
    rid = await repo.create(type="a", title="read one", body="", priority="normal", channels=["in_app"])
    await repo.mark_read(rid)

    unread = await repo.list_notifications(status="unread")
    read = await repo.list_notifications(status="read")

    assert [r["title"] for r in unread] == ["unread one"]
    assert [r["title"] for r in read] == ["read one"]
```

Add an endpoint-level assertion via the TestClient too (mirroring existing endpoint tests): `GET /api/notifications?status=unread` returns only the unread row.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_api_notifications.py::test_list_filters_by_status -q`
  - Expected: `TypeError: list_notifications() got an unexpected keyword argument 'status'`.

- [ ] **Step 3a: Repo** — in `src/notifications/repository.py:list_notifications`, add the param and clause. Current method builds a WHERE list; add:

```python
    async def list_notifications(
        self, *, limit: int = 50, offset: int = 0,
        type: str | None = None, status: str | None = None,
        include_dismissed: bool = False,
    ) -> list[dict]:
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
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])
        # ... existing SELECT ... f"{where} ORDER BY created_at DESC LIMIT ? OFFSET ?"
```

Keep the existing column list / row-dict construction; only the WHERE assembly changes. When `status` is given it takes precedence and `include_dismissed` is not consulted.

- [ ] **Step 3b: Route** — in `src/api/routes/notifications.py:list_notifications`, add `status: str | None = None` to the signature and pass `status=status` to the repo call.

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_api_notifications.py -q`
  - Expected: all pass (existing default-hides-dismissed behavior preserved: with `status=None` the `elif not include_dismissed` branch is unchanged).

- [ ] **Step 5: Commit**

```bash
git add src/notifications/repository.py src/api/routes/notifications.py tests/test_api_notifications.py
git commit -m "feat(api): server-side status filter on GET /api/notifications"
```

---

### Task 8: `GET /api/action-items/summary` (digest-card counts)

**Files:**

- Modify: `src/api/routes/action_items.py` — add `GET /api/action-items/summary` returning `{due_today, overdue}`.
- Test: `tests/test_api_action_items.py` (append).

**Interfaces:**

- Consumes: `ActionItemRepository.list_items(status=...)` and `.list_overdue(limit=...)` (used identically by `_emit_daily_digest`, `src/api/server.py:635-638`).
- Produces: `GET /api/action-items/summary` → `{"due_today": int, "overdue": int}`. `due_today` = open/in-progress items whose `due_date` equals today's local ISO date; `overdue` = `len(list_overdue(...))`.

- [ ] **Step 1: Write the failing test** — append to `tests/test_api_action_items.py` (reuse its repo+client fixture). Create one item due today (open), one overdue, one due tomorrow; assert `{due_today: 1, overdue: 1}`.

```python
@pytest.mark.asyncio
async def test_action_items_summary(action_items_client):
    client, repo = action_items_client
    today = __import__("datetime").date.today().isoformat()
    yesterday = (__import__("datetime").date.today() - __import__("datetime").timedelta(days=1)).isoformat()
    await repo.create(meeting_id="m", title="due today", due_date=today, source="manual")
    await repo.create(meeting_id="m", title="overdue", due_date=yesterday, source="manual")

    resp = client.get("/api/action-items/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["due_today"] == 1
    assert body["overdue"] >= 1
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `python -m pytest tests/test_api_action_items.py::test_action_items_summary -q`
  - Expected: 404 (route not defined).

- [ ] **Step 3: Add the route** — in `src/api/routes/action_items.py` (mirror the module's `_get_repo()` accessor and existing route style):

```python
@router.get("/summary")
async def action_items_summary():
    import datetime

    repo = _get_repo()
    today = datetime.date.today().isoformat()
    active = await repo.list_items(status="open", limit=1000)
    active += await repo.list_items(status="in_progress", limit=1000)
    due_today = sum(1 for it in active if it.get("due_date") == today)
    overdue = len(await repo.list_overdue(limit=1000))
    return {"due_today": due_today, "overdue": overdue}
```

> Register `/summary` **before** any `GET /{item_id}` route in the same router (FastAPI matches in declaration order) so `summary` isn't captured as an id. If the router has a path-param GET, place this function above it.

- [ ] **Step 4: Run test to verify it passes**
  - Command: `python -m pytest tests/test_api_action_items.py -q`
  - Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/api/routes/action_items.py tests/test_api_action_items.py
git commit -m "feat(api): add GET /api/action-items/summary (due-today + overdue counts)"
```

---

## Chunk C — Surface unification (kill the double-banner)

### Task 9: Remove ungoverned macOS path; wire WS `notification` → toast

**MUST ship with Task 4.** Once the backend emits governed `meeting_processed`/`meeting_failed` (→ macOS channel), the frontend's `useNotifications.ts` would fire a _second_ native banner on the raw `pipeline.complete`/`pipeline.error` WS events. Delete it. Replace with a governed in-app toast raised from the WS `notification` event (the event the `in_app` channel already emits), deduped by notification id.

**Files:**

- Delete: `ui/src/hooks/useNotifications.ts`.
- Modify: `ui/src/App.tsx` — remove the `useNotifications` import + call (lines 42, 64); in the WS handler where `event.type === "notification"` (line 118), raise a toast (deduped by id) in addition to the existing query invalidations.
- Modify: `ui/src/lib/types.ts` — ensure the `notification` WS event variant carries the fields the toast needs (`notification_type`, `title`, `body`, `reference_id`); add to the `WSEvent` union if not present.
- Test: `ui/src/components/notifications/__tests__/notificationToast.test.tsx` (new) — a WS `notification` event triggers exactly one toast; a repeat with the same id does not re-toast.

**Interfaces:**

- Consumes: `useToast()` (`ui/src/components/common/Toast.tsx`); the WS `notification` event emitted by `in_app.send` (`{type:"notification", notification_type, title, body, reference_id}`, `src/notifications/channels/in_app.py:10`).
- Produces: no exported symbol; `useNotifications` is removed. App raises `toast.info(title)` (or `.error` when `notification_type === "meeting_failed"`) once per unique notification event.

- [ ] **Step 1: Write the failing test** — create `ui/src/components/notifications/__tests__/notificationToast.test.tsx`. Render a small harness that calls the extracted toast-on-notification logic (see Step 3 — factor the toast-raise into a tiny exported helper `raiseNotificationToast(toast, event, seenIdsRef)` in App or a sibling module so it is unit-testable) and assert:

```tsx
import { describe, it, expect, vi } from "vitest";
import { raiseNotificationToast } from "../notificationToast";

describe("raiseNotificationToast", () => {
  it("raises one toast per unique notification", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    const ev = {
      type: "notification",
      id: "n1",
      notification_type: "meeting_processed",
      title: "Done",
      body: "ready",
    };
    raiseNotificationToast(toast as any, ev as any, seen);
    raiseNotificationToast(toast as any, ev as any, seen); // duplicate id
    expect(toast.info).toHaveBeenCalledTimes(1);
  });

  it("uses error styling for failures", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        id: "n2",
        notification_type: "meeting_failed",
        title: "Failed",
      } as any,
      seen,
    );
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.info).not.toHaveBeenCalled();
  });
});
```

> The `in_app.send` payload does not currently include the persisted row `id`. For dedup, key on a stable composite when `id` is absent: `event.id ?? `${notification_type}:${reference_id}``. Have `raiseNotificationToast` compute that key internally so the test's `id`-based dedup and the runtime composite both work.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/notificationToast.test.tsx`
  - Expected: fails to import `raiseNotificationToast` (module/function absent).

- [ ] **Step 3a: Create the helper** — `ui/src/components/notifications/notificationToast.ts`:

```ts
import type { WSEvent } from "../../lib/types";

type ToastLike = { info: (m: string) => void; error: (m: string) => void };

/** Raise a single governed toast for a WS `notification` event (deduped). */
export function raiseNotificationToast(
  toast: ToastLike,
  event: Extract<WSEvent, { type: "notification" }>,
  seen: Set<string>,
): void {
  const key =
    (event as { id?: string }).id ??
    `${event.notification_type}:${event.reference_id ?? ""}`;
  if (seen.has(key)) return;
  seen.add(key);
  const msg = event.title ?? "Notification";
  if (event.notification_type === "meeting_failed") toast.error(msg);
  else toast.info(msg);
}
```

- [ ] **Step 3b: Wire it in `App.tsx`** — remove `import { useNotifications } ...` and the `useNotifications(lastEvent)` call. Add a `useRef<Set<string>>(new Set())` for seen ids and a `const toast = useToast()`. In the WS handler's `notification` branch:

```tsx
if (event.type === "notification") {
  raiseNotificationToast(toast, event, seenNotificationIds.current);
  queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
  queryClient.invalidateQueries({ queryKey: ["notifications"] });
}
```

- [ ] **Step 3c: Delete** `ui/src/hooks/useNotifications.ts`.

- [ ] **Step 3d: Types** — in `ui/src/lib/types.ts`, ensure the `WSEvent` union has:

```ts
  | { type: "notification"; id?: string; notification_type: string; title?: string; body?: string; reference_id?: string | null }
```

- [ ] **Step 4: Run tests + typecheck**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/notificationToast.test.tsx && npx tsc --noEmit`
  - Expected: green; no remaining references to `useNotifications` (grep to confirm: `grep -rn useNotifications ui/src` returns nothing).

- [ ] **Step 5: Commit**

```bash
cd ui && git add -A && cd ..
git add ui/src/App.tsx ui/src/lib/types.ts ui/src/components/notifications/
git rm ui/src/hooks/useNotifications.ts
git commit -m "refactor(notifications): remove ungoverned macOS path, add governed WS->toast

Deletes useNotifications.ts (fired native banners on raw WS events,
bypassing all mute/quiet-hours settings and double-firing once the backend
emits meeting_processed/meeting_failed). In-app notifications now raise a
single deduped toast from the governed WS 'notification' event. Meeting
start/end no longer raise native banners (still shown live in-app)."
```

---

## Chunk D — Inbox UX

### Task 10: `getNotifications` gains a `status` param (UI helper)

**Files:**

- Modify: `ui/src/lib/api.ts:getNotifications` (line 856).
- Test: `ui/src/lib/__tests__/notifications.api.test.ts` (append).

**Interfaces:**

- Produces: `getNotifications(limit?, opts?: { type?: string; status?: string; includeDismissed?: boolean })` — sets `status` query param when provided.

- [ ] **Step 1: Write the failing test** — append to `ui/src/lib/__tests__/notifications.api.test.ts` (mirror its fetch-mock style): assert `getNotifications(50, { status: "unread" })` requests a URL containing `status=unread`.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/lib/__tests__/notifications.api.test.ts`
  - Expected: FAIL — `status` not in the URL.

- [ ] **Step 3: Implement** — extend the opts and params:

```ts
export async function getNotifications(
  limit = 50,
  opts?: { type?: string; status?: string; includeDismissed?: boolean },
): Promise<NotificationsResponse> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (opts?.type) params.set("type", opts.type);
  if (opts?.status) params.set("status", opts.status);
  if (opts?.includeDismissed) params.set("include_dismissed", "true");
  return request<NotificationsResponse>(`/api/notifications?${params}`);
}
```

- [ ] **Step 4: Run test to verify it passes**
  - Command: `cd ui && npx vitest run src/lib/__tests__/notifications.api.test.ts`
  - Expected: pass.

- [ ] **Step 5: Commit**

```bash
git add ui/src/lib/api.ts ui/src/lib/__tests__/notifications.api.test.ts
git commit -m "feat(ui): getNotifications accepts a status filter param"
```

---

### Task 11: Notification rows — type icons, severity stripe, unread state

Redesign the list row (`NotificationPanel.tsx`). Extract the row into a `NotificationRow` component with: a per-type icon, a left severity stripe colored by `priority` (`high` = danger, `normal` = accent, `low` = muted), and an unread visual state (`status === "unread"` → unread dot + subtle bg).

**Files:**

- Create: `ui/src/components/notifications/NotificationRow.tsx`
- Create: `ui/src/components/notifications/notificationMeta.ts` — `iconFor(type)` + `stripeClassFor(priority)` pure helpers.
- Modify: `ui/src/components/notifications/NotificationPanel.tsx` — render `<NotificationRow>` in the list.
- Test: `ui/src/components/notifications/__tests__/NotificationRow.test.tsx` (new).

**Interfaces:**

- Consumes: `AppNotification` (`ui/src/lib/types.ts:595`).
- Produces: `NotificationRow({ n, onDismiss, onClick }: { n: AppNotification; onDismiss: (id: string) => void; onClick: (n: AppNotification) => void })`; `iconFor(type: string): ReactNode`; `stripeClassFor(priority: string): string`.

- [ ] **Step 1: Write the failing test** — `NotificationRow.test.tsx`: render a `meeting_failed` high-priority unread row; assert (a) an element with `data-priority="high"` (the stripe), (b) an unread marker (`data-unread="true"`), (c) the title text, (d) clicking the row body calls `onClick`, clicking the dismiss button calls `onDismiss` and not `onClick`.

```tsx
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { NotificationRow } from "../NotificationRow";
import type { AppNotification } from "../../../lib/types";

const base: AppNotification = {
  id: "n1",
  type: "meeting_failed",
  priority: "high",
  reference_type: "meeting",
  reference_id: "m1",
  channels: ["in_app"],
  group_key: null,
  title: "Failed",
  body: "boom",
  status: "unread",
  read_at: null,
  snoozed_until: null,
  sent_at: 1,
  created_at: 1,
};

describe("NotificationRow", () => {
  it("shows severity + unread state and title", () => {
    render(
      <NotificationRow n={base} onDismiss={() => {}} onClick={() => {}} />,
    );
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByTestId("severity-stripe").dataset.priority).toBe("high");
    expect(screen.getByTestId("notification-row").dataset.unread).toBe("true");
  });

  it("routes clicks correctly", () => {
    const onClick = vi.fn();
    const onDismiss = vi.fn();
    render(
      <NotificationRow n={base} onDismiss={onDismiss} onClick={onClick} />,
    );
    fireEvent.click(screen.getByTestId("notification-body"));
    expect(onClick).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByLabelText("Dismiss notification"));
    expect(onDismiss).toHaveBeenCalledWith("n1");
    expect(onClick).toHaveBeenCalledTimes(1); // dismiss did not bubble to row click
  });
});
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/NotificationRow.test.tsx`
  - Expected: fails (modules absent).

- [ ] **Step 3a: `notificationMeta.ts`** — pure helpers (inline small SVGs per category, reuse `CATEGORY` grouping from the panel):

```ts
import type { ReactNode } from "react";
// icons: small inline SVGs keyed by type; fall back to a bell.
// stripe: tailwind left-border color by priority.
export function stripeClassFor(priority: string): string {
  if (priority === "high") return "border-l-2 border-l-danger";
  if (priority === "low") return "border-l-2 border-l-border";
  return "border-l-2 border-l-accent";
}
export function iconFor(type: string): ReactNode {
  /* return an inline <svg> per type */
}
```

Implement `iconFor` with a small switch over the canonical types (`meeting_processed` ✓, `meeting_failed` ⚠, `insight` ✦, `prep_ready` 📅-style, `task_*`/`digest` ⏰, `automation` ⚙) using inline stroke SVGs consistent with the existing `CloseIcon` style. Use the app's semantic color tokens (`text-muted`, `text-danger`, `text-accent`) — check `ui/src/index.css`/Tailwind config for the exact token names (the panel uses `text-muted`, `bg-surface`, `border-border`, `text-accent`; a `danger` token is used elsewhere — grep `text-danger`/`bg-danger` and fall back to `text-red-500` only if no token exists).

- [ ] **Step 3b: `NotificationRow.tsx`** — render `data-testid="notification-row"` with `data-unread={String(n.status === "unread")}`, a `data-testid="severity-stripe" data-priority={n.priority}` element applying `stripeClassFor`, the icon, a `data-testid="notification-body"` clickable region calling `onClick(n)`, an unread dot when unread, the title/body/relative-time (move the `formatDistanceToNow` block here), and the dismiss button (`stopPropagation` so it doesn't trigger the row `onClick`).

- [ ] **Step 3c: Panel** — in `NotificationPanel.tsx`, replace the inline `<li>` body with `<NotificationRow n={n} onDismiss={dismiss.mutate} onClick={handleRowClick} />` (define `handleRowClick` as a no-op placeholder here; Task 12 fills it in).

- [ ] **Step 4: Run tests + existing panel test**
  - Command: `cd ui && npx vitest run src/components/notifications/ && npx tsc --noEmit`
  - Expected: new tests pass; update `NotificationPanel.test.tsx` if it asserted the old row markup (keep its intent — titles rendered, dismiss works).

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/notifications/
git commit -m "feat(ui): notification rows with type icons, severity stripe and unread state"
```

---

### Task 12: Click-through + per-item read (stop auto-mark-all-read)

**Files:**

- Modify: `ui/src/components/notifications/NotificationPanel.tsx` — replace the "mark all read on open" effect (lines 113-118) with per-item read; implement `handleRowClick` to mark the item read, navigate by `reference_type`, and close the panel.
- Create: `ui/src/components/notifications/notificationRoute.ts` — `routeFor(n: AppNotification): string | null` pure mapper.
- Test: `ui/src/components/notifications/__tests__/notificationRoute.test.ts` (new) + extend `NotificationPanel.test.tsx`.

**Interfaces:**

- Consumes: `markNotificationRead` (`ui/src/lib/api.ts:870`), `useNavigate` (react-router), `AppNotification`.
- Produces: `routeFor(n)` mapping `reference_type` → path: `meeting` → `/meetings/{reference_id}`, `action_item` → `/action-items`, `prep` → `/calendar` (prep briefings are pre-meeting; the calendar screen surfaces them), else `null`. `handleRowClick(n)` marks read (optimistic badge decrement), navigates when `routeFor` is non-null, and closes the panel.

- [ ] **Step 1: Write the failing test** — `notificationRoute.test.ts`:

```ts
import { describe, it, expect } from "vitest";
import { routeFor } from "../notificationRoute";

describe("routeFor", () => {
  it("maps meeting to the meeting detail", () => {
    expect(
      routeFor({ reference_type: "meeting", reference_id: "m1" } as any),
    ).toBe("/meetings/m1");
  });
  it("maps action_item to the list", () => {
    expect(
      routeFor({ reference_type: "action_item", reference_id: "a1" } as any),
    ).toBe("/action-items");
  });
  it("maps prep to calendar", () => {
    expect(
      routeFor({ reference_type: "prep", reference_id: "u1" } as any),
    ).toBe("/calendar");
  });
  it("returns null for unknown / missing", () => {
    expect(
      routeFor({ reference_type: null, reference_id: null } as any),
    ).toBeNull();
    expect(
      routeFor({ reference_type: "meeting", reference_id: null } as any),
    ).toBeNull();
  });
});
```

Also extend `NotificationPanel.test.tsx`: opening the panel no longer calls `markAllRead` (assert the `read-all` mutation/endpoint is not hit on open); clicking a row calls `markNotificationRead` with that id.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/notificationRoute.test.ts`
  - Expected: fails (module absent).

- [ ] **Step 3a: `notificationRoute.ts`**:

```ts
import type { AppNotification } from "../../lib/types";

export function routeFor(
  n: Pick<AppNotification, "reference_type" | "reference_id">,
): string | null {
  const { reference_type, reference_id } = n;
  if (reference_type === "action_item") return "/action-items";
  if (reference_type === "prep") return "/calendar";
  if (reference_type === "meeting" && reference_id)
    return `/meetings/${reference_id}`;
  return null;
}
```

- [ ] **Step 3b: Panel** — remove the `useEffect` that calls `markAllMutate()` on open (lines 113-118). Add:

```tsx
const navigate = useNavigate();
const readOne = useMutation({
  mutationFn: markNotificationRead,
  onMutate: () => decrementNotifications(1),
  onSuccess: invalidate,
});
const handleRowClick = useCallback(
  (n: AppNotification) => {
    if (n.status === "unread") readOne.mutate(n.id);
    const path = routeFor(n);
    if (path) {
      navigate(path);
      close();
    }
  },
  [readOne, navigate, close],
);
```

Keep the bulk "Mark all read" button (it still calls `markAll.mutate()`); only the _automatic_ mark-all-on-open is removed.

- [ ] **Step 4: Run tests + typecheck**
  - Command: `cd ui && npx vitest run src/components/notifications/ && npx tsc --noEmit`
  - Expected: pass. Ensure the panel test is wrapped in a router provider (`MemoryRouter`) so `useNavigate` works; add it if missing.

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/notifications/
git commit -m "feat(ui): notification click-through + per-item read on click

Clicking a notification marks just that item read and navigates to its
referenced object (meeting/action-items/calendar). Opening the panel no
longer bulk-marks everything read, preserving per-item unread state."
```

---

### Task 13: Today / Earlier buckets

**Files:**

- Modify: `ui/src/components/notifications/NotificationPanel.tsx` — group the filtered list into "Today" and "Earlier" sections by local-day of `created_at`.
- Create: `ui/src/components/notifications/notificationBuckets.ts` — `bucketByDay(items, now): { today: AppNotification[]; earlier: AppNotification[] }`.
- Test: `ui/src/components/notifications/__tests__/notificationBuckets.test.ts` (new).

**Interfaces:**

- Produces: `bucketByDay(items: AppNotification[], nowMs: number)` splitting on local midnight (`created_at` is epoch **seconds**).

- [ ] **Step 1: Write the failing test**:

```ts
import { describe, it, expect } from "vitest";
import { bucketByDay } from "../notificationBuckets";

describe("bucketByDay", () => {
  it("splits on local midnight", () => {
    const now = new Date(2026, 6, 24, 10, 0, 0).getTime(); // local
    const todayItem = {
      created_at: new Date(2026, 6, 24, 9, 0, 0).getTime() / 1000,
    } as any;
    const earlierItem = {
      created_at: new Date(2026, 6, 23, 23, 0, 0).getTime() / 1000,
    } as any;
    const { today, earlier } = bucketByDay([todayItem, earlierItem], now);
    expect(today).toHaveLength(1);
    expect(earlier).toHaveLength(1);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/notificationBuckets.test.ts`
  - Expected: fails.

- [ ] **Step 3a: `notificationBuckets.ts`**:

```ts
import type { AppNotification } from "../../lib/types";

export function bucketByDay(items: AppNotification[], nowMs: number) {
  const midnight = new Date(nowMs);
  midnight.setHours(0, 0, 0, 0);
  const cutoff = midnight.getTime() / 1000; // seconds
  const today: AppNotification[] = [];
  const earlier: AppNotification[] = [];
  for (const n of items) (n.created_at >= cutoff ? today : earlier).push(n);
  return { today, earlier };
}
```

- [ ] **Step 3b: Panel** — replace the single `<ul>` with two labelled sections (render a small "Today" / "Earlier" header before each non-empty bucket; keep the "You're all caught up." empty state when both are empty). Use `Date.now()` for `nowMs`.

- [ ] **Step 4: Run tests + typecheck**
  - Command: `cd ui && npx vitest run src/components/notifications/ && npx tsc --noEmit`
  - Expected: pass.

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/notifications/
git commit -m "feat(ui): Today / Earlier buckets in the notification inbox"
```

---

### Task 14: Digest card (due-today · overdue)

**Files:**

- Create: `ui/src/components/notifications/DigestCard.tsx` — pinned card fetching `/api/action-items/summary`; renders "N due today · M overdue" → navigates to `/action-items`; hidden when both counts are 0.
- Modify: `ui/src/lib/api.ts` — add `getActionItemsSummary(): Promise<{ due_today: number; overdue: number }>`.
- Modify: `ui/src/components/notifications/NotificationPanel.tsx` — render `<DigestCard />` pinned above the buckets.
- Test: `ui/src/components/notifications/__tests__/DigestCard.test.tsx` (new).

**Interfaces:**

- Consumes: Task 8's `GET /api/action-items/summary`.
- Produces: `getActionItemsSummary()`; `DigestCard()` (self-fetching via react-query, key `["action-items-summary"]`).

- [ ] **Step 1: Write the failing test** — mock `getActionItemsSummary`; assert the card shows "2 due today" + "1 overdue" and calls `navigate("/action-items")` on click; assert it renders nothing when both are 0.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/DigestCard.test.tsx`
  - Expected: fails.

- [ ] **Step 3a: API helper** — in `ui/src/lib/api.ts`:

```ts
export async function getActionItemsSummary(): Promise<{
  due_today: number;
  overdue: number;
}> {
  return request(`/api/action-items/summary`);
}
```

- [ ] **Step 3b: `DigestCard.tsx`** — `useQuery(["action-items-summary"], getActionItemsSummary, { enabled, staleTime })`; if `!data || (data.due_today === 0 && data.overdue === 0)` return `null`; else a card (`role="button"`, `onClick` → `navigate("/action-items")`) reading e.g. `{due_today} due today · {overdue} overdue`.
- [ ] **Step 3c: Panel** — render `<DigestCard />` between the filter chips and the scrollable list. Fetch it only when `open` (pass the `open` flag or gate the query `enabled`).

- [ ] **Step 4: Run tests + typecheck**
  - Command: `cd ui && npx vitest run src/components/notifications/ && npx tsc --noEmit`
  - Expected: pass.

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/notifications/ ui/src/lib/api.ts
git commit -m "feat(ui): pinned digest card (due-today / overdue) in the inbox"
```

---

## Chunk E — Actionability

### Task 15: Row actions — snooze menu + mark-done

**Files:**

- Modify: `ui/src/components/notifications/NotificationRow.tsx` — add a hover action group: a snooze menu (1h / 3h / tomorrow 9am) and, when `reference_type === "action_item"`, a "Mark done" button.
- Modify: `ui/src/components/notifications/NotificationPanel.tsx` — pass `onSnooze` and `onComplete` handlers.
- Modify: `ui/src/lib/api.ts` — reuse `snoozeNotification` (exists); `updateActionItem` (exists, `ui/src/lib/api.ts:764`).
- Test: extend `NotificationRow.test.tsx`.

**Interfaces:**

- Consumes: `snoozeNotification(id, minutes)` (`api.ts:884`); `updateActionItem(id, { status: "done" })` (`api.ts:764`); `dismissNotification`.
- Produces: `NotificationRow` gains optional props `onSnooze?: (id: string, minutes: number) => void` and `onComplete?: (n: AppNotification) => void`. Snooze durations: `[{label:"1 hour",minutes:60},{label:"3 hours",minutes:180},{label:"Tomorrow",minutes:<computed to next 09:00 local>}]`. `onComplete` (panel) calls `updateActionItem(n.reference_id, {status:"done"})` then `dismissNotification(n.id)` and invalidates both the notifications and `["action-items"]` query keys.

- [ ] **Step 1: Write the failing test** — extend `NotificationRow.test.tsx`: for an `action_item` row, a "Mark done" button is present and calls `onComplete(n)`; for a non-action_item row it is absent. Selecting a snooze duration calls `onSnooze(id, 60)` for the 1-hour option.

- [ ] **Step 2: Run test to verify it fails**
  - Command: `cd ui && npx vitest run src/components/notifications/__tests__/NotificationRow.test.tsx`
  - Expected: fails.

- [ ] **Step 3a: Row** — add the action group (only visible on hover/focus, consistent with the dismiss button). Snooze menu is a small popover/`<details>` or inline buttons (keep it simple — inline buttons behind a "Snooze" toggle to avoid dialog focus traps). Compute "Tomorrow" minutes from `Date.now()` to next local 09:00. "Mark done" renders only when `n.reference_type === "action_item"`.
- [ ] **Step 3b: Panel** — define:

```tsx
const complete = useMutation({
  mutationFn: async (n: AppNotification) => {
    if (n.reference_id)
      await updateActionItem(n.reference_id, { status: "done" });
    await dismissNotification(n.id);
  },
  onSuccess: () => {
    invalidate();
    queryClient.invalidateQueries({ queryKey: ["action-items"] });
  },
});
const snooze = useMutation({
  mutationFn: ({ id, minutes }: { id: string; minutes: number }) =>
    snoozeNotification(id, minutes),
  onMutate: () => decrementNotifications(1),
  onSuccess: invalidate,
});
```

Wire `onComplete={complete.mutate}` and `onSnooze={(id, minutes) => snooze.mutate({ id, minutes })}` into `NotificationRow`.

- [ ] **Step 4: Run tests + typecheck**
  - Command: `cd ui && npx vitest run src/components/notifications/ && npx tsc --noEmit`
  - Expected: pass.

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/notifications/
git commit -m "feat(ui): per-notification snooze and mark-done actions

Hover actions: snooze (1h/3h/tomorrow) via the existing snooze endpoint,
and — for action-item notifications — mark the item done and dismiss the
notification in one step."
```

---

## Chunk F — Docs

### Task 16: Update CLAUDE.md (schema version + notification types)

Documentation-only; no test cycle. Bundles the doc-lag cleanup the survey flagged.

**Files:**

- Modify: `CLAUDE.md` — in the DB section, correct `SCHEMA_VERSION` from **23** to **25** and note the notifications-redesign migration; in the `src/notifications/` description, list the Phase 2 event types (`meeting_processed`, `meeting_failed`, `insight`, `prep_ready`) and that they flow through the dispatcher via the API-server `EventBus` subscriber / pipeline hooks, and that the frontend `useNotifications.ts` ungoverned path was removed.

- [ ] **Step 1: Edit `CLAUDE.md`** — update the two locations above with accurate, concise wording (match the file's existing terse style). Verify the current text: `grep -n "currently \*\*23\|SCHEMA_VERSION\|useNotifications" CLAUDE.md`.

- [ ] **Step 2: Sanity check** — `python -m pytest tests/ -q` and `cd ui && npm test` both green (no code touched; this confirms the whole plan's suites pass together).

- [ ] **Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: update schema version to 25 and document Phase 2 notification events"
```

---

## Self-Review (against the design spec §7 Phase 2)

- **New events** `meeting_processed` (Task 4), `meeting_failed` (Task 4, high + quiet-hours bypass via Task 2), gated `insight` (Task 5 + Task 3 flag), `prep_ready` (Task 6). ✓
- **Inbox UX** — icons + severity (Task 11), click-through (Task 12), Today/Earlier (Task 13); filter chips + bulk actions already shipped in Phase 1. ✓
- **Daily digest** — the digest _notification_ shipped in Phase 1; the digest _card_ is Task 14 (+ counts endpoint Task 8). ✓
- **Actionability** — snooze + mark-done (Task 15); per-item read (Task 12). ✓
- **Surface unification** — remove ungoverned macOS path + governed WS→toast (Task 9), so panel / macOS-native / toast share one dedup + state model driven by the dispatcher. ✓
- **Cleanups flagged by the survey** — auto-mark-all-read removed (Task 12); server-side status filter (Task 7); `useNotifications.ts` deleted (Task 9); doc-lag SCHEMA_VERSION (Task 16); unused `snooze/markRead` helpers now wired (Tasks 12, 15). `group_key` population is **out of scope** (grouping-by-key was not selected; Today/Earlier bucketing covers the design's "grouping" intent) — noted, not silently dropped.

## Out of Scope (unchanged from spec §10)

- New channels (SMS, Slack app beyond webhook, mobile push).
- Notification analytics/reporting.
- Reworking action-item/insight/calendar domain logic beyond notify hooks.
- `group_key`-based visual grouping / collapse (deferred; Today/Earlier + filter chips deliver the inbox structure Phase 2 needs).
- Pagination / infinite scroll (the 100-row cap is retained; retention keeps the table bounded).
