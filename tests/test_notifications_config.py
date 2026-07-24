"""Tests for the extended NotificationsConfig schema (v25 redesign)."""

import textwrap
from pathlib import Path

from src.utils.config import NotificationsConfig, load_config


def test_notifications_config_defaults():
    c = NotificationsConfig()
    assert c.macos_sound is False
    assert c.muted_types == []
    assert c.macos_min_priority == "normal"
    assert c.external_min_priority == "high"
    assert c.max_per_hour == 12
    assert c.per_type_max_per_hour == {}
    assert c.quiet_hours_enabled is True
    assert c.quiet_start == "22:00"
    assert c.quiet_end == "08:00"
    assert c.task_digest == "daily"
    assert c.digest_time == "08:00"
    assert c.overdue_recheck_minutes == 360
    assert c.dedup_window_minutes == 60
    assert c.retention_days == 30
    assert c.dismissed_retention_days == 7
    assert c.max_rows == 500
    # legacy fields remain present (parsed, unused) so old config.yaml still loads
    assert c.default_reminder_before_due == "1d"
    assert c.overdue_check_interval == "6h"


def test_notifications_config_loads_new_keys(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        textwrap.dedent(
            """
            notifications:
              enabled: true
              macos_sound: true
              muted_types: ["task_overdue", "automation"]
              macos_min_priority: "high"
              external_min_priority: "normal"
              max_per_hour: 5
              per_type_max_per_hour:
                meeting_processed: 3
              quiet_hours_enabled: false
              quiet_start: "23:30"
              quiet_end: "07:15"
              task_digest: "off"
              digest_time: "09:00"
              overdue_recheck_minutes: 120
              dedup_window_minutes: 30
              retention_days: 14
              dismissed_retention_days: 3
              max_rows: 250
            """
        )
    )
    n = load_config(cfg).notifications
    assert n.macos_sound is True
    assert n.muted_types == ["task_overdue", "automation"]
    assert n.macos_min_priority == "high"
    assert n.external_min_priority == "normal"
    assert n.max_per_hour == 5
    assert n.per_type_max_per_hour == {"meeting_processed": 3}
    assert n.quiet_hours_enabled is False
    assert n.quiet_start == "23:30"
    assert n.quiet_end == "07:15"
    assert n.task_digest == "off"
    assert n.digest_time == "09:00"
    assert n.overdue_recheck_minutes == 120
    assert n.dedup_window_minutes == 30
    assert n.retention_days == 14
    assert n.dismissed_retention_days == 3
    assert n.max_rows == 250


def test_notifications_config_legacy_keys_still_parse(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        textwrap.dedent(
            """
            notifications:
              enabled: true
              in_app: true
              macos: true
              default_reminder_before_due: "2d"
              overdue_check_interval: "12h"
            """
        )
    )
    n = load_config(cfg).notifications
    # legacy keys parse without error and populate
    assert n.default_reminder_before_due == "2d"
    assert n.overdue_check_interval == "12h"
    # new fields fall back to defaults
    assert n.max_per_hour == 12
    assert n.macos_sound is False


def test_notify_insights_defaults_off():
    from src.utils.config import NotificationsConfig

    assert NotificationsConfig().notify_insights is False
