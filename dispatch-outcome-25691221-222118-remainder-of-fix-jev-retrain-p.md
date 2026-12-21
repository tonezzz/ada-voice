# Dispatch outcome — fix-jev-retrain-post-deploy-health-check-715d1d-spec-gap

Card: `fix-jev-retrain-post-deploy-health-check-715d1d-spec-gap` (remainder)
Parent: `fix-jev-retrain-post-deploy-health-check-715d1d`
Branch: `dispatch/25691221-222118-remainder-of-fix-jev-retrain-p`

## What this dispatch covered

The parent dispatch (20261221-220502) implemented the bounded `/health`
readiness wait in `scripts/jev-retrain.sh` (commit `cf667f5d`, merged to
`origin/main` as `5019808a`) and declared exactly one uncovered spec item:

- **After merge, `git pull --ff-only ~/CascadeProjects/ada-voice` on idc02**

## What was done

1. Verified the fix is on `origin/main`:
   `git merge-base --is-ancestor cf667f5d origin/main` → true; tip is the
   merge commit `5019808a`.
2. On idc02, `~/CascadeProjects/ada-voice` was at `dddeebc` (clean tree).
   Ran `git pull --ff-only` → fast-forwarded `dddeebc..5019808`, picking up
   `scripts/jev-retrain.sh` plus two dispatch-outcome docs and one job
   trail yml.
3. Verified on idc02:
   - `scripts/jev-retrain.sh:59` carries the bounded wait
     (`curl -fsS --connect-timeout 2 --max-time 5 --retry 15
     --retry-delay 2 --retry-connrefused $SERVE_URL/health`); zero
     remaining `sleep 12` occurrences.
   - `jev-retrain.timer` armed: next fire **Sun 2026-12-27 05:00:00 +07**.
   - `jev-student` healthy: `curl http://tony-omen.taila0626a.ts.net:8780/health`
     → `{"ok":true,"model":"jev-student-distilmulti","thr":0.3}`.
   - Cleared the stale `failed` state left by the 2026-12-20 race
     (`systemctl --user reset-failed jev-retrain.service`); unit now
     `inactive`, so the old exit-code-7 result no longer shows as failed.

No code changes in this worktree — the deliverable is the idc02 checkout
update plus this outcome doc. The full retrain was NOT run (spec:
only with separate approval); the next scheduled fire is the live test.

## spec_coverage

```yaml
spec_coverage:
  - item: "Replace fixed 12s sleep + single curl with bounded readiness wait (curl --retry or shell loop)"
    status: done
    note: "scripts/jev-retrain.sh:59 — curl --retry 15 --retry-delay 2 --retry-connrefused (parent commit cf667f5d, merged 5019808a)"
  - item: "Deploy succeeds only after /health returns 200"
    status: done
    note: "curl -f + bounded retry; verified live on idc02 — script now carries the fix"
  - item: "Still fails if the service never comes up"
    status: done
    note: "~105s worst-case bound; nonzero curl/ssh exit propagates via set -euo pipefail (parent verification)"
  - item: "Shell-only change in scripts/jev-retrain.sh; no unit changes"
    status: done
    note: "1-line diff, one file; no .service/.timer touched"
  - item: "Verify with bash -n and shellcheck if available"
    status: done
    note: "parent dispatch: bash -n clean; shellcheck not installed; curl semantics exercised live"
  - item: "After merge, git pull --ff-only ~/CascadeProjects/ada-voice on idc02"
    status: done
    note: "THIS DISPATCH: idc02 fast-forwarded dddeebc -> 5019808 via git pull --ff-only; fix confirmed live in checkout"
  - item: "Do not run the full retrain just for verification"
    status: done
    note: "not run; next scheduled fire Sun 2026-12-27 05:00 +07 is the live test"
```

## Lessons

- `git pull --ff-only` spec-gap items on remote checkouts are doable from
  dispatch via plain `ssh <host>` — no worktree file access needed.
- After an ff-pull lands a fix, also `systemctl --user reset-failed` the
  unit that recorded the old failure, or stale `failed` state keeps
  tripping monitors (same as prior jev-retrain dispatches).
- Confirm the timer is still armed after the pull
  (`systemctl --user list-timers`) — cheap sanity that the next fire
  picks up the fixed script.
