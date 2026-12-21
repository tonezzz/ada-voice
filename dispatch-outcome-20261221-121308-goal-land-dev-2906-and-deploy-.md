# dispatch outcome — land DEV-2906 + deploy ada-voice main to ada-ha-tony@idc03

Card: ops-deploy-ada-ha-tony-20261221
Date: 2026-12-21

## What changed / result

- **DEV-2906 landed on origin/main.** Verified `origin/dispatch/25691221-111731-repro-evidence-mddb-ops-11025-`
  (tip `525f842`, fix commit `010c155e` — phantom re-voice may invoke the backing tool,
  `_PROMISE_CLAIM_RE` + `_revoice_in_flight` persistence + DEVIN_INSTRUCTIONS/KANBAN parity).
  Branch was based directly on `origin/main` `548a0e1`, so the merge was a clean fast-forward.
  Pushed `548a0e1..525f842` to `https://github.com/tonezzz/ada-voice.git` `main`
  (origin's pushurl points at the ada-pi repo — pushed to the fetch URL explicitly).
- **Regression + full suite clean.** `tests/test_provider_events.py` 64 passed;
  full suite `2130 passed, 8 skipped` (~5m41s); `scripts/tool-lint.py` clean (68 warnings).
- **Both fixes confirmed on origin/main:** `010c155e` (DEV-2906), `f98aa302` + `548a0e15` (ADA-2900
  CMS-plane :11027 timeout + circuit breaker) — all ancestors of `origin/main` @ `525f842`.
- **Deployed to idc03.** Ran canonical `~/.local/bin/deploy-ada.sh` on idc03 with
  `ADA_SERVICES="ada-ha-tony"` (card scope = ada-ha-tony only, not the whole fleet):
  checkout `f7bc3bb -> 525f842`, on-host gates re-ran clean (tool-lint + 2138 passed),
  no live /ws sessions to drain, `ada-ha-tony.service` restarted and active.
- **Health verified:** `GET https://idc03.taila0626a.ts.net/api/health` → HTTP 200,
  `conversation_memory` present with `errors:{}`, `memory_banks.bank_count=25`,
  `degraded:false`, `active_sessions:0`.
- **Startup clean:** journalctl since restart shows normal uvicorn startup on 127.0.0.1:8002,
  tools.d loaded 36 tools, ha event recorder subscribed — zero warnings/errors/tracebacks.
- **Comms:** progress + outcome posted on `ops-deploy-ada-ha-tony-20261221`;
  landing confirmations posted on `ada-voice-phantom-write-claim-thai-dispatch-20261221`
  (DEV-2906) and `ada-memory-search-cms-plane-circuit-breaker` (ADA-2900).

## How to verify

- `git ls-remote https://github.com/tonezzz/ada-voice.git main` → `525f8422...`
- `git merge-base --is-ancestor 010c155e origin/main` and `... f98aa302 origin/main`
- `curl -s https://idc03.taila0626a.ts.net/api/health` → `"ok":true`, `bank_count:25`
- `ssh idc03 'systemctl --user is-active ada-ha-tony && journalctl --user -u ada-ha-tony --since "12:26" | grep -icE "error|traceback"'` → active, 0

spec_coverage:
  - item: "Verify DEV-2906 branch, run phantom-claim/revoice regression + full suite, merge into ada-voice main"
    status: done
    note: "ff-merge 548a0e1..525f842 pushed to origin/main; 64/64 provider-events tests, 2130 passed full suite, tool-lint clean"
  - item: "Confirm ADA-2900 (f98aa302/548a0e15) and DEV-2906 (010c155e) on origin/main"
    status: done
    note: "all three SHAs verified ancestors of origin/main @ 525f842"
  - item: "idc03: pull main in ada-ha-tony checkout, restart ada-ha-tony.service, verify /api/health 200 + healthy conversation_memory + 25 banks"
    status: done
    note: "deploy-ada.sh ADA_SERVICES=ada-ha-tony: f7bc3bb->525f842, service active, health 200 bank_count=25 degraded:false"
  - item: "journalctl clean startup; comment on DEV-2906 and ADA-2900; close"
    status: done
    note: "no warnings/errors post-restart; comments posted on both source cards; ops card gets final comms from this dispatch"

lessons:
  - Worktree origin pushurl can point at a different repo (ada-pi) than fetch (ada-voice) — push with the explicit https URL, never bare `git push origin`.
  - `deploy-ada.sh` honors `ADA_SERVICES` — card-scoped deploys (single unit) still get snapshot+ff+gates+drain+verify for free.
  - `/api/health` returns 502 for ~7s while uvicorn finishes startup after restart — retry before declaring failure.
  - No `.venv` in fresh dispatch worktrees; reuse `~/CascadeProjects/ada-voice/.venv/bin/python -m pytest` from the worktree cwd.
