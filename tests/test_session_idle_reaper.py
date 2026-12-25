"""Card ada-voice-zombie-session-reaper-kill-ws-f21998: idle reaper for
half-dead /ws sessions.

- A session silent in BOTH directions past ADA_SESSION_IDLE_REAP_S is
  closed cleanly (ws.close 1001) so normal teardown runs, and the
  conversation gets a 'session_reaped' log_event.
- A session with recent client frames (PCM or any inbound frame)
  survives.
- Sessions with pending user turns / in-flight tool calls / fresh
  notifies survive — the armed-state guards in _idle_reap_blocker.
"""
import asyncio
import time
import unittest

import pwa_server


class _FakeWs:
    """Minimal WebSocket stand-in — records close code, sends."""

    def __init__(self, hang_send: bool = False):
        self.closed_with = None
        self.close_calls = 0
        self.sent: list[str] = []
        self._hang_send = hang_send

    async def send_text(self, data: str) -> None:
        if self._hang_send:
            await asyncio.sleep(60)
        self.sent.append(data)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        self.close_calls += 1
        self.closed_with = code


class _FakeProvider:
    """Provider stand-in carrying only the flags the reaper reads."""

    session_id = "fake0000000"

    def __init__(self):
        self._live_input_transcript = ""
        self._turn_open = False
        self._response_active = False
        self._tools_in_flight = 0
        self._notify_queued_at = 0.0


class _FakeConversation:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def log_event(self, kind: str, **fields) -> None:
        self.events.append((kind, fields))


def _speech_state(client_idle_s: float, provider_idle_s: float,
                  **over) -> dict:
    now = time.monotonic()
    state = {
        "burst_at": None,
        "pending_at": None,
        "nudged_until": 0.0,
        "pump_alive_at": now,
        "pump_reconnecting": False,
        "client_frame_at": now - client_idle_s,
        "provider_event_at": now - provider_idle_s,
    }
    state.update(over)
    return state


class _ReaperCase(unittest.IsolatedAsyncioTestCase):
    """Base: shrink the reaper tick and restore module knobs after."""

    def setUp(self):
        self._reap_s = pwa_server.SESSION_IDLE_REAP_S
        self._tick = pwa_server._SESSION_REAPER_TICK_S
        pwa_server._SESSION_REAPER_TICK_S = 0.05

    def tearDown(self):
        pwa_server.SESSION_IDLE_REAP_S = self._reap_s
        pwa_server._SESSION_REAPER_TICK_S = self._tick

    def _set_reap_s(self, seconds: float) -> None:
        pwa_server.SESSION_IDLE_REAP_S = seconds

    async def _drive(self, ws, provider, speech_state, sess=None,
                     run_s: float = 0.5):
        """Start the reaper, let it run run_s seconds, return
        (closed, task, conv). Task is left running — caller cancels."""
        closed = asyncio.Event()
        conv = _FakeConversation()
        task = asyncio.create_task(pwa_server._session_idle_reaper(
            ws, closed, [provider], speech_state, "sess0000001",
            conv, sess if sess is not None else {}))
        await asyncio.sleep(run_s)
        return closed, task, conv

    async def _stop(self, task) -> None:
        # Reaper exits on its own after a reap — only cancel survivors.
        # Awaiting a done task still surfaces a real exception.
        if not task.done():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


class IdleReaperTests(_ReaperCase):
    """Spec cases: idle->closed, recent PCM survives, pending survives."""

    async def test_idle_past_threshold_gets_closed_1001(self):
        self._set_reap_s(900)
        ws = _FakeWs()
        provider = _FakeProvider()
        state = _speech_state(client_idle_s=1000, provider_idle_s=1000)
        closed, task, conv = await self._drive(ws, provider, state)
        try:
            self.assertTrue(closed.is_set())
        finally:
            await self._stop(task)
        self.assertEqual(ws.close_calls, 1)
        self.assertEqual(ws.closed_with, 1001)
        self.assertTrue(any(k == "session_reaped" for k, _ in conv.events))
        # The client got a heads-up frame before the close.
        self.assertTrue(any('"session_reaped"' in s for s in ws.sent))

    async def test_recent_client_frames_survive(self):
        """PCM still streaming — client direction alive, no reap even
        though the provider has been quiet past the threshold."""
        self._set_reap_s(900)
        ws = _FakeWs()
        provider = _FakeProvider()
        state = _speech_state(client_idle_s=5, provider_idle_s=5000)
        closed, task, conv = await self._drive(
            ws, provider, state, run_s=0.4)
        try:
            self.assertFalse(closed.is_set())
            self.assertEqual(ws.close_calls, 0)
        finally:
            await self._stop(task)

    async def test_pending_user_turn_survives(self):
        """Both directions silent past threshold BUT a user turn is
        pending (fresh pending_at) — must not reap."""
        self._set_reap_s(900)
        ws = _FakeWs()
        provider = _FakeProvider()
        state = _speech_state(
            client_idle_s=1000, provider_idle_s=1000,
            pending_at=time.monotonic() - 60)
        closed, task, conv = await self._drive(
            ws, provider, state, run_s=0.4)
        try:
            self.assertFalse(closed.is_set())
            self.assertEqual(ws.close_calls, 0)
        finally:
            await self._stop(task)

    async def test_stale_pending_at_does_not_block_reap(self):
        """pending_at older than the window is corpse dressing — the
        zombie shape this card exists to kill."""
        self._set_reap_s(900)
        ws = _FakeWs()
        provider = _FakeProvider()
        state = _speech_state(
            client_idle_s=1000, provider_idle_s=1000,
            pending_at=time.monotonic() - 5000)
        closed, task, conv = await self._drive(ws, provider, state)
        try:
            self.assertTrue(closed.is_set())
        finally:
            await self._stop(task)
        self.assertEqual(ws.closed_with, 1001)

    async def test_provider_event_resets_idle_clock(self):
        """Provider activity mid-window keeps the session alive — the
        reaper only fires when BOTH directions stay quiet."""
        self._set_reap_s(900)
        ws = _FakeWs()
        provider = _FakeProvider()
        state = _speech_state(client_idle_s=1000, provider_idle_s=5)
        closed, task, conv = await self._drive(
            ws, provider, state, run_s=0.4)
        try:
            self.assertFalse(closed.is_set())
            self.assertEqual(ws.close_calls, 0)
        finally:
            await self._stop(task)


