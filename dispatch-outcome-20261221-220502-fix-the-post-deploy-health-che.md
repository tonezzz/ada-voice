# Dispatch outcome — fix-jev-retrain-post-deploy-health-check-715d1d

## What changed

`scripts/jev-retrain.sh` line 59 ([4/5] deploy): replaced the racy
`sleep 12 && curl -s $SERVE_URL/health` tail of the remote deploy command
with a bounded readiness wait:

```
curl -fsS --connect-timeout 2 --max-time 5 --retry 15 --retry-delay 2 --retry-connrefused $SERVE_URL/health
```

Root cause of the 2026-12-20 idc02 failure: `serve-jev-student.py` loads
the checkpoint at module import (lines 9–10) before FastAPI/Uvicorn binds
`/health`, so the service needed ~15s+ to come up after
`systemctl --user restart`. The fixed 12s sleep expired first, curl exited
7 (connrefused), ssh propagated 7, and `jev-retrain.service` failed even
though `jev-student` was healthy seconds later.

New behavior:

- Retries connrefused/connect-timeout/5xx for up to 15 retries at 2s delay
  (~105s worst case) — covers slow model load on tony-omen.
- `curl -f` fails on non-2xx; if `/health` never returns 200 the remote
  command exits nonzero, ssh propagates it, and `set -euo pipefail` still
  fails the unit — the "fail if never up" requirement is preserved.
- On success it prints the `/health` JSON body (same as before).

Shell-only change; no systemd unit touched. One file, one line.

## Verification

- `bash -n scripts/jev-retrain.sh` — OK.
- shellcheck — not installed on this host (`command -v shellcheck` empty);
  skipped per "if available".
- Live curl semantics test (local curl 8.5.0, same flags):
  - connrefused port: 4 attempts over ~3s, exit 7 — bounded failure works.
  - delayed `python3 -m http.server` (binds at t+3s): curl retried through
    connrefused then returned exit 0 — retry-then-success path works.
- Full retrain NOT run (spec: only with separate approval). The change is
  confined to the post-restart health probe; steps [1/5]–[3/5] untouched.

## Post-merge step (NOT done here — needs operator/merge-sweep)

After this branch merges to `main`, run on idc02:

```
cd ~/CascadeProjects/ada-voice && git pull --ff-only
```

so the weekly `jev-retrain.timer` picks up the fixed script. Cannot be done
from this dispatch worktree (no push/merge allowed; idc02 checkout is
outside the worktree). Next scheduled fire: Sunday 05:00 +07.

## spec_coverage

```yaml
spec_coverage:
  - item: "Replace fixed 12s sleep + single curl with bounded readiness wait (curl --retry or shell loop)"
    status: done
    note: "scripts/jev-retrain.sh:59 now uses curl --retry 15 --retry-delay 2 --retry-connrefused (commit cf667f5)"
  - item: "Deploy succeeds only after /health returns 200"
    status: done
    note: "curl -f + retry on transient errors; verified retry-then-200 path locally"
  - item: "Still fails if the service never comes up"
    status: done
    note: "bounded ~105s worst case; nonzero curl/ssh exit propagates through set -e"
  - item: "Shell-only change in scripts/jev-retrain.sh; no unit changes"
    status: done
    note: "1-line diff, one file; no .service/.timer touched"
  - item: "Verify with bash -n and shellcheck if available"
    status: done
    note: "bash -n clean; shellcheck not installed on host; curl flags exercised live"
  - item: "After merge, git pull --ff-only ~/CascadeProjects/ada-voice on idc02"
    status: not-done
    note: "requires merge first; dispatch worktree cannot push/merge or touch idc02 — flagged as post-merge step above and in card comms"
  - item: "Do not run the full retrain just for verification"
    status: done
    note: "not run; respected"
```

## Lessons

- `serve-jev-student.py` loads the HF checkpoint at import time, so
  `/health` readiness == full model load; any fixed sleep shorter than
  cold-load time races. Always poll `/health` after `systemctl --user
  restart` for this service.
- `curl --retry-connrefused` (curl ≥7.52) is the clean shell-only readiness
  primitive here; `--retry` alone does NOT retry connrefused.
- The deploy ssh one-liner in jev-retrain.sh interpolates `$SERVE_URL`
  locally before ssh — keep curl flags free of `$`/quotes when editing it.
