import sys
import types
from types import SimpleNamespace

from src.calendar_events.reader import (
    CalendarReader,
    _events_from_extracted,
    is_meeting_like,
)


def _fake_eventkit() -> types.ModuleType:
    """Minimal EventKit stand-in: enough for _ensure_store to alloc/init."""

    class _Store:
        pass

    mod = types.ModuleType("EventKit")
    mod.EKEntityTypeEvent = 0
    mod.EKEventStore = SimpleNamespace(alloc=lambda: SimpleNamespace(init=lambda: _Store()))
    return mod


def _eventkit_reader_env(monkeypatch, status):
    """Make EventKit 'importable' for the reader and pin the TCC status.

    `status` is a dict {"v": ...} so tests can flip it mid-test."""
    monkeypatch.setattr("src.calendar_events.reader._is_eventkit_available", lambda: True)
    monkeypatch.setitem(sys.modules, "EventKit", _fake_eventkit())
    monkeypatch.setattr("src.calendar_permission.authorization_status", lambda: status["v"])


def _extracted(**over):
    base = {
        "event_identifier": "EK1",
        "title": "Sync",
        "start_ts": 1000.0,
        "end_ts": 2000.0,
        "attendees": [{"name": "A", "email": "a@x.com"}, {"name": "B", "email": "b@x.com"}],
        "organizer": None,
        "join_url": "",
        "meeting_id": "",
        "calendar_name": "Work",
        "calendar_identifier": "CAL-WORK",
        "is_all_day": False,
    }
    base.update(over)
    return base


def test_is_meeting_like():
    assert is_meeting_like("https://teams...", []) is True
    assert is_meeting_like("", [{"name": "A"}, {"name": "B"}]) is True
    assert is_meeting_like("", [{"name": "A"}]) is False
    assert is_meeting_like("", []) is False


def test_event_uid_synthesised_from_identifier_and_start():
    events = _events_from_extracted([_extracted()], set())
    assert len(events) == 1
    assert events[0].event_uid == "EK1:1000"
    assert events[0].to_dict()["event_uid"] == "EK1:1000"


def test_all_day_events_skipped():
    assert _events_from_extracted([_extracted(is_all_day=True)], set()) == []


def test_non_meeting_like_skipped():
    assert _events_from_extracted([_extracted(attendees=[{"name": "A"}], join_url="")], set()) == []


def test_excluded_calendar_skipped():
    assert _events_from_extracted([_extracted(calendar_name="Personal")], {"Personal"}) == []


def test_calendar_id_populated_on_event():
    events = _events_from_extracted([_extracted(calendar_identifier="CAL-42")], set())
    assert events[0].calendar_id == "CAL-42"
    assert events[0].to_dict()["calendar_id"] == "CAL-42"


def test_excluded_by_calendar_id():
    """B2: exclusion is keyed by calendar id, so the matching id is skipped."""
    assert _events_from_extracted([_extracted(calendar_identifier="CAL-X")], {"CAL-X"}) == []


def test_same_title_calendars_excluded_independently_by_id():
    """B2: two DISTINCT calendars sharing a title must be independently
    excludable — excluding one id must not drop the other's events."""
    events = [
        _extracted(event_identifier="E1", calendar_name="Calendar", calendar_identifier="ICLOUD"),
        _extracted(event_identifier="E2", calendar_name="Calendar", calendar_identifier="GOOGLE"),
    ]
    out = _events_from_extracted(events, {"ICLOUD"})
    assert [e.calendar_id for e in out] == ["GOOGLE"]


def test_legacy_title_exclusion_still_honoured():
    """B2 back-compat: a config that still stores a calendar TITLE (pre-id
    migration) continues to exclude by name."""
    assert (
        _events_from_extracted(
            [_extracted(calendar_name="Personal", calendar_identifier="CAL-P")], {"Personal"}
        )
        == []
    )