class ReapGuardTests(unittest.TestCase):
    """_idle_reap_blocker unit coverage — the must-NOT-reap list."""

    def _blocker(self, provider=None, state=None, sess=None,
                 idle_s=900.0):
        now_m = time.monotonic()
        return pwa_server._idle_reap_blocker(
            provider if provider is not None else _FakeProvider(),
            state if state is not None else _speech_state(0, 0),
            sess, now_m, time.time(), idle_s)

    def test_clear_session_has_no_blocker(self):
        self.assertIsNone(self._blocker())

    def test_provider_turn_open_blocks(self):
        p = _FakeProvider()
        p._turn_open = True
        self.assertIsNotNone(self._blocker(provider=p))

    def test_response_active_blocks(self):
        p = _FakeProvider()
        p._response_active = True
        self.assertIsNotNone(self._blocker(provider=p))

    def test_tools_in_flight_blocks(self):
        p = _FakeProvider()
        p._tools_in_flight = 2
        self.assertIsNotNone(self._blocker(provider=p))

    def test_fresh_notify_queue_blocks(self):
        p = _FakeProvider()
        p._notify_queued_at = time.monotonic() - 30
        self.assertIsNotNone(self._blocker(provider=p))

    def test_stale_notify_queue_does_not_block(self):
        """A notify stuck on a corpse for longer than the window is part
        of the corpse — it must not pin the session forever (the exact
        zombie shape: deferred-notify retries for hours)."""
        p = _FakeProvider()
        p._notify_queued_at = time.monotonic() - 5000
        p._pending_notifications = ["stuck note"]
        self.assertIsNone(self._blocker(provider=p))

    def test_fresh_parked_notify_blocks(self):
        sess = {"notify_parked": [{"text": "x", "urgent": True,
                                   "ts": time.time() - 30}]}
        self.assertIsNotNone(self._blocker(sess=sess))

    def test_stale_parked_notify_does_not_block(self):
        sess = {"notify_parked": [{"text": "x", "urgent": True,
                                   "ts": time.time() - 5000}]}
        self.assertIsNone(self._blocker(sess=sess))

    def test_live_input_transcript_blocks(self):
        p = _FakeProvider()
        p._live_input_transcript = "user still talking"
        self.assertIsNotNone(self._blocker(provider=p))


class ReaperEdgeTests(_ReaperCase):
    async def test_disabled_never_reaps(self):
        self._set_reap_s(0)
        ws = _FakeWs()
        provider = _FakeProvider()
        state = _speech_state(client_idle_s=99999, provider_idle_s=99999)
        closed, task, conv = await self._drive(
            ws, provider, state, run_s=0.3)
        try:
            self.assertFalse(closed.is_set())
            self.assertEqual(ws.close_calls, 0)
        finally:
            await self._stop(task)

    async def test_hung_send_text_does_not_block_close(self):
        """Half-dead ws: the session_reaped frame send can stall — the
        reap must still close (bounded send, same lesson as api_notify)."""
        self._set_reap_s(900)
        ws = _FakeWs(hang_send=True)
        provider = _FakeProvider()
        state = _speech_state(client_idle_s=1000, provider_idle_s=1000)
        closed, task, conv = await self._drive(
            ws, provider, state, run_s=4.0)
        try:
            self.assertTrue(closed.is_set())
        finally:
            await self._stop(task)
        self.assertEqual(ws.closed_with, 1001)


if __name__ == "__main__":
    unittest.main()
