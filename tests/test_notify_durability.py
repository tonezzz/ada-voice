"""Card ada-voice-notify-durability-across-gemin-c9a48b (items L1-L4):
notify durability across Gemini provider swaps + reconnects.

- _carry_pending_notifications moves a dying provider's queued notes
  onto the reconnect replacement, order preserved, idle-flush rescheduled.
- _flush_soon/_drain_notifications go quiet once the provider is closed
  (corpse-flush suppression — the 2026-12-22 'deferred notify send
  failed' warning spam).
- api_notify parks undeliverable notifies on the session; the parked
  drain delivers urgent-first after a successful (re)connect.
- New INFO logs: resumption handle update, context rotate, and client
  PCM silence >120s (Gemini 1008 inactivity expected).
"""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

import pwa_server
from backend.realtime_provider import GeminiLiveProvider
from google.genai import types


class _Req:
    """Request stub — only .json() is read by api_notify."""

    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


class _SessionMock:
    """Minimal Gemini session — records send_client_content kwargs."""

    def __init__(self):
        self.sent = []

    async def send_client_content(self, **kwargs):
        self.sent.append(kwargs)


class _RecordingProvider:
    """notify_or_defer stub — records calls, optionally fails the Nth."""

    session_id = "rec0000000"

    def __init__(self, fail_at: int | None = None):
        self.calls: list[tuple[str, bool]] = []
        self.fail_at = fail_at

    async def notify_or_defer(self, text: str, urgent: bool = False) -> str:
        self.calls.append((text, urgent))
        if self.fail_at is not None and len(self.calls) == self.fail_at:
            raise RuntimeError("provider is not connected")
        return "interrupted" if urgent else "queued"


class _DeadProvider:
    """notify_or_defer that always fails 'not connected' — the corpse
    shape api_notify's retry loop exhausts against."""

    session_id = "dead000000"

    def __init__(self):
        self.calls: list[tuple[str, bool]] = []

    async def notify_or_defer(self, text: str, urgent: bool = False) -> str:
        self.calls.append((text, urgent))
        raise RuntimeError("provider is not connected")


class CarryOverTests(unittest.IsolatedAsyncioTestCase):
    """L1 — provider-swap carry-over of _pending_notifications."""

    async def test_pending_notifications_move_in_order_and_flush_rescheduled(self):
        old = GeminiLiveProvider(session_id="old0000000")
        new = GeminiLiveProvider(session_id="new0000000")
        old._pending_notifications = ["note-1", "note-2", "note-3"]

        carried = pwa_server._carry_pending_notifications(old, new)

        self.assertEqual(carried, 3)
        self.assertEqual(
            new._pending_notifications, ["note-1", "note-2", "note-3"])
        self.assertEqual(old._pending_notifications, [])
        self.assertTrue(new._flush_scheduled)
        self.assertIsNotNone(new._flush_task)
        # Don't leave the idle-flush sleeper running past the test.
        await new.close()

    async def test_empty_queue_carries_nothing(self):
        old = GeminiLiveProvider()
        new = GeminiLiveProvider()
        old._pending_notifications = []
        self.assertEqual(pwa_server._carry_pending_notifications(old, new), 0)
        self.assertFalse(new._flush_scheduled)
        self.assertIsNone(new._flush_task)

    async def test_replacement_without_queue_drops_with_warning(self):
        old = GeminiLiveProvider()
        old._pending_notifications = ["note-1"]
        bare = type("BareProvider", (), {"session_id": "bare"})()
        with self.assertLogs("pwa_server", level="WARNING") as cm:
            carried = pwa_server._carry_pending_notifications(old, bare)
        self.assertEqual(carried, 0)
        self.assertEqual(old._pending_notifications, [])
        self.assertTrue(any("no notify queue" in r.getMessage()
                            for r in cm.records))


