# dispatch-outcome — ada-voice-notify-durability-across-gemin-c9a48b

Card: `ada-voice-notify-durability-across-gemin-c9a48b`. Repo: ada-voice.
Branch: `dispatch/25691223-115904-four-items-all-in-ada-voice-pw`.
Commit: `eed36cfb` — `fix(voice): notify durability across Gemini provider
swaps + reconnects` (3 files, +532/-7). Not pushed — merge-sweep owns
landing.

## What changed

All four spec items landed in `pwa_server.py` +
`backend/realtime_provider.py`:

- **L1 — carry-over at provider swap.** New module helper
  `_carry_pending_notifications(old, new)` (pwa_server.py ~1128) moves the
  dying provider's `_pending_notifications` onto the reconnect
  replacement in `provider_to_browser`'s swap block (alongside
  `provider_ref[0] = new_provider`, ~2159), order preserved, and
  reschedules `_flush_soon` on the new provider when notes landed (the
  flush task is now tracked on `_flush_task` so `close()` can cancel it).
  Call is `suppress(Exception)`-wrapped so a carry failure can't be
  misread as a reconnect failure after the swap already happened. INFO
  log `carried N pending notify note(s) across provider swap` when N>0.
- **L2 — corpse-flush suppression.** `_flush_soon` early-returns when
  `_closed` (checked before the loop and each iteration);
  `_drain_notifications` loops only `while not self._closed and
  self._pending_notifications` and returns silently (no warning) when a
  send fails on a closed provider; `close()` cancels the tracked
  `_flush_task`. The 2026-12-22 'deferred notify send failed' spam shape
  (dead provider draining against a closed `_session`) is now impossible.
- **L3 — session-level notify parking.** `api_notify`'s failure tail now
  appends `{text, urgent, ts}` to `sess["notify_parked"]` (bounded 20,
  drop-oldest via `del parked[:-20]`) and returns
  `{delivered: False, queued: True, parked: True, session, error}` —
  covers both the 15x 'not connected' exhaustion and any other
  `notify_or_defer` raise (urgent `send_text_turn` raises before anything
  can queue on a corpse). New `_drain_notify_parked(sess, provider)`
  delivers the park through `notify_or_defer`, **urgent first** (stable
  sort), re-parking the failed entry + untried remainder (bounded) on a
  mid-drain failure. Drained from `provider_to_browser` (a) once at task
  start — covers notifies parked during initial connect — and (b) after
  each successful reconnect, post-prime/ready. **Spec-plus:** the park is
  also drained on any *successful* `api_notify` delivery — a transient
  failure on a provider that never reconnects would otherwise sit parked
  until session end.
- **L4 — observability only.** (i) `events()` logs
  `session=%s resumption handle updated resumable=%s` at INFO only when
  `new_handle != self.resumption_handle` (first-per-session + changes;
  same-handle re-sends stay quiet). (ii) `_context_rotate_when_idle`
  logs `session=%s context rotate — closing provider` at INFO when it
  actually closes (guarded by `not self._closed`). (iii)
  `browser_to_provider` tracks last-binary-frame monotonic in
  `speech_state["client_audio_at"]` and logs
  `session=%s client audio silent %.0fs — Gemini 1008 inactivity expected`
  once per >120s gap. The receive wait is bounded
  (`asyncio.wait_for(ws.receive(), timeout=30)`, catching both
  `asyncio.TimeoutError` and `TimeoutError` for <=3.10/3.11+ compat) so
  the check fires even when the client sends *nothing* — the exact 1008
  shape. Tracking is gated on `isinstance(provider_ref[0],
  GeminiLiveProvider)` so text-only relay sessions never log it, and **no
  silence audio is injected** (would bill realtime minutes; resume
  already covers the gap).

## Tests

`tests/test_notify_durability.py` — 17 cases, provider-events mock
style: carry-over order + flush reschedule + empty/no-queue edges;
corpse-flush suppression after `close()` (no sends, note retained, no
warning), direct `_drain_notifications`/`_flush_soon` closed guards,
open-provider drain control; parked drain urgent-first ordering,
mid-drain failure re-park, empty-park noop; `api_notify` park on
exhausted retries (15 calls, parked flag, entry shape), no-park on
success, 20-entry drop-oldest bound; log lines via `assertLogs`
(resumption handle change-only, context rotate, client-silence
once-per-gap + reset + untracked/fresh negatives).

## Gates

- `python3 scripts/tool-lint.py` — clean (68 pre-existing warnings).
- `python3 -m pytest tests/ -x -q` — **2209 passed, 8 skipped, 33
  subtests** (272s), run twice (before and after the final two edits).

## Deploy — NOT done in-session (blocked, auto-cards remainder)