def test_dedup_by_meeting_id():
    """B3: the same meeting present on two calendars (distinct event ids)
    must render once. meeting_id is the strongest identity."""
    events = [
        _extracted(event_identifier="E1", calendar_identifier="A", meeting_id="19:mtg@thread.v2"),
        _extracted(event_identifier="E2", calendar_identifier="B", meeting_id="19:mtg@thread.v2"),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 1


def test_recurring_meeting_occurrences_not_collapsed_by_meeting_id():
    """A recurring Teams meeting shares one meeting_id (and one eventIdentifier)
    across every occurrence. Distinct occurrences (different start times) must
    each render. Collapsing them by meeting_id alone dropped every occurrence
    after the first, so wide (month) ranges lost later days while narrow (day)
    ranges still showed them — the calendar Month-view 'later days blank' bug."""
    events = [
        _extracted(
            event_identifier="EK",
            meeting_id="19:recurring@thread.v2",
            start_ts=1000.0,
            end_ts=2000.0,
        ),
        _extracted(
            event_identifier="EK",
            meeting_id="19:recurring@thread.v2",
            start_ts=1000.0 + 86400,
            end_ts=2000.0 + 86400,
        ),
        _extracted(
            event_identifier="EK",
            meeting_id="19:recurring@thread.v2",
            start_ts=1000.0 + 2 * 86400,
            end_ts=2000.0 + 2 * 86400,
        ),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 3
    assert [e.start_ts for e in out] == [1000.0, 1000.0 + 86400, 1000.0 + 2 * 86400]


def test_cross_account_duplicate_of_same_occurrence_still_collapses():
    """The dedup that catches the recurrence bug must still collapse a single
    occurrence mirrored across two accounts (same meeting_id AND same start)."""
    events = [
        _extracted(event_identifier="E1", calendar_identifier="A", meeting_id="19:m@thread.v2"),
        _extracted(event_identifier="E2", calendar_identifier="B", meeting_id="19:m@thread.v2"),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 1


def test_dedup_by_join_url_when_no_meeting_id():
    events = [
        _extracted(event_identifier="E1", calendar_identifier="A", join_url="https://z/m"),
        _extracted(event_identifier="E2", calendar_identifier="B", join_url="https://z/m"),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 1


def test_dedup_by_title_and_time_when_no_link():
    events = [
        _extracted(event_identifier="E1", calendar_identifier="A", title="1:1", join_url=""),
        _extracted(event_identifier="E2", calendar_identifier="B", title="1:1", join_url=""),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 1


def test_distinct_meetings_not_deduped():
    events = [
        _extracted(event_identifier="E1", title="Standup", join_url=""),
        _extracted(event_identifier="E2", title="Retro", join_url=""),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 2


def test_dedup_merges_when_one_copy_has_link_and_other_does_not():
    """B3 (observed live): the same meeting synced to two accounts — one copy
    parsed the Teams link (join_url + meeting_id), the other did not. Same
    title+time is the shared identity, so they must collapse to one, keeping
    the richer copy that carries the join link."""
    events = [
        _extracted(
            event_identifier="E1",
            calendar_identifier="A",
            title="Siemens SDM review",
            join_url="",
            meeting_id="",
        ),
        _extracted(
            event_identifier="E2",
            calendar_identifier="B",
            title="Siemens SDM review",
            join_url="https://teams/x",
            meeting_id="19:mtg@thread.v2",
        ),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 1
    assert out[0].join_url == "https://teams/x"
    assert out[0].meeting_id == "19:mtg@thread.v2"


def test_dedup_prefers_link_regardless_of_order():
    """Richer copy wins even when it arrives first."""
    events = [
        _extracted(
            event_identifier="E1",
            calendar_identifier="A",
            title="Sync",
            join_url="https://teams/y",
            meeting_id="19:y@thread.v2",
        ),
        _extracted(
            event_identifier="E2", calendar_identifier="B", title="Sync", join_url="", meeting_id=""
        ),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 1
    assert out[0].join_url == "https://teams/y"


def test_distinct_meeting_ids_same_title_time_not_merged():
    """Over-merge guard: two DIFFERENT Teams meetings that happen to share a
    title and time slot carry distinct meeting_ids, so they must stay separate."""
    events = [
        _extracted(
            event_identifier="E1",
            title="Review",
            meeting_id="19:aaa@thread.v2",
            join_url="https://teams/a",
        ),
        _extracted(
            event_identifier="E2",
            title="Review",
            meeting_id="19:bbb@thread.v2",
            join_url="https://teams/b",
        ),
    ]
    out = _events_from_extracted(events, set())
    assert len(out) == 2


def test_events_sorted_by_start():
    out = _events_from_extracted(
        [
            _extracted(event_identifier="B", start_ts=3000.0),
            _extracted(event_identifier="A", start_ts=1000.0),
        ],
        set(),
    )
    assert [e.start_ts for e in out] == [1000.0, 3000.0]


def test_reader_unavailable_returns_empty_without_eventkit(monkeypatch):
    monkeypatch.setattr("src.calendar_events.reader._is_eventkit_available", lambda: False)
    reader = CalendarReader()
    # In CI EventKit is unavailable, so the reader is not available.
    assert reader.available is False
    assert reader.list_events(0.0, 10_000.0) == []
    assert reader.list_calendars() == []


def test_reader_already_authorized_skips_blocking_request(monkeypatch):
    """When macOS already reports the grant, the store must be created
    directly — no 60s blocking request. The conftest guard raises if
    request_access fires, so passing proves the fast path."""
    _eventkit_reader_env(monkeypatch, {"v": "authorized"})
    reader = CalendarReader()
    reader._ensure_store()
    assert reader.available is True


def test_reader_retries_after_unanswered_request(monkeypatch):
    """Regression (I1): a not-yet-granted/timed-out request must NOT set
    the permanent init latch — the next call (e.g. the sync tick after the
    boot poller obtains the grant) must retry and succeed."""
    status = {"v": "not_determined"}
    _eventkit_reader_env(monkeypatch, status)
    requests = {"n": 0}

    def _unanswered(**_kw):
        requests["n"] += 1
        return None  # dialog not answered within the timeout

    monkeypatch.setattr("src.calendar_permission.request_access", _unanswered)
    reader = CalendarReader()
    reader._ensure_store()
    assert reader.available is False
    assert requests["n"] == 1

    # The boot poller (or the user) has now granted access.
    status["v"] = "authorized"
    reader._ensure_store()
    assert reader.available is True
    assert requests["n"] == 1  # fast path — no second request


def test_reader_request_granted_initialises_and_latches(monkeypatch):
    status = {"v": "not_determined"}
    _eventkit_reader_env(monkeypatch, status)
    requests = {"n": 0}

    def _granted(**_kw):
        requests["n"] += 1
        return True

    monkeypatch.setattr("src.calendar_permission.request_access", _granted)
    reader = CalendarReader()
    reader._ensure_store()
    assert reader.available is True
    reader._ensure_store()  # latched — no further request
    assert requests["n"] == 1


def test_reader_not_determined_requests_are_cooldown_bounded(monkeypatch):
    """B1: while status stays not_determined, back-to-back reads must NOT
    re-fire request_access on every call — that is what leaks EKEventStore
    instances (EKCADErrorDomain 1021). A cooldown bounds the retries."""
    status = {"v": "not_determined"}
    _eventkit_reader_env(monkeypatch, status)
    requests = {"n": 0}

    def _unanswered(**_kw):
        requests["n"] += 1
        return None

    monkeypatch.setattr("src.calendar_permission.request_access", _unanswered)
    reader = CalendarReader()
    reader._ensure_store()
    reader._ensure_store()
    reader._ensure_store()
    # Three consecutive not-determined reads, but the cooldown collapses them
    # to a single request.
    assert requests["n"] == 1
    assert reader.available is False


def test_reader_denied_never_requests_and_heals_on_settings_grant(monkeypatch):
    """A determined-but-blocked status (denied) cannot prompt, so no
    request may fire (the conftest guard raises if it does) — and it must
    not latch: granting later in System Settings self-heals."""
    status = {"v": "denied"}
    _eventkit_reader_env(monkeypatch, status)
    reader = CalendarReader()
    reader._ensure_store()
    assert reader.available is False

    status["v"] = "authorized"
    reader._ensure_store()
    assert reader.available is True