class CorpseFlushTests(unittest.IsolatedAsyncioTestCase):
    """L2 — flush/drain suppression once the provider is closed."""

    async def test_close_cancels_pending_flush_and_suppresses_drain(self):
        provider = GeminiLiveProvider(session_id="corpse00000")
        session = _SessionMock()
        provider._session = session

        result = await provider.notify_or_defer("later note", urgent=False)
        self.assertEqual(result, "queued")
        self.assertEqual(len(provider._pending_notifications), 1)
        self.assertIsNotNone(provider._flush_task)

        await provider.close()
        self.assertTrue(provider._closed)
        # Let the cancelled flush task settle, then verify the corpse
        # never attempted a drain against the dead session.
        await asyncio.sleep(0.05)
        self.assertEqual(session.sent, [])
        self.assertEqual(len(provider._pending_notifications), 1)

    async def test_drain_notifications_returns_when_closed(self):
        provider = GeminiLiveProvider(session_id="corpse00001")
        provider._closed = True
        session = _SessionMock()
        provider._session = session
        provider._pending_notifications = ["note"]

        with self.assertNoLogs(level="WARNING"):
            await provider._drain_notifications()

        self.assertEqual(provider._pending_notifications, ["note"])
        self.assertEqual(session.sent, [])

    async def test_flush_soon_returns_immediately_when_closed(self):
        provider = GeminiLiveProvider()
        provider._closed = True
        provider._pending_notifications = ["note"]
        provider._flush_scheduled = True

        await provider._flush_soon()

        self.assertFalse(provider._flush_scheduled)
        self.assertEqual(provider._pending_notifications, ["note"])

    async def test_drain_notifications_delivers_when_open(self):
        provider = GeminiLiveProvider(session_id="live0000000")
        session = _SessionMock()
        provider._session = session
        provider._pending_notifications = ["ctx note"]

        await provider._drain_notifications()

        self.assertEqual(provider._pending_notifications, [])
        self.assertEqual(len(session.sent), 1)
        self.assertFalse(session.sent[0]["turn_complete"])


class ParkedDrainTests(unittest.IsolatedAsyncioTestCase):
    """L3 — session-level parked-notify drain, urgent first."""

    async def test_drains_urgent_first_and_clears_park(self):
        sess = {"notify_parked": [
            {"text": "note-a", "urgent": False, "ts": 1},
            {"text": "note-b", "urgent": True, "ts": 2},
            {"text": "note-c", "urgent": False, "ts": 3},
        ]}
        provider = _RecordingProvider()

        await pwa_server._drain_notify_parked(sess, provider)

        self.assertEqual(provider.calls, [
            ("note-b", True), ("note-a", False), ("note-c", False)])
        self.assertEqual(sess["notify_parked"], [])

    async def test_failed_entry_and_remainder_repark(self):
        sess = {"notify_parked": [
            {"text": "u1", "urgent": True, "ts": 1},
            {"text": "n1", "urgent": False, "ts": 2},
            {"text": "n2", "urgent": False, "ts": 3},
        ]}
        provider = _RecordingProvider(fail_at=2)  # second call raises

        await pwa_server._drain_notify_parked(sess, provider)

        self.assertEqual(provider.calls, [("u1", True), ("n1", False)])
        self.assertEqual(
            [e["text"] for e in sess["notify_parked"]], ["n1", "n2"])

    async def test_empty_park_is_noop(self):
        sess = {}
        provider = _RecordingProvider()
        await pwa_server._drain_notify_parked(sess, provider)
        self.assertEqual(provider.calls, [])
        self.assertNotIn("notify_parked", sess)


class ApiNotifyParkingTests(unittest.IsolatedAsyncioTestCase):
    """L3 — api_notify parks what the provider couldn't take."""

    def setUp(self):
        self._live = dict(pwa_server._live_sessions)
        pwa_server._live_sessions.clear()

    def tearDown(self):
        pwa_server._live_sessions.clear()
        pwa_server._live_sessions.update(self._live)

    async def test_exhausted_retries_park_the_notify(self):
        provider = _DeadProvider()
        sess = {"connected_at": 1.0, "provider": [provider]}
        pwa_server._live_sessions["sid1"] = sess

        with patch.object(pwa_server, "_require_api_key", lambda r: None), \
                patch("asyncio.sleep", new=AsyncMock()):
            result = await pwa_server.api_notify(
                _Req({"text": "job done", "urgent": "0"}))

        self.assertFalse(result["delivered"])
        self.assertTrue(result["parked"])
        self.assertEqual(result["session"], "sid1")
        self.assertEqual(len(provider.calls), 15)
        self.assertEqual(len(sess["notify_parked"]), 1)
        entry = sess["notify_parked"][0]
        self.assertEqual(entry["text"], "job done")
        self.assertFalse(entry["urgent"])
        self.assertIsInstance(entry["ts"], float)

    async def test_successful_notify_does_not_park(self):
        provider = _RecordingProvider()
        sess = {"connected_at": 1.0, "provider": [provider]}
        pwa_server._live_sessions["sid1"] = sess

        with patch.object(pwa_server, "_require_api_key", lambda r: None):
            result = await pwa_server.api_notify(
                _Req({"text": "hi", "urgent": "1"}))

        self.assertTrue(result["delivered"])
        self.assertNotIn("parked", result)
        self.assertNotIn("notify_parked", sess)

    async def test_park_is_bounded_drop_oldest(self):
        provider = _DeadProvider()
        sess = {
            "connected_at": 1.0,
            "provider": [provider],
            "notify_parked": [
                {"text": f"old-{i}", "urgent": False, "ts": float(i)}
                for i in range(20)
            ],
        }
        pwa_server._live_sessions["sid1"] = sess

        with patch.object(pwa_server, "_require_api_key", lambda r: None), \
                patch("asyncio.sleep", new=AsyncMock()):
            await pwa_server.api_notify(
                _Req({"text": "newest", "urgent": "0"}))

        parked = sess["notify_parked"]
        self.assertEqual(len(parked), 20)
        texts = [e["text"] for e in parked]
        self.assertNotIn("old-0", texts)
        self.assertIn("old-1", texts)
        self.assertEqual(texts[-1], "newest")


