"""
FastAPI server for Context Recall.

Runs on a background thread alongside the existing detector loop,
providing a REST + WebSocket interface for the UI.
"""

import asyncio
import hmac
import json
import logging
import os
import threading

import uvicorn
from fastapi import Depends, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from src.api.auth import _get_token, verify_token
from src.api.events import EventBus
from src.api.middleware import BodySizeLimitMiddleware, RateLimitMiddleware
from src.api.routes import ask as ask_routes
from src.api.routes import auth as auth_routes
from src.api.routes import automations as automations_routes
from src.api.routes import calendar as calendar_routes
from src.api.routes import clients as clients_routes
from src.api.routes import config as config_routes
from src.api.routes import devices as devices_routes
from src.api.routes import diagnostics as diagnostics_routes
from src.api.routes import export as export_routes
from src.api.routes import insights as insights_routes
from src.api.routes import meeting_insights as meeting_insights_routes
from src.api.routes import meetings as meetings_routes
from src.api.routes import models as models_routes
from src.api.routes import people as people_routes
from src.api.routes import preflight as preflight_routes
from src.api.routes import recording as recording_routes
from src.api.routes import reprocess as reprocess_routes
from src.api.routes import resummarise as resummarise_routes
from src.api.routes import search as search_routes
from src.api.routes import speakers as speakers_routes
from src.api.routes import status as status_routes
from src.api.routes import support_bundle as support_bundle_routes
from src.api.routes import templates as templates_routes
from src.api.routes import trackers as trackers_routes
from src.api.websocket import ConnectionManager
from src.db.database import Database
from src.db.repository import MeetingRepository
from src.embeddings import Embedder, is_embeddings_available
from src.utils.config import DEFAULT_CONFIG_PATH, load_config
from src.utils.paths import audio_dir

logger = logging.getLogger("contextrecall.api")


def _within_digest_window(digest_time: str, now: float, window_minutes: int = 20) -> bool:
    """True when local time at *now* falls within [digest_time, digest_time+window).

    The window is wider than the scheduler's check interval so at least one
    tick lands inside it; the digest's ``dedup_key`` keeps it to one per day.
    """
    import time as _time

    try:
        hh, mm = (int(x) for x in digest_time.split(":"))
    except (ValueError, AttributeError):
        return False
    lt = _time.localtime(now)
    current = lt.tm_hour * 60 + lt.tm_min
    target = hh * 60 + mm
    return target <= current < target + window_minutes


