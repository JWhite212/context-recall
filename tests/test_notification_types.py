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
