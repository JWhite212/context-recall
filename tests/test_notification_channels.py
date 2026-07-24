"""Channel-level correctness tests: macOS returncode/sound + email bool contract."""

import asyncio

import pytest

from src.notifications.channels import external, macos
from src.utils.config import EmailChannelConfig


class _FakeProc:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode

    async def communicate(self):
        return (b"", b"" if self.returncode == 0 else b"boom")


@pytest.mark.asyncio
async def test_macos_send_returns_true_on_zero_returncode(monkeypatch):
    captured = {}

    async def fake_exec(*args, **kwargs):
        captured["args"] = args
        return _FakeProc(0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    ok = await macos.send("Title", "Body", sound=False)
    assert ok is True
    # sound off => no sound clause in the AppleScript
    script = captured["args"][2]
    assert "sound name" not in script


@pytest.mark.asyncio
async def test_macos_send_returns_false_on_nonzero_returncode(monkeypatch):
    async def fake_exec(*args, **kwargs):
        return _FakeProc(1)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    ok = await macos.send("Title", "Body", sound=True)
    assert ok is False


@pytest.mark.asyncio
async def test_macos_send_sound_flag_adds_sound_clause(monkeypatch):
    captured = {}

    async def fake_exec(*args, **kwargs):
        captured["args"] = args
        return _FakeProc(0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    ok = await macos.send("Title", "Body", sound=True)
    assert ok is True
    script = captured["args"][2]
    assert 'sound name "default"' in script


@pytest.mark.asyncio
async def test_send_email_returns_false_when_unconfigured():
    # send_email enforces NO per-day cap itself; it only returns a bool.
    result = await external.send_email(EmailChannelConfig(), "subject", "body")
    assert result is False