class ResumptionUpdateSession:
    """Yields session_resumption_update messages, then closes."""

    def __init__(self, provider: GeminiLiveProvider, handles: list[str]):
        self.provider = provider
        self.handles = handles

    async def receive(self):
        for handle in self.handles:
            yield types.LiveServerMessage(
                session_resumption_update=types.LiveServerSessionResumptionUpdate(
                    resumable=True, new_handle=handle))
        self.provider._closed = True


class ObservabilityLogTests(unittest.IsolatedAsyncioTestCase):
    """L4 — new INFO log lines (observability only)."""

    async def test_resumption_handle_update_logged_on_change_only(self):
        provider = GeminiLiveProvider(session_id="obs00000000")
        provider._session = ResumptionUpdateSession(
            provider, ["h1", "h1", "h2"])

        with self.assertLogs("voice.provider", level="INFO") as cm:
            _ = [event async for event in provider.events()]

        msgs = [r.getMessage() for r in cm.records]
        hits = [m for m in msgs if "resumption handle updated" in m]
        # 'h1' (first-per-session), dup 'h1' suppressed, 'h2' change.
        self.assertEqual(len(hits), 2)
        self.assertIn("resumable=True", hits[0])
        self.assertEqual(provider.resumption_handle, "h2")

    async def test_context_rotate_logs_before_closing_provider(self):
        provider = GeminiLiveProvider(session_id="obs00000001")
        provider.resumption_handle = "h-keep"

        with self.assertLogs("voice.provider", level="INFO") as cm:
            await provider._context_rotate_when_idle()

        self.assertTrue(any(
            "context rotate — closing provider" in r.getMessage()
            for r in cm.records))
        self.assertTrue(provider._closed)
        self.assertIsNone(provider.resumption_handle)

    def test_client_audio_silence_logged_once_per_gap(self):
        speech_state = {"client_audio_at": time.monotonic() - 130}

        with self.assertLogs("pwa_server", level="INFO") as cm:
            pwa_server._check_client_audio_silence("sess1", speech_state)
            # Same gap — must not re-log.
            pwa_server._check_client_audio_silence("sess1", speech_state)

        msgs = [r.getMessage() for r in cm.records]
        hits = [m for m in msgs if "client audio silent" in m]
        self.assertEqual(len(hits), 1)
        self.assertIn("Gemini 1008 inactivity expected", hits[0])
        self.assertTrue(speech_state["client_silence_logged"])

        # Fresh audio resets the flag — the next gap logs again.
        speech_state["client_audio_at"] = time.monotonic()
        pwa_server._check_client_audio_silence("sess1", speech_state)
        self.assertFalse(speech_state["client_silence_logged"])
        speech_state["client_audio_at"] = time.monotonic() - 130
        with self.assertLogs("pwa_server", level="INFO") as cm2:
            pwa_server._check_client_audio_silence("sess1", speech_state)
        self.assertTrue(any(
            "client audio silent" in r.getMessage()
            for r in cm2.records))

    def test_client_audio_silence_ignores_fresh_audio_and_untracked(self):
        # Fresh frames — nothing logged.
        speech_state = {"client_audio_at": time.monotonic()}
        with self.assertNoLogs(level="INFO"):
            pwa_server._check_client_audio_silence("sess1", speech_state)
        # Never-armed state (text provider / pre-first-frame) — nothing.
        with self.assertNoLogs(level="INFO"):
            pwa_server._check_client_audio_silence("sess1", {})


if __name__ == "__main__":
    unittest.main()