Spec says "deploy-ada.sh on idc03", but `deploy-ada.sh` ff-merges
`origin/main` on idc03 and this branch cannot reach `origin/main`
in-session: dispatch rules forbid pushing, and committing to `main`
directly is forbidden. Identical situation to the speaker-quarantine
impl dispatch — the deploy becomes an auto-carded spec_coverage
remainder once merge-sweep lands `eed36cfb`. Deploy-only dispatches have
run this exact step successfully before (see
`dispatch-outcome-20261223-083211-remainder-of-speaker-auto-lear.md`).

## How to verify (post-merge/deploy)

- `git log --oneline origin/main -1` contains `eed36cfb` (or its merge).
- `python3 -m pytest tests/test_notify_durability.py -x -q` → 17 passed.
- Live: during the next Gemini flap/rotate, journal shows
  `carried N pending notify note(s) across provider swap`,
  `context rotate — closing provider` before `provider stream ended`,
  `resumption handle updated` on handle changes, and
  `client audio silent …s — Gemini 1008 inactivity expected` when a
  client goes quiet >120s; `/api/notify` during a flap returns
  `"parked": true` and the note lands after reconnect (urgent first).

## spec_coverage

    spec_coverage:
      - item: "L1 — carry OLD provider's _pending_notifications into new_provider on swap, preserve order, reschedule _flush_soon"
        status: done
        note: "_carry_pending_notifications + call site in provider_to_browser swap block (pwa_server.py ~2159); order/flush covered by CarryOverTests"
      - item: "L2 — _flush_soon/_drain_notifications early-return when _closed (or cancel flush task in close())"
        status: done
        note: "both guards added AND _flush_task tracked + cancelled in close() (backend/realtime_provider.py ~5520,5565,6846); CorpseFlushTests"
      - item: "L3 — api_notify parks {text,urgent,ts} to sess['notify_parked'] (bounded ~20, drop-oldest); provider_to_browser drains urgent-first after each successful (re)connect"
        status: done
        note: "park in api_notify failure tail (~3352); _drain_notify_parked urgent-first + re-park; drained at provider_to_browser start and post-reconnect; PLUS drain on any successful notify (spec-plus, closes never-reconnect hole); ParkedDrainTests + ApiNotifyParkingTests"
      - item: "L4(i) — INFO log on session_resumption_update handle change/first-per-session"
        status: done
        note: "events() ~5650, 'resumption handle updated resumable=%s', change-only; assertLogs test"
      - item: "L4(ii) — INFO log in _context_rotate_when_idle when rotate actually closes provider"
        status: done
        note: "~4395, guarded by not _closed; assertLogs test"
      - item: "L4(iii) — INFO log in browser_to_provider on client PCM silence >120s; DO NOT inject silence audio"
        status: done
        note: "bounded ws.receive (30s) + _check_client_audio_silence gated to GeminiLiveProvider; log-only, no audio injection; unit-tested via helper"
      - item: "Tests (tests/, provider-events mock style): carry-over, corpse flush, parked drain urgent-first, new log lines via caplog"
        status: done
        note: "tests/test_notify_durability.py — 17 tests, all specified cases covered (assertLogs used — unittest style, caplog fixtures don't reach IsolatedAsyncioTestCase)"
      - item: "Deploy per repo AGENTS.md: tool-lint + pytest green, then deploy-ada.sh on idc03"
        status: not-done
        note: "gates green in-session (tool-lint clean, 2209 pytest); deploy impossible in-session — deploy-ada.sh ff-merges origin/main and eed36cfb is only on the dispatch branch until merge-sweep lands it (same as speaker-quarantine impl precedent); needs deploy-only remainder dispatch"

## lessons

- "provider_to_browser's reconnect except-block treats ANY raise after `provider_ref[0] = new_provider` as a reconnect failure — wrap post-swap helpers in suppress(Exception) or a bug there leaks a live provider and reconnect-loops."
- "asyncio.wait_for raises asyncio.TimeoutError on <=3.10 and builtin TimeoutError on 3.11+ — catch the tuple `(asyncio.TimeoutError, TimeoutError)` when bounding ws.receive across host python versions."
- "caplog pytest fixtures don't reach unittest.IsolatedAsyncioTestCase methods — use self.assertLogs/assertNoLogs for log-line tests in this suite's style."
- "A parked-notify drain needs THREE triggers to be durable: post-reconnect, at pump start (initial connect gap), and on any successful notify (transient failure on a provider that never reconnects)."
- "Flush tasks created via loop.create_task without a stored reference can't be cancelled in close() — track them (self._flush_task) or corpse sleepers wake up to 30s later and drain into dead sessions."
