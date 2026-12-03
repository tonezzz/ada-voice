# dispatch outcome — command-lane-systemone-backoff

Card: `command-lane-systemone-backoff` — circuit breaker / failure backoff
around `command_lane._systemone` callers after the 2026-12-02 storm
(ada-dev on tony-omen fired ~450 calls/30min into a saturated max-2
open-jev 4b; every call 429'd; fail-soft per call but no failure memory).

## What changed

- `backend/command_lane.py` — per-backend circuit breaker inside
  `_systemone`, so `classify()` and `pick_entity()` (and any future
  caller) are covered:
  - Counted failures: HTTP 429/5xx plus transport errors (`OSError` —
    URLError, socket timeouts, conn refused/reset). Other 4xx and
    malformed bodies mean the backend answered → neither count nor reset.
  - After `ADA_COMMAND_LANE_BREAKER_TRIP` (default 3) consecutive counted
    failures, calls to that URL are suppressed for a cooldown that
    doubles per trip: base `ADA_COMMAND_LANE_BREAKER_S` (60s) up to
    `ADA_COMMAND_LANE_BREAKER_MAX_S` (300s); absolute ceiling 3600s.
  - 429 `Retry-After` (delta-seconds or HTTP-date) extends the window.
  - Cooldown expiry admits exactly ONE half-open probe (lease-based
    `probe_until` = timeout+30s, so a probe that never reports can't
    wedge the lane); success pops state entirely, failure re-trips with
    the next-longer cooldown. Concurrent callers stay suppressed.
  - Suppression logs once per window (`in cooldown` info) plus a
    `circuit OPEN` warning per trip. Fail-soft preserved: suppressed or
    failed calls return None; nothing raises.
  - `reset()` now actually clears breaker state (test hook).
- `tests/test_command_lane.py` — new `BreakerTests` (10 tests):
  trip+suppress, success-resets-streak, expired-cooldown single probe +
  doubled re-trip, single-flight probe slot + lease self-heal,
  Retry-After honored, 400s never count, pick_entity shares the breaker,
  probe-success full reset, log-once-per-window, env knobs.
  `command_lane.reset()` added to setUp of lane-touching test classes.
- `.env.example` — breaker knobs + incident note.
- `docs/ssot/jobs/ada/2026-12-03-command-lane-systemone-backoff.yml` —
  SSOT job record.

## Result / verification

- `python3 -m pytest tests/test_command_lane.py` → **42/42 pass**
  (32 pre-existing + 10 new).
- Full suite `pytest tests/ -x -q` → **2070 passed, 8 skipped**.
- `python3 scripts/tool-lint.py` → clean; `py_compile` clean.
- **Live shadow run**: localhost stub `/v1/systemone` always answering
  429 (+Retry-After) driven through the real `probe()` path at ~3Hz
  for 18s with `BREAKER_S=3, TRIP=3, MAX_S=12`: 60 corpus rows written,
  only **5 real HTTP calls** reached the stub (3 to trip + 1 probe per
  window), cooldowns 3s→6s→12s exponential, max 1 call per window.
  Meets the done criteria.
- Success path unchanged: all pre-existing tests pass unmodified;
  `_systemone` returns the parsed answer identically and pops breaker
  state on success.

## Notes

- Timeout consideration from the card: default `ADA_COMMAND_LANE_TIMEOUT_S=8`
  left as-is — `.env.example` already documents that 4b lanes need ~60s;
  with the breaker a slow lane costs at most one probe per window.
  Recorded as an ops decision in the SSOT job, not a code change.
- Other `/v1/systemone` callers (trivial_gate L1, jev advisory,
  tool_runner bankq) have the same storm shape but were out of scope.
- Deploy: rides the normal `deploy-ada.sh` flow on merge — breaker is
  armed whenever the lane has a URL, no flag flip needed.

lessons:
- command_lane had module-level mutable state added late — `reset()` was
  a no-op stub "for parity"; once breaker state landed it had to become
  real and every lane-touching test needed it in setUp or failures leak
  across tests via the shared default URL.
- urlopen raises HTTPError (an OSError/URLError subclass) for 4xx/5xx —
  classify transport vs HTTP failures by checking HTTPError FIRST.
- A sticky "probe in flight" flag can wedge the breaker if the probe
  dies without recording; a lease timestamp (timeout+slack) self-heals.
- board-api /comment can return "write lock saturated — retry"; retry
  after the given retry_after_s instead of assuming failure.
