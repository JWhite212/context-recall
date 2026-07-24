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