class ApiServer:
    """Manages the FastAPI application and its background thread."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9876,
        event_bus: EventBus | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.event_bus = event_bus or EventBus()
        self.ws_manager = ConnectionManager()
        self.db = Database()
        self.repo: MeetingRepository | None = None
        self._calendar_reader = None
        self._calendar_sync = None
        self._prep_generator = None

        self._app: FastAPI | None = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: uvicorn.Server | None = None
        self._retention_task: asyncio.Task | None = None
        self._notif_dispatcher = None

        # State accessors (set by Context Recall before start).
        self._get_daemon_state = lambda: "idle"
        self._get_active_meeting = lambda: None

        # Recording controls (set by Context Recall before start).
        self._start_recording = None
        self._stop_recording = None
        self._stop_recording_deferred = None
        self._is_recording = None

    def set_state_accessors(self, get_daemon_state, get_active_meeting) -> None:
        self._get_daemon_state = get_daemon_state
        self._get_active_meeting = get_active_meeting

    def set_recording_controls(self, start, stop, stop_deferred, is_recording) -> None:
        self._start_recording = start
        self._stop_recording = stop
        self._stop_recording_deferred = stop_deferred
        self._is_recording = is_recording

    def _create_app(self) -> FastAPI:
        app = FastAPI(
            title="Context Recall API",
            description=(
                "REST + WebSocket API for the Context Recall daemon. "
                "Provides meeting history, live recording controls, configuration, "
                "model management, and real-time events."
            ),
            version="0.1.0",
            docs_url="/docs",
        )

        # Reject oversized request bodies before they reach route handlers.
        app.add_middleware(BodySizeLimitMiddleware, max_bytes=5 * 1024 * 1024)

        # CORS: always allow the Tauri custom-scheme origins. Dev-server
        # origins (Vite at :1420 / :5173) are only allowed when the
        # daemon runs under the dev profile so a production build can't
        # be probed from a developer's localhost web app.
        allowed_origins = [
            "tauri://localhost",
            "https://tauri.localhost",
        ]
        if os.environ.get("CONTEXT_RECALL_PROFILE") == "dev":
            allowed_origins.extend(
                [
                    "http://localhost:1420",
                    "http://127.0.0.1:1420",
                    "http://localhost:5173",
                    "http://127.0.0.1:5173",
                ]
            )
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

        # Per-IP rate limit (30 req/s/IP, token-bucket).
        app.add_middleware(RateLimitMiddleware, rate=30.0, burst=30.0)

        # Initialise route dependencies.
        status_routes.init(self._get_daemon_state, self._get_active_meeting)
        from src.calendar_events.repository import CalendarEventRepository

        meetings_routes.init(
            self.repo,
            event_bus=self.event_bus,
            calendar_event_repo=CalendarEventRepository(self.db),
        )
        config_routes.init(DEFAULT_CONFIG_PATH)
        recording_routes.init(
            self._start_recording,
            self._stop_recording,
            self._stop_recording_deferred,
            self._is_recording,
        )

        from src.calendar_events.reader import CalendarReader
        from src.calendar_events.sync import CalendarSyncJob

        _cal_cfg = load_config().calendar
        if _cal_cfg.enabled or _cal_cfg.import_enabled:
            self._calendar_reader = CalendarReader(excluded_calendars=_cal_cfg.excluded_calendars)
        else:
            self._calendar_reader = None
        self._calendar_sync = CalendarSyncJob(CalendarEventRepository(self.db))
        calendar_routes.init(
            self.repo,
            self._calendar_reader,
            self._calendar_sync,
            CalendarEventRepository(self.db),
        )

        from src.insights.repository import InsightRepository

        _insight_repo = InsightRepository(self.db)
        export_routes.init(self.repo, _insight_repo)
        resummarise_routes.init(self.repo, self.event_bus)
        reprocess_routes.init(self.repo, self.event_bus, db=self.db)
        models_routes.init(self.event_bus, config_path=DEFAULT_CONFIG_PATH)

        # Initialise embedder for semantic search (if available).
        embedder = None
        if is_embeddings_available():
            try:
                embedder = Embedder()
            except Exception as e:
                logger.warning("Failed to initialise embedder: %s", e)

        search_routes.init(self.repo, embedder)
        speakers_routes.init(self.repo)

        from src.people.repository import PersonRepository
        from src.tagging.repository import ClientProjectRepository

        people_routes.init(self.repo, PersonRepository(self.db))
        clients_routes.init(self.repo, ClientProjectRepository(self.db))
        ask_routes.init(self.repo, embedder)

        from src.automations.repository import AutomationRepository
        from src.trackers.repository import TrackerRepository

        insights_routes.init(self.repo, _insight_repo)
        trackers_routes.init(self.repo, TrackerRepository(self.db))
        automations_routes.init(self.repo, AutomationRepository(self.db))

        # Register REST routers with auth dependency.
        auth_deps = [Depends(verify_token)]
        app.include_router(status_routes.router, dependencies=auth_deps)
        app.include_router(meetings_routes.router, dependencies=auth_deps)
        app.include_router(config_routes.router, dependencies=auth_deps)
        app.include_router(recording_routes.router, dependencies=auth_deps)
        app.include_router(devices_routes.router, dependencies=auth_deps)
        app.include_router(preflight_routes.router, dependencies=auth_deps)
        app.include_router(diagnostics_routes.router, dependencies=auth_deps)
        app.include_router(support_bundle_routes.router, dependencies=auth_deps)
        app.include_router(export_routes.router, dependencies=auth_deps)
        app.include_router(resummarise_routes.router, dependencies=auth_deps)
        app.include_router(reprocess_routes.router, dependencies=auth_deps)
        app.include_router(models_routes.router, dependencies=auth_deps)
        app.include_router(templates_routes.router, dependencies=auth_deps)
        app.include_router(search_routes.router, dependencies=auth_deps)
        app.include_router(speakers_routes.router, dependencies=auth_deps)
        app.include_router(people_routes.router, dependencies=auth_deps)
        app.include_router(clients_routes.router, dependencies=auth_deps)
        app.include_router(ask_routes.router, dependencies=auth_deps)
        app.include_router(insights_routes.router, dependencies=auth_deps)
        app.include_router(trackers_routes.router, dependencies=auth_deps)
        app.include_router(automations_routes.router, dependencies=auth_deps)
        app.include_router(meeting_insights_routes.router, dependencies=auth_deps)
        app.include_router(calendar_routes.router, dependencies=auth_deps)
        app.include_router(auth_routes.router, dependencies=auth_deps)

        # Intelligence feature routes.
        from src.action_items.repository import ActionItemRepository
        from src.analytics.engine import AnalyticsEngine
        from src.analytics.repository import AnalyticsRepository
        from src.api.routes import action_items as action_items_routes
        from src.api.routes import analytics as analytics_routes
        from src.api.routes import notifications as notifications_routes
        from src.api.routes import prep as prep_routes
        from src.api.routes import series as series_routes
        from src.notifications.repository import NotificationRepository
        from src.prep.repository import PrepRepository
        from src.series.repository import SeriesRepository

        ai_repo = ActionItemRepository(self.db)
        series_repo = SeriesRepository(self.db)
        analytics_repo = AnalyticsRepository(self.db)
        notif_repo = NotificationRepository(self.db)
        prep_repo = PrepRepository(self.db)

        analytics_engine = AnalyticsEngine(
            config=load_config().analytics,
            meeting_repo=self.repo,
            analytics_repo=analytics_repo,
            action_item_repo=ai_repo,
        )

        action_items_routes.init(ai_repo)
        meeting_insights_routes.init(self.repo, ai_repo)
        series_routes.init(series_repo)
        analytics_routes.init(analytics_engine)
        notifications_routes.init(notif_repo)
        from src.prep.briefing import PrepBriefingGenerator

        self._prep_generator = PrepBriefingGenerator(
            config=load_config().prep,
            summarisation_config=load_config().summarisation,
            meeting_repo=self.repo,
            action_item_repo=ai_repo,
            series_repo=series_repo,
            prep_repo=prep_repo,
        )
        prep_routes.init(prep_repo, self._prep_generator)

        app.include_router(action_items_routes.router, dependencies=auth_deps)
        app.include_router(series_routes.router, dependencies=auth_deps)
        app.include_router(analytics_routes.router, dependencies=auth_deps)
        app.include_router(notifications_routes.router, dependencies=auth_deps)
        app.include_router(prep_routes.router, dependencies=auth_deps)

        # WebSocket endpoint with message-based auth handshake.
        # The client connects, then sends {"type":"auth","token":"<value>"}
        # as its first message. Legacy query-param auth also accepted.
        @app.websocket("/ws")
        async def websocket_endpoint(websocket: WebSocket):
            await websocket.accept()

            authenticated = False

            # Check for legacy query-param token first. The constant-time
            # compare is preceded by a length check so a wildly short or
            # long token can't be used to time the secret's length.
            expected_token = _get_token()
            legacy_token = websocket.query_params.get("token", "")
            if (
                legacy_token
                and len(legacy_token) == len(expected_token)
                and hmac.compare_digest(legacy_token, expected_token)
            ):
                authenticated = True

            if not authenticated:
                # Auth-only receive: read at most one frame. If it isn't
                # a well-formed auth message we close the socket without
                # ever surfacing the frame to the broadcast pool or any
                # other branch.
                try:
                    msg = await asyncio.wait_for(
                        websocket.receive_text(),
                        timeout=5.0,
                    )
                except (asyncio.TimeoutError, WebSocketDisconnect, Exception):
                    msg = None

                if msg is not None:
                    try:
                        data = json.loads(msg)
                    except json.JSONDecodeError:
                        data = None
                    if (
                        isinstance(data, dict)
                        and data.get("type") == "auth"
                        and isinstance(data.get("token"), str)
                        and len(data["token"]) == len(expected_token)
                        and hmac.compare_digest(data["token"], expected_token)
                    ):
                        authenticated = True

            if not authenticated:
                await websocket.close(code=4001, reason="Unauthorized")
                return

            self.ws_manager.add(websocket)
            try:
                while True:
                    await websocket.receive_text()
            except WebSocketDisconnect:
                pass
            except Exception:
                logger.exception("WebSocket error")
            finally:
                self.ws_manager.disconnect(websocket)

        return app

    async def _run_async(self) -> None:
        """Async entry point for the server thread."""
        self._loop = asyncio.get_running_loop()
        self.event_bus.set_loop(self._loop)

        # Wire EventBus → WebSocket broadcast.
        self.event_bus.subscribe_async(self.ws_manager.broadcast)
        # Governed lifecycle notifications: terminal pipeline events -> dispatcher.
        self.event_bus.subscribe_async(self._on_pipeline_terminal_event)

        # Connect database and create repository.
        await self.db.connect()
        self.repo = MeetingRepository(self.db)

        # One-time starter content (idempotent; guarded by app_metadata marker).
        try:
            from src.automations.repository import AutomationRepository
            from src.insights.repository import InsightRepository
            from src.insights.seed import seed_starter_content

            await seed_starter_content(
                self.repo, InsightRepository(self.db), AutomationRepository(self.db)
            )
        except Exception:
            logger.warning("Starter-content seeding failed", exc_info=True)

        # Recover meetings orphaned by a previous daemon process that died
        # mid-pipeline (Bug C2). Without this, rows stay in 'transcribing'
        # forever and the UI offers no recovery action for them.
        try:
            flipped = await self.repo.reset_stale_inflight_meetings()
            if flipped:
                logger.info("Recovered %d meeting(s) stuck in transient status", flipped)
        except Exception:
            logger.warning("Stale-status recovery failed", exc_info=True)

        # Recover reprocess jobs whose owning daemon died mid-pipeline.
        # A row in reprocess_jobs older than 10 minutes is necessarily
        # orphaned — its only owner was a previous process that no longer
        # exists — so flip the meeting to 'error' and clear the marker.
        try:
            reset = await self.repo.reset_stale_reprocess_jobs(max_age_seconds=600)
            if reset:
                logger.info("Recovered %d stale reprocess job(s) on startup", reset)
        except Exception:
            logger.warning("Stale reprocess-job recovery failed", exc_info=True)

        # Repair 'pending' rows whose audio_path was never written (the
        # deferred-stop event-loop deadlock, fixed in the recording route,
        # produced these). The WAV usually survives in the durable audio
        # dir under a capture-timestamp name; relink it so "Process Now"
        # works again instead of the meeting sitting 'pending' forever.
        try:
            relinked, errored = await self.repo.relink_orphaned_pending_audio(audio_dir())
            if relinked or errored:
                logger.info(
                    "Orphaned pending meetings: relinked %d to surviving audio, "
                    "marked %d without audio as error",
                    relinked,
                    errored,
                )
        except Exception:
            logger.warning("Orphaned-pending audio relink failed", exc_info=True)

        # Run data retention cleanup on startup.
        try:
            app_config = load_config()
            r = app_config.retention
            if r.audio_retention_days > 0 or r.record_retention_days > 0:
                result = await self.repo.cleanup_old_meetings(
                    r.audio_retention_days, r.record_retention_days
                )
                logger.info("Retention cleanup: %s", result)
        except Exception as e:
            logger.warning("Retention cleanup failed: %s", e)

        # Create the app (routes are initialized here with the ready repo).
        self._app = self._create_app()

        # Start the intelligence scheduler after app creation.
        from src.scheduler import Scheduler

        self._scheduler = Scheduler()
        self._setup_scheduler_jobs()
        self._scheduler.start()

        # Schedule periodic retention cleanup (every 6 hours).
        self._retention_task = asyncio.create_task(self._periodic_retention_cleanup())

        uvi_config = uvicorn.Config(
            app=self._app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
            timeout_keep_alive=5,
            h11_max_incomplete_event_size=1024 * 1024,
            limit_concurrency=200,
            limit_max_requests=10000,
        )
        self._server = uvicorn.Server(uvi_config)
        logger.info("API server starting on http://%s:%d", self.host, self.port)
        try:
            await self._server.serve()
        finally:
            # Clean up background tasks and database on shutdown.
            if hasattr(self, "_scheduler"):
                self._scheduler.stop()
            if self._retention_task and not self._retention_task.done():
                self._retention_task.cancel()
                try:
                    await self._retention_task
                except asyncio.CancelledError:
                    pass
            await self.db.close()

    def _setup_scheduler_jobs(self) -> None:
        """Register background scheduler jobs.

        Every job is wrapped in ``safe_run`` so exceptions and runaway
        durations cannot crash or stall the scheduler loop.
        """
        from src.scheduler import safe_run

        config = load_config()

        if config.notifications.enabled:
            self._scheduler.register(
                "reminder_check",
                lambda: safe_run("reminder_check", self._check_reminders),
                # Wire the real cadence: replaces the hard-coded 60s that made
                # the config "lie". Overdue is now transition-based (fires once),
                # so a slower sweep is correct; reminders fire within this window.
                max(60, config.notifications.overdue_recheck_minutes * 60),
            )
            if config.notifications.task_digest != "off":
                self._scheduler.register(
                    "daily_digest",
                    lambda: safe_run("daily_digest", self._run_daily_digest),
                    600,
                )

        self._scheduler.register(
            "analytics_refresh",
            lambda: safe_run("analytics_refresh", self._refresh_analytics_periodic),
            config.analytics.refresh_interval_hours * 3600,
        )

        if config.series.heuristic_enabled:
            self._scheduler.register(
                "series_detect",
                lambda: safe_run("series_detect", self._run_series_detection),
                86400,
            )

        if config.calendar.import_enabled:
            self._scheduler.register(
                "calendar_sync",
                lambda: safe_run("calendar_sync", self._sync_calendar),
                config.calendar.sync_interval_minutes * 60,
            )

        if config.prep.auto_generate and config.calendar.import_enabled:
            self._scheduler.register(
                "prep_sweep",
                lambda: safe_run("prep_sweep", self._sweep_prep, timeout=300),
                config.prep.sweep_interval_minutes * 60,
            )

        self._scheduler.register(
            "notification_prune",
            lambda: safe_run("notification_prune", self._prune_notifications),
            6 * 3600,
        )

    def _get_notification_dispatcher(self):
        """Return the process-wide dispatcher, building it once and reusing it.

        Config is captured at first build; changes take effect on restart.
        """
        if self._notif_dispatcher is None:
            from src.notifications.dispatcher import NotificationDispatcher
            from src.notifications.repository import NotificationRepository

            self._notif_dispatcher = NotificationDispatcher(
                config=load_config().notifications,
                repo=NotificationRepository(self.db),
                event_bus=self.event_bus,
            )
        return self._notif_dispatcher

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

    async def _prune_notifications(self) -> None:
        """Delete stale notification rows per the configured retention policy."""
        import time

        from src.notifications.repository import NotificationRepository

        cfg = load_config().notifications
        repo = NotificationRepository(self.db)
        deleted = await repo.prune(
            now=time.time(),
            retention_days=cfg.retention_days,
            dismissed_retention_days=cfg.dismissed_retention_days,
            max_rows=cfg.max_rows,
        )
        if deleted:
            logger.info("Pruned %d stale notification(s)", deleted)

    async def _check_reminders(self) -> None:
        """Notify once when action items become overdue, and fire due reminders.

        Overdue items notify a single time on the null->now transition of
        ``overdue_notified_at`` (their ongoing state is carried by the daily
        digest). Reminders fire once, then ``reminder_at`` is cleared so the
        next sweep does not re-select them.
        """
        import time

        from src.action_items.repository import ActionItemRepository

        now = time.time()
        ai_repo = ActionItemRepository(self.db)
        dispatcher = self._get_notification_dispatcher()

        for item in await ai_repo.list_overdue(limit=100):
            if item.get("overdue_notified_at") is not None:
                continue
            notif_id = await dispatcher.notify(
                type="task_overdue",
                title=f"Overdue: {item['title']}",
                body=f"Was due {item.get('due_date') or 'earlier'}.",
                priority="low",
                reference_type="action_item",
                reference_id=item["id"],
            )
            # Only mark once the dispatcher actually delivered/recorded it. If it
            # was dropped (e.g. the hourly rate cap), leave the item eligible so it
            # drains on a later sweep instead of being silently lost.
            if notif_id is not None:
                await ai_repo.mark_overdue_notified(item["id"], now)

        for item in await ai_repo.list_due_reminders(limit=100):
            notif_id = await dispatcher.notify(
                type="task_reminder",
                title=f"Reminder: {item['title']}",
                body=f"Due {item.get('due_date') or 'soon'}.",
                priority="low",
                reference_type="action_item",
                reference_id=item["id"],
            )
            # Clear the reminder only after successful delivery; a dropped
            # (rate-capped) reminder stays eligible for the next sweep.
            if notif_id is not None:
                await ai_repo.clear_reminder(item["id"])

    async def _emit_daily_digest(self) -> None:
        """Emit one daily digest summarising due-today and overdue action items.

        Idempotent per day via ``dedup_key=f"digest:{date}"`` — the scheduler
        may call this several times inside the digest window; only the first
        insert survives the DB unique index.
        """
        import datetime

        from src.action_items.repository import ActionItemRepository

        config = load_config()
        if config.notifications.task_digest == "off":
            return

        ai_repo = ActionItemRepository(self.db)
        today = datetime.date.today().isoformat()
        active = await ai_repo.list_items(status="open", limit=1000)
        active += await ai_repo.list_items(status="in_progress", limit=1000)
        due_today = sum(1 for it in active if it.get("due_date") == today)
        overdue_count = len(await ai_repo.list_overdue(limit=1000))

        dispatcher = self._get_notification_dispatcher()
        await dispatcher.notify(
            type="digest",
            title="Your daily task digest",
            body=f"{due_today} due today, {overdue_count} overdue.",
            priority="low",
            reference_type="action_item",
            dedup_key=f"digest:{today}",
        )

    async def _run_daily_digest(self) -> None:
        """Scheduler wrapper: only emit the digest inside the digest_time window."""
        import time

        config = load_config()
        if config.notifications.task_digest == "off":
            return
        if not _within_digest_window(config.notifications.digest_time, time.time()):
            return
        await self._emit_daily_digest()

    async def _refresh_analytics_periodic(self) -> None:
        """Periodic analytics refresh."""
        try:
            from src.action_items.repository import ActionItemRepository
            from src.analytics.engine import AnalyticsEngine
            from src.analytics.repository import AnalyticsRepository

            config = load_config()
            analytics_repo = AnalyticsRepository(self.db)
            ai_repo = ActionItemRepository(self.db)
            engine = AnalyticsEngine(
                config=config.analytics,
                meeting_repo=self.repo,
                analytics_repo=analytics_repo,
                action_item_repo=ai_repo,
            )
            await engine.refresh_current_periods()
        except Exception:
            logger.exception("Periodic analytics refresh failed")

    async def _run_series_detection(self) -> None:
        """Run heuristic series detection."""
        try:
            from src.series.detector import HeuristicSeriesDetector
            from src.series.repository import SeriesRepository

            config = load_config()
            series_repo = SeriesRepository(self.db)
            detector = HeuristicSeriesDetector(
                config=config.series,
                meeting_repo=self.repo,
                series_repo=series_repo,
            )
            new_series = await detector.detect()
            if new_series:
                logger.info("Heuristic detection found %d new series", len(new_series))
        except Exception:
            logger.exception("Heuristic series detection failed")

    async def _sync_calendar(self) -> None:
        """Mirror the rolling calendar window into calendar_events."""
        import time

        reader = getattr(self, "_calendar_reader", None)
        sync = getattr(self, "_calendar_sync", None)
        # Never gate on reader.available: it only becomes True once
        # list_events() performs its lazy EventKit init (on the executor
        # thread below — the init must never run on the event loop).
        if reader is None or sync is None:
            return
        config = load_config().calendar
        now = time.time()
        end = now + config.sync_horizon_days * 86400
        excluded = config.excluded_calendars
        loop = asyncio.get_running_loop()
        events = await loop.run_in_executor(None, reader.list_events, now, end, excluded)
        if not reader.available:
            return
        await sync.apply(now, end, events)

    async def _sweep_prep(self) -> None:
        """Pre-generate prep briefings for upcoming context-rich events."""
        import time

        generator = getattr(self, "_prep_generator", None)
        if generator is None:
            return
        from src.calendar_events.repository import CalendarEventRepository
        from src.prep.repository import PrepRepository
        from src.prep.sweep import PrepSweep
        from src.series.repository import SeriesRepository

        config = load_config().prep
        sweep = PrepSweep(
            generator=generator,
            cal_event_repo=CalendarEventRepository(self.db),
            meeting_repo=self.repo,
            series_repo=SeriesRepository(self.db),
            prep_repo=PrepRepository(self.db),
            config=config,
            dispatcher=self._get_notification_dispatcher(),
        )
        await sweep.run(time.time())

    async def _retention_cleanup_once(self) -> None:
        """One pass of the retention cleanup, intended for ``safe_run``."""
        config = load_config()
        r = config.retention
        if r.audio_retention_days > 0 or r.record_retention_days > 0:
            result = await self.repo.cleanup_old_meetings(
                r.audio_retention_days, r.record_retention_days
            )
            if result["audio_deleted"] or result["records_deleted"]:
                logger.info("Periodic retention cleanup: %s", result)

    async def _periodic_retention_cleanup(self) -> None:
        """Run data retention cleanup every 6 hours.

        Each pass is wrapped in ``safe_run`` so a slow DB query or
        unexpected error never tears down the periodic loop.
        """
        from src.scheduler import safe_run

        interval = 6 * 3600  # 6 hours
        while True:
            await asyncio.sleep(interval)
            await safe_run("retention_cleanup", self._retention_cleanup_once)

    def _thread_target(self) -> None:
        """Target for the background thread."""
        asyncio.run(self._run_async())

    def start(self) -> None:
        """Start the API server on a background daemon thread."""
        self._thread = threading.Thread(
            target=self._thread_target,
            name="contextrecall-api",
            daemon=True,
        )
        self._thread.start()
        logger.info("API server thread started")

    def stop(self) -> None:
        """Signal the server to shut down.

        Cleanup (task cancellation, DB close) happens in _run_async's finally block.
        """
        if self._server:
            self._server.should_exit = True
        if self._thread:
            self._thread.join(timeout=5)
        logger.info("API server stopped")

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        return self._loop
