# Dispatch outcome — ops-deploy-ada-ha-tony-20261221 (attempt 2)

## Result

Deployed. `ada-ha-tony` on idc03 now runs `origin/main` @ `c601aa18`.

- DEV-2906 (`010c155e`, phantom_claim_revoice backing-tool fix) and ADA-2900
  (`f98aa302` + merge `548a0e15`, :11027 timeout + circuit breaker) were both
  already ancestors of `origin/main` — the dispatch branch
  `origin/dispatch/25691221-111731-repro-evidence-mddb-ops-11025-` had 0
  commits ahead, so no merge was needed; verified via
  `git merge-base --is-ancestor`.
- Attempt 1 produced no commits (branch head == base tip). This attempt's
  deliverable: fixed a date-bomb in `tests/test_market_quote.py` —
  `test_gold_returns_thai_and_spot` asserted `age_days == 0` against a
  hardcoded fixture date (21/12/2569 BE = 2026-12-21), which failed on the
  2026-12-22 rollover and would have hard-stopped the deploy pre-flight
  pytest gate. Froze `market.date.today()` to the fixture date via
  `_FixtureToday`. Committed `c601aa18`, pushed fast-forward to `main` and
  to the dispatch branch.
- Verification: phantom/revoice regression tests
  (`tests/test_provider_events.py`, `tests/test_cms_plane_circuit.py`) 75/75
  pass; full suite `pytest tests/ -x -q` = **2133 passed, 8 skipped**.
- Deploy on idc03: `~/CascadeProjects/ada-voice` was clean on `main`,
  `git pull --ff-only` (dddeebc..c601aa1), `systemctl --user restart
  ada-ha-tony.service` at 12:00:25 (+07). `active_sessions` was 0 before
  restart — no live calls cut.
- Health: `https://idc03.taila0626a.ts.net/api/health` → HTTP 200,
  `ok:true`, `degraded:false`, `bank_count:25`, `cm errors:{}`.
- Journal: clean startup — cache warm, 36 tools.d loaded, HA event
  recorder subscribed, "Application startup complete", no import/errors.
- Card comms posted on DEV-2906 (`ada-voice-phantom-write-claim-thai-
  dispatch-20261221`) and ADA-2900 (`ada-memory-search-cms-plane-circuit-
  breaker`); both cards already sit in column `done` — comments are the
  close-out trail.

## spec_coverage

  spec_coverage:
    - item: "Verify DEV-2906 branch, run phantom-claim/revoice regression tests + full suite, merge into main"
      status: done
      note: "Branch already fully merged (0 ahead); regression 75/75 + full suite 2133 pass; test date-bomb fix c601aa18 ff-pushed to origin/main"
    - item: "Confirm ADA-2900 (f98aa302/548a0e15) and DEV-2906 (010c155e) on origin/main"
      status: done
      note: "git merge-base --is-ancestor confirms all three commits on origin/main"
    - item: "idc03: pull main in ada-ha-tony checkout, restart ada-ha-tony.service, verify /api/health 200 + healthy conversation_memory + 25 banks"
      status: done
      note: "pulled dddeebc..c601aa1, restarted 12:00:25, health 200 ok:true bank_count:25 cm errors:{}"
    - item: "journalctl clean startup; comment on DEV-2906 and ADA-2900, close"
      status: done
      note: "journal clean (36 tools, startup complete, no errors); comments posted; both cards already in done column"

## How to verify

- `git merge-base --is-ancestor 010c155e origin/main` (and f98aa302, 548a0e15)
- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'` → c601aa18
- `curl -s https://idc03.taila0626a.ts.net/api/health` → ok:true, bank_count 25
- `ssh idc03 'journalctl --user -u ada-ha-tony --since "12:00"'` → clean startup

## Lessons

- Fixture dates in market_quote tests are absolute (BE->CE parse); any
  `age_days == 0` assertion is a date-rollover bomb — freeze `date.today()`
  in the test when the fixture is static.
- Deploy pre-flight `pytest -x -q` hard-stops on the first failure; a
  date-bomb test discovered only at deploy time costs a retry — run the
  full suite before pushing deploy-bound fixes.
- "Merge DEV-2906" cards can arrive after merge-sweep already landed the
  branch — always `git rev-list --count origin/main..<branch>` before
  re-doing merge work; the real remaining work may be deploy + a broken
  gate test.
