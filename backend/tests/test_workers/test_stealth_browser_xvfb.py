"""Tests for Xvfb stale-lock recovery in StealthBrowser.

The original ``_ensure_xvfb`` happily reused any pre-existing
``/tmp/.X99-lock``, which broke after container crashes left a lock behind
without the corresponding Xvfb process. Chromium would then launch in headed
mode and immediately fail with ``Missing X server or $DISPLAY`` (see the
``military_directives:Department of Defense`` worker incident).

These tests cover the parsing helper and the liveness check in isolation —
no real Xvfb subprocess is spawned.
"""

from __future__ import annotations

import os

import pytest

from app.workers.stealth_browser import StealthBrowser


def test_read_xvfb_lock_pid_parses_x11_format(tmp_path):
    # X11 writes the PID right-padded to 10 chars + newline.
    lock = tmp_path / ".X99-lock"
    lock.write_text(f"{12345:>10d}\n")
    assert StealthBrowser._read_xvfb_lock_pid(str(lock)) == 12345


def test_read_xvfb_lock_pid_handles_missing_file(tmp_path):
    assert StealthBrowser._read_xvfb_lock_pid(str(tmp_path / "nope")) is None


def test_read_xvfb_lock_pid_handles_garbage(tmp_path):
    lock = tmp_path / ".X99-lock"
    lock.write_text("not-a-pid\n")
    assert StealthBrowser._read_xvfb_lock_pid(str(lock)) is None


def test_pid_alive_true_for_self():
    assert StealthBrowser._pid_alive(os.getpid()) is True


def test_pid_alive_false_for_unused_pid():
    # PID 0 is reserved (kill returns ESRCH for "no such process"),
    # which is exactly the failure mode we want to catch as "not alive".
    # Pick a high PID very unlikely to be in use.
    high_pid = 2**31 - 1
    assert StealthBrowser._pid_alive(high_pid) is False


@pytest.mark.asyncio
async def test_ensure_xvfb_recovers_from_stale_lock(monkeypatch):
    """If the lock file references a dead PID, _ensure_xvfb must remove
    the stale lock and attempt a fresh spawn. We patch out the filesystem
    and subprocess primitives so no real Xvfb starts; we only verify the
    recovery branch runs end-to-end.
    """
    monkeypatch.setattr(
        StealthBrowser, "_xvfb_available", staticmethod(lambda: True),
    )
    monkeypatch.setattr(
        StealthBrowser,
        "_read_xvfb_lock_pid",
        staticmethod(lambda _path: 2**31 - 1),
    )
    monkeypatch.setattr(
        StealthBrowser, "_pid_alive", staticmethod(lambda _pid: False),
    )

    StealthBrowser._xvfb_display = None
    StealthBrowser._xvfb_proc = None
    StealthBrowser._xvfb_lock = None

    exists_calls: list[str] = []
    unlinked: list[str] = []
    spawned: list[list[str]] = []

    real_exists = os.path.exists

    def fake_exists(path):
        exists_calls.append(path)
        if path.startswith("/tmp/.X"):
            # Simulate "lock present at start, gone after unlink" — first
            # call returns True (stale lock detected), subsequent calls
            # return False (so the post-spawn wait loop times out fast).
            stale_lock = "/tmp/.X99-lock"
            if path == stale_lock and stale_lock not in unlinked:
                return True
            return False
        return real_exists(path)

    def fake_unlink(path):
        unlinked.append(path)

    class FakePopen:
        def __init__(self, args, **kwargs):
            spawned.append(args)
            self.returncode = 1
            self.pid = 99999

        def poll(self):
            return self.returncode

        def terminate(self):
            pass

    monkeypatch.setattr("app.workers.stealth_browser.os.path.exists", fake_exists)
    monkeypatch.setattr("app.workers.stealth_browser.os.unlink", fake_unlink)
    monkeypatch.setattr("app.workers.stealth_browser.subprocess.Popen", FakePopen)

    result = await StealthBrowser._ensure_xvfb()

    assert "/tmp/.X99-lock" in unlinked, "Stale lock must be removed"
    assert spawned, "Must attempt a fresh Xvfb spawn after clearing the stale lock"
    assert result is None, "FakePopen reports immediate exit; spawn should fail cleanly"
