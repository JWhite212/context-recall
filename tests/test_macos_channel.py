"""Tests for src/notifications/channels/macos.py — sound is opt-in."""

import pytest

from src.notifications.channels import macos


class _FakeProc:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode

    async def communicate(self):
        return (b"", b"")


def _capture_exec(monkeypatch, returncode: int = 0) -> dict:
    """Patch osascript exec; capture the args it would be invoked with."""
    captured: dict = {}

    async def fake_exec(*args, **kwargs):
        captured["args"] = args
        return _FakeProc(returncode=returncode)

    monkeypatch.setattr(macos.asyncio, "create_subprocess_exec", fake_exec)
    return captured


@pytest.mark.asyncio
async def test_send_omits_sound_by_default(monkeypatch):
    captured = _capture_exec(monkeypatch)
    result = await macos.send("Standup", "Notes are ready")
    assert result is True
    script = captured["args"][2]  # ("osascript", "-e", <script>)
    assert "sound name" not in script


@pytest.mark.asyncio
async def test_send_includes_sound_when_enabled(monkeypatch):
    captured = _capture_exec(monkeypatch)
    result = await macos.send("Standup", "Notes are ready", sound=True)
    assert result is True
    script = captured["args"][2]
    assert 'sound name "default"' in script


@pytest.mark.asyncio
async def test_send_returns_false_on_nonzero_returncode(monkeypatch):
    _capture_exec(monkeypatch, returncode=1)
    result = await macos.send("Standup", "Notes are ready")
    assert result is False
