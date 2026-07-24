"""macOS native notification via osascript."""

import asyncio
import logging

logger = logging.getLogger("contextrecall.notifications.macos")


async def send(title: str, body: str, *, sound: bool = False, subtitle: str = "") -> bool:
    """Display a macOS banner. Sound is opt-in. Returns True iff osascript exits 0."""
    safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
    safe_body = body.replace("\\", "\\\\").replace('"', '\\"')
    safe_subtitle = subtitle.replace("\\", "\\\\").replace('"', '\\"')
    script = f'display notification "{safe_body}" with title "{safe_title}"'
    if safe_subtitle:
        script += f' subtitle "{safe_subtitle}"'
    if sound:
        script += ' sound name "default"'
    try:
        proc = await asyncio.create_subprocess_exec(
            "osascript",
            "-e",
            script,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            logger.warning("osascript failed: %s", stderr.decode())
            return False
        return True
    except Exception as e:
        logger.warning("macOS notification failed: %s", e)
        return False
