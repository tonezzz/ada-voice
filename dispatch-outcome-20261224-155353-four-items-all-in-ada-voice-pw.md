# dispatch-outcome — ada-voice-notify-durability-across-gemin-c9a48b (attempt 2)

Card: `ada-voice-notify-durability-across-gemin-c9a48b`. Repo: ada-voice.
Branch: `dispatch/20261224-155353-four-items-all-in-ada-voice-pw`.
Commit: `acfcf6a` — `fix(voice): notify durability across Gemini provider
swaps + reconnects` (3 files, +532/-7). Not pushed — merge-sweep owns
landing.

## Attempt-2 note

Attempt 1 (2026-12-23, branch `dispatch/25691223-115904-...`) implemented
all of L1–L4 and pushed `eed36cfb`+`bae8226a`, but the merge gate failed
on `ObservabilityLogTests::test_resumption_handle_update_logged_on_change_only`
and merge-sweep lacked push creds, so the work stranded unmerged. This
run cherry-picked `eed36cfb` onto current `origin/main` (4d1e8fe) — clean
apply — and fixed the gate failure: the test constructed
`types.SessionResumptionUpdate`, which does not exist in the deployed
google-genai 2.24.0; the real type is
`types.LiveServerSessionResumptionUpdate`. One-line test fix, amended
into `acfcf6a`. Full prior outcome doc (design rationale, verify steps)
lives at `dispatch-outcome-25691223-115904-four-items-all-in-ada-voice-pw.md`
on the stranded branch.

## What changed (unchanged from attempt 1, re-verified on new base)

- **L1 — carry-over at provider swap.** `_carry_pending_notifications(old,
  new)` (pwa_server.py ~1128) moves the dying provider's
  `_pending_notifications` onto the reconnect replacement in
  `provider_to_browser`'s swap block (~2168), order preserved,
  idle-flush rescheduled via tracked `_flush_task`. `suppress(Exception)`-
  wrapped so a carry failure can't be misread as a reconnect failure.
- **L2 — corpse-flush suppression.** `_flush_soon`/`_drain_notifications`
  early-return when `_closed`; `close()` cancels the tracked `_flush_task`.
- **L3 — session-level notify parking.** `api_notify` failure tail appends
  `{text, urgent, ts}` to `sess["notify_parked"]` (bounded 20, drop-oldest)
  and returns `parked: true`. `_drain_notify_parked` delivers urgent-first
  (stable sort), re-parking remainder on mid-drain failure. Drained at
  pump start, after each successful reconnect, and on any successful
  `api_notify` (spec-plus: covers providers that never reconnect).
- **L4 — observability only.** INFO logs: resumption-handle change in
  `events()` (~5650), `context rotate — closing provider` in
  `_context_rotate_when_idle`, and `client audio silent %.0fs — Gemini
  1008 inactivity expected` in `browser_to_provider` (bounded 30s
  `ws.receive`, gated to `GeminiLiveProvider`, once per gap, **no silence
  injection**).

## Gates (this worktree, ada-voice `.venv` python 3.12)

- `python3 scripts/tool-lint.py` — clean (68 pre-existing warnings).
- `.venv/bin/python -m pytest tests/ -x -q` — **2239 passed, 8 skipped,
  33 subtests** (289s).
- `pytest tests/test_notify_durability.py` — 17/17 pass (was 16/17 on the
  stranded branch due to the type-name bug).

## Deploy — NOT done in-session (blocked, auto-cards remainder)

Spec says "deploy-ada.sh on idc03", but `deploy-ada.sh` ff-merges
`origin/main` on idc03 and this branch cannot reach `origin/main`
in-session: dispatch rules forbid pushing. Identical to attempt 1 and the
speaker-quarantine precedent — deploy becomes a spec_coverage remainder
once merge-sweep lands `acfcf6a`.

## How to verify (post-merge/deploy)

- `git log --oneline origin/main` contains `acfcf6a` (or its merge).
- `pytest tests/test_notify_durability.py -x -q` → 17 passed.
- Live: journal shows `carried N pending notify note(s) across provider
  swap`, `context rotate — closing provider` before `provider stream
  ended`, `resumption handle updated` on handle changes,
  `client audio silent …s — Gemini 1008 inactivity expected` on >120s PCM
  gaps; `/api/notify` during a flap returns `"parked": true` and the note
  lands after reconnect (urgent first).

## spec_coverage

    spec_coverage:
      - item: "L1 — carry OLD provider's _pending_notifications into new_provider on swap, preserve order, reschedule _flush_soon"
        status: done
        note: "_carry_pending_notifications + call site in provider_to_browser swap block (pwa_server.py ~2168); CarryOverTests"
      - item: "L2 — _flush_soon/_drain_notifications early-return when _closed (or cancel flush task in close())"
        status: done
        note: "both guards + _flush_task tracked/cancelled in close() (realtime_provider.py ~5513,5527,5568,6849); CorpseFlushTests"
      - item: "L3 — api_notify parks {text,urgent,ts} to sess['notify_parked'] (bounded ~20, drop-oldest); provider_to_browser drains urgent-first after each successful (re)connect"
        status: done
        note: "park in api_notify failure tail (~3364); _drain_notify_parked urgent-first + re-park; drained at pump start, post-reconnect, and on any successful notify; ParkedDrainTests + ApiNotifyParkingTests"
      - item: "L4(i) — INFO log on session_resumption_update handle change/first-per-session"
        status: done
        note: "events() ~5650 'resumption handle updated resumable=%s', change-only; test fixed to LiveServerSessionResumptionUpdate"
      - item: "L4(ii) — INFO log in _context_rotate_when_idle when rotate actually closes provider"
        status: done
        note: "~4395 guarded by not _closed; assertLogs test"
      - item: "L4(iii) — INFO log in browser_to_provider on client PCM silence >120s; DO NOT inject silence audio"
        status: done
        note: "bounded ws.receive(30s) + _check_client_audio_silence gated to GeminiLiveProvider; log-only; unit-tested"
      - item: "Tests (tests/, provider-events mock style): carry-over, corpse flush, parked drain urgent-first, new log lines"
        status: done
        note: "tests/test_notify_durability.py — 17 tests; assertLogs style (caplog doesn't reach IsolatedAsyncioTestCase)"
      - item: "Deploy per repo AGENTS.md: tool-lint + pytest green, then deploy-ada.sh on idc03"
        status: not-done
        note: "gates green in-session; deploy impossible — deploy-ada.sh ff-merges origin/main and acfcf6a is only on the dispatch branch until merge-sweep lands it; needs deploy-only remainder dispatch"

## lessons

- "google-genai 2.24.0 names the resumption event type LiveServerSessionResumptionUpdate (not SessionResumptionUpdate) — tests that construct genai types must match the deployed SDK version; the merge gate runs on a different env than the authoring one."
- "provider_to_browser's reconnect except-block treats ANY raise after `provider_ref[0] = new_provider` as a reconnect failure — wrap post-swap helpers in suppress(Exception)."
- "asyncio.wait_for raises asyncio.TimeoutError on <=3.10 and builtin TimeoutError on 3.11+ — catch the tuple when bounding ws.receive across host python versions."
- "caplog pytest fixtures don't reach unittest.IsolatedAsyncioTestCase methods — use self.assertLogs/assertNoLogs for log-line tests in this suite's style."
- "A parked-notify drain needs THREE triggers to be durable: post-reconnect, at pump start (initial connect gap), and on any successful notify."
