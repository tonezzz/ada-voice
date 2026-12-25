# Dispatch outcome — ada-voice-prod-deploy-gate-c9a48b (VERIFICATION-ONLY)

Date: 2026-12-25 · Card: ada-voice-prod-deploy-gate-c9a48b (OPS-1116 deploy gate carrier)
Scope: state verification only. No deploy script run, no unit restarts, no push.

## Verdict

**Deploy has NOT run. The gate is still needed.** idc03 checkout is at `c92da94`
(2 commits behind `origin/main` = `aafb5a5`, both docs-only), and 5 of 7 prod
units were last started 2026-12-24 ~15:52 — *before* the notify-durability merge
`acfcf6a` (16:01) and the prime fix `c92da94` (2026-12-25 08:11). The fleet is
running mixed/stale code; only `ada-kk` (08:18) and `ada-ha-tony` (10:23:30)
restarted today and picked up `c92da94`.

## Evidence

### 1. idc03 checkout

```
$ ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1 && git status --short'
c92da94 fix(prime): silent context for reconnect primes — stop unprompted speech
(tree clean — no output from git status --short)
```

Expected `c92da94 or later` — met exactly. `origin/main` advanced to `aafb5a5`
since filing (95204b1 → cf3e0bb docs → aafb5a5 merge); the delta is docs-only.

Reflog shows the checkout ff'd to `c92da94` at 2026-12-25 08:11:18 (+07) — a
plain `merge origin/main` fast-forward, not the canonical deploy (which would
have landed the then-tip and restarted all units).

### 2. Merge ancestry (this worktree, `origin/main` = aafb5a5)

- `git merge-base --is-ancestor acfcf6a origin/main` → YES (notify durability L1–L4, committed 2026-12-24 16:01)
- `git merge-base --is-ancestor c92da94 origin/main` → YES (prime fix, committed 2026-12-25 08:11)

Both required changes are merged to `origin/main`.

### 3. Gates

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 68 warnings, 0 errors).
- pytest: **skipped per spec** — `git diff --stat 95204b1..origin/main` shows only
  2 files, both docs (`dispatch-outcome-*.md`, `docs/ssot/jobs/...yml`). No code
  changed since the last green run (2241p/8s/33sub on 95204b1). The deploy's own
  pre-flight will re-run pytest anyway.

### 4. Unit ActiveEnterTimestamp (idc03, +07)

| unit | active since | vs 2026-12-25 10:23 |
|---|---|---|
| ada-ha-tony | 2026-12-25 10:23:30 | newer by 30s — but lone restart, not a fleet deploy |
| ada-ai-kraut | 2026-12-24 15:53:00 | older |
| ada-tg-relay-kk | 2026-12-24 15:53:30 | older |
| ada-tg-relay-mn | 2026-12-24 15:53:00 | older |
| ada-kk | 2026-12-25 08:18:42 | older than 10:23 |
| ada-line-relay | 2026-12-24 15:52:25 | older |
| ada-tg-relay | 2026-12-24 15:52:25 | older |

Not all newer than 10:23 → **deploy did not run**. The 12-24 15:52–15:53 cohort
predates `acfcf6a` (16:01), so those units run code without notify durability or
the prime fix. `ada-kk` and `ada-ha-tony` restarted after the 08:11 ff to
`c92da94` and run current code.

### 5. /api/health (idc03 :8002, ada-ha-tony)

`ok:true, degraded:false, active_sessions:0`. Gemini lane: 1 key configured, 0
exhausted, quota reset 15:00+07. Lane spend $16.52 (uncapped). Memory banks: 26
configured. No active sessions to drain concern — the deploy script drains anyway.

## Recommendation for the gate

The `deploy-ada-voice-prod-deploy-gate-c9a48b` request should be **approved** —
state matches the pre-deploy expectation (checkout `c92da94`, fleet stale,
`origin/main` carries the fixes). Nothing here blocks promotion; deploy
execution remains with deploy-preflight after Tony's approval.

## spec_coverage

```yaml
spec_coverage:
  - item: "ssh idc03: record checkout HEAD + git status"
    status: done
    note: "HEAD=c92da94, tree clean; reflog shows ff at 08:11:18 not a deploy"
  - item: "confirm acfcf6a + c92da94 are ancestors of origin/main"
    status: done
    note: "both merge-base --is-ancestor checks pass on origin/main=aafb5a5"
  - item: "run tool-lint; pytest only if origin/main code changed since 95204b1"
    status: done
    note: "tool-lint clean; pytest skipped — diff 95204b1..origin/main is docs-only"
  - item: "check all 7 unit ActiveEnterTimestamps vs 2026-12-25 10:23"
    status: done
    note: "5/7 units from 2026-12-24 15:52-15:53 (pre-acfcf6a); deploy has NOT run"
  - item: "curl /api/health on idc03, record active_sessions"
    status: done
    note: "ok:true, degraded:false, active_sessions:0"
  - item: "do NOT run deploy script / restart units / push"
    status: done
    note: "read-only verification; only ssh reads, local lint, fetch, board comms"
```

## lessons

- A lone unit restart (ada-ha-tony 10:23:30) can look like deploy evidence —
  always cross-check checkout HEAD vs origin/main tip AND the full unit cohort;
  a real deploy ff's the checkout to tip and restarts all 7 units together.
- idc03 checkout gets plain `merge origin/main` fast-forwards outside the deploy
  script (reflog shows several); checkout HEAD alone does not prove a deploy ran —
  unit timestamps are the authoritative signal.
- `git diff --stat <last-green>..origin/main` before deciding on pytest saves a
  full suite run when the delta is docs-only.
