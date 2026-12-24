# dispatch-outcome — ada-voice-notify-durability-across-gemin-c9a48b-spec-gap

Card: `ada-voice-notify-durability-across-gemin-c9a48b-spec-gap` (gen=1
spec-gap remainder). Repo: ada-voice. Branch:
`dispatch/20261225-015022-remainder-of-ada-voice-notify-`.
Uncovered item delivered: **"Deploy per repo AGENTS.md: tool-lint +
pytest green, then deploy-ada.sh on idc03"** — verification half done,
execution half escalated to the operator (dispatch-guard blocked by
design).

## Verified state (the part a dispatch CAN do)

- **Fix is merged**: `acfcf6a` (L1–L4 notify durability) is on
  `origin/main` via merge `54555f9` (2026-12-24 16:03 +07); worktree
  HEAD = `ca807ab`.
- **idc03 checkout already carries it**: `~/CascadeProjects/ada-voice`
  on idc03 is clean at `950d767`; `git merge-base --is-ancestor
  acfcf6a HEAD` → yes. The ff (`4d1e8fe -> 950d767`, reflog
  2026-12-25 01:20:26 +07) was executed by dispatch
  `20261225-011856-remainder-of-ada-memory-contex` under a
  **checkout-only approval** — its outcome doc states "NOT restarted,
  approval covered checkout ff". The notify fix rode along; no service
  restart was in scope.
- **Prod still runs pre-fix code**: `ada-ha-tony`, `ada-line-relay`,
  `ada-tg-relay` last restarted **2026-12-24 15:52 +07** — before
  `acfcf6a` was even committed (16:01). Python loads code at start, so
  the running processes hold the old notify-loses-on-swap behaviour.
  Checkout is 4 commits behind `origin/main`, all docs-only.
- **Gates green on BOTH environments** (what deploy-ada.sh re-checks):
  - `python3 scripts/tool-lint.py` — clean (68 pre-existing warnings)
    in this worktree AND on the idc03 checkout.
  - `.venv/bin/python -m pytest tests/ -x -q` — **2240 passed, 8
    skipped, 33 subtests** (220s) on `origin/main` here; **2248
    passed, 33 subtests** (243s) on idc03's own checkout+venv. The
    deploy's pytest gate will not abort.
- **Deploy script healthy**: installed `~/.local/bin/deploy-ada.sh` on
  idc03 dated 2026-12-01; canonical `scripts/deploy-ada.sh` last
  changed `656851d` (2026-11-27) → installed copy post-dates the last
  canonical change, drift unlikely; the script self-checks and refuses
  loudly if wrong. Its SERVICES list
  (ada-ha-tony ada-ai-kraut ada-tg-relay-kk ada-tg-relay-mn ada-kk
  ada-line-relay ada-tg-relay) matches live active units; drain grace
  ADA_DRAIN_S=45s built in.
- `/api/health` on :8002 → `ok:true, active_sessions:0,
  degraded:false` (pre-fix but healthy).

## What could NOT be done in-session — and why

Running the deploy script is **structurally impossible from any
dispatch session**: `dispatch-guard-hook.py` (installed in every
dispatch worktree's `.devin/hooks.v1.json`) denies any exec command
naming `deploy-*.sh` — "promotion needs the operator". The escape
hatch needs `DISPATCH_GUARD_ALLOW=1` in the session env plus an
`approved-push` marker in the task dir; the env half is fixed at
session launch and is not set here. (The 2026-12-23
speaker-auto-learn deploy remainder ran the script in-session, but
that session predated the guard — the hook landed 2026-12-23 11:51
+07, after that dispatch started 08:32.)

The designed human-gated path also can't be reached from here:
`deploy-preflight.timer` on idc03 (every ~5 min) only fires for cards
carrying a top-level `deploy:{target:...}` block, and board-api admits
`deploy:` **only at /card create time** — `/card-set` refuses it and
`on_exists:queue` re-arms don't reach that code path. Neither the
parent card nor this one has the block; adding it needs a YAML edit on
the idc03 served checkout (operator territory, races the API flock if
done wrong).

## Escalation raised

Board request **`deploy-remainder-is-dispatch-guard-block-3c87f5`** on
this card (open — blocks auto-close until answered):

- options: (a) operator runs the deploy script on idc03 now ★suggested,
  (b) hand-add `deploy:{target:ada-voice-prod}` to the parent card YAML
  so deploy-preflight raises its approve gate, (c) hold deploy.
- Comms posted with the full state so Tony needs no recon.

If this session is resumed with an answer, act on it; if the deploy is
run by any lane, verify = idc03 checkout HEAD + `systemctl --user
is-active` on the 7 units + journal lines below.

## Trail

`docs/ssot/jobs/ada/2026-12-25-notify-durability-deploy-state.yml` —
deploy-state record with evidence + remaining steps.

Outcome doc + trail committed on the dispatch branch; not pushed
(merge-sweep owns landing).

## How to verify (post-deploy)

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  → `ca807ab` (or later); `systemctl --user is-active ada-ha-tony
  ada-ai-kraut ada-tg-relay-kk ada-tg-relay-mn ada-kk ada-line-relay
  ada-tg-relay` → 7× active.
- `curl http://127.0.0.1:8002/api/health` on idc03 → ok:true.
- Journal since restart: `carried N pending notify note(s) across
  provider swap`, `context rotate — closing provider`, `resumption
  handle updated resumable=`, `client audio silent …s — Gemini 1008
  inactivity expected`; an `/api/notify` during a flap returns
  `"parked": true` and lands after reconnect, urgent first.

## spec_coverage

    spec_coverage:
      - item: "Deploy per repo AGENTS.md: tool-lint + pytest green, then deploy-ada.sh on idc03"
        status: partial
        note: "gates verified green on origin/main AND on idc03's own checkout+venv (tool-lint clean; pytest 2240p local / 2248p idc03); deploy script execution is dispatch-guard-blocked by design — escalated via open request deploy-remainder-is-dispatch-guard-block-3c87f5 which holds this card until Tony picks run-it / deploy-preflight-block / hold"

## lessons

- "dispatch-guard-hook.py (installed 2026-12-23 11:51 +07) denies every exec naming deploy-*.sh — deploy-from-dispatch ended that day; the speaker-auto-learn deploy remainder (08:32 same day) only ran because it predated the hook. Deploy spec items now need the operator or a deploy:{target} card block."
- "deploy: is create-time-only on board-api (/card); /card-set and on_exists:queue can't add it to an existing card — deploy-preflight only sees cards born with the block."
- "A checkout ff is NOT a deploy: the 01:20 idc03 ff to 950d767 was a board-approved checkout-only sync for an unrelated memory job — services keep running pre-ff code until deploy-ada.sh's restart step. Always compare ActiveEnterTimestamp vs the fix's commit time before claiming 'deployed'."
- "When a spec item is impossible for the dispatch lane (guard-blocked), the honest spec_coverage is partial + an open board request naming the operator path — the request blocks auto-close, so nothing drops silently."
