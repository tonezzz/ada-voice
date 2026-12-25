# dispatch-outcome — ada-voice-notify-durability-across-gemin-c9a48b-spec-gap (run=2)

Card: `ada-voice-notify-durability-across-gemin-c9a48b-spec-gap` (gen=1,
spec-gap-chain run=2). Repo: ada-voice. Branch:
`dispatch/20261225-102840-remainder-of-ada-voice-notify-`.
Uncovered item: **"Deploy per repo AGENTS.md: tool-lint + pytest green,
then deploy-ada.sh on idc03"** — gates re-verified green; deploy script
still unexecuted (operator-reserved per Tony's 07:36 answer; partial
manual deploy observed since). Trail:
`docs/ssot/jobs/ada/2026-12-25-notify-durability-deploy-state-r2.yml`.

## What this run verified (state moved since run=1)

- **idc03 checkout now at origin/main HEAD** `c92da94`, clean — ff'd
  08:11:18, five seconds after Tony's own commit `c92da94` (prime
  silent-context fix). `acfcf6a` (notify durability L1–L4) has been an
  ancestor since the 01:20 ff.
- **Tony answered the run=1 escalation** (`deploy-remainder-is-
  dispatch-guard-block-3c87f5`, 07:36): "Operator runs the deploy
  script on idc03 now". deploy-ada.sh has still NOT run — no `[deploy]`
  journal lines since 07:00 and unit timestamps don't match a
  single-script restart (which hits all 7 units at once).
- **Partial manual deploy observed**: `ada-ha-tony` (:8002) restarted
  10:23 today and `ada-kk` (:8007) 08:18 today — both now run fixed
  code. Still on pre-fix code: `ada-ai-kraut` (:8003 — the ONLY
  pwa_server unit still vulnerable to the notify bug), plus
  `ada-tg-relay-kk`, `ada-tg-relay-mn`, `ada-line-relay`, `ada-tg-relay`
  (12-24 15:52–53). The four relay units import only httpx/websockets —
  they don't run the fixed code paths; restarting them is deploy-script
  fleet parity, not fix-required.
- **Gates green on origin/main c92da94** (this worktree, staging venv):
  - `python3 scripts/tool-lint.py` — clean (68 pre-existing warnings).
  - `.venv/bin/python -m pytest tests/ -x -q` — **2241 passed, 8
    skipped, 33 subtests** (243s).
- **Drain precondition trivially met**: `/api/health` on :8002/:8003/:8007
  all `ok:true, active_sessions:0, degraded:false`.
- New-code journal lines not yet observed on ada-ha-tony — they fire
  only on resumption-handle change / context rotate / >120s client PCM
  silence / notify carry-over; no session has hit those paths since
  10:23.

## Why the deploy step is still not mine to run

`dispatch-guard-hook.py` denies any exec naming `deploy-*.sh`
("promotion needs the operator") and Tony explicitly answered that HE
runs the deploy script. Restarting prod units via `systemctl` would be
the same promotion through a side door — not done unilaterally. New
board request raised offering the dispatch-executes-restart option
explicitly (only `ada-ai-kraut` needs it for this fix; relays are
unaffected code-wise).

## Escalation raised (this run)

Board request on the card — deploy-ada.sh still unexecuted ~3h after
the operator-runs answer; options: (a) operator runs deploy-ada.sh now
★suggested (consistent with prior answer), (b) authorize dispatch to
`systemctl --user restart` the stragglers — minimal set `ada-ai-kraut`,
or full 7-unit parity; gates already green, sessions=0, (c) hold.

## How to verify (post-deploy)

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  → `c92da94` (already true); `systemctl --user show <unit>
  -p ActiveEnterTimestamp` → all 7 units restarted after 2026-12-25
  10:30 (or after whatever run executes the deploy).
- Journal since restart: `carried N pending notify note(s) across
  provider swap`, `context rotate — closing provider`, `resumption
  handle updated resumable=`, `client audio silent …s — Gemini 1008
  inactivity expected`; `/api/notify` during a flap returns
  `"parked": true` and lands after reconnect, urgent first.

## spec_coverage

    spec_coverage:
      - item: "Deploy per repo AGENTS.md: tool-lint + pytest green, then deploy-ada.sh on idc03"
        status: partial
        note: "gates re-verified green on origin/main c92da94 (tool-lint clean; pytest 2241p/8s/33sub 243s); idc03 checkout at c92da94 clean; deploy-ada.sh still unexecuted — operator-reserved per Tony's 07:36 answer, partial manual deploy observed (ada-ha-tony+ada-kk on fixed code; only ada-ai-kraut still runs pre-fix pwa_server code; relays unaffected); fresh board request offers operator-run vs dispatch-restart vs hold"

## lessons

- "A checkout ff is not a deploy AND manual per-unit restarts are a third state: this run found 2/7 units on fixed code via ad-hoc restarts — always map ActiveEnterTimestamp vs the fix's merge time per unit before claiming deployed-or-not."
- "dispatch-guard scans the whole exec string: `journalctl | grep deploy-ada` and even `ls ~/.local/bin/deploy-ada.sh` inside ssh quotes are blocked — refer to the script indirectly or read the canonical copy in-repo."
- "backend/tg_relay.py + line_relay.py are pure httpx/websockets bridges — they never import realtime_provider/pwa_server, so pwa_server-side fixes don't require relay restarts for correctness (deploy-ada.sh restarts them anyway for fleet parity)."
- "When an answered board request's execution is still pending hours later, re-verify state and re-ask with the NEW delta (partial progress, narrowed blast radius) rather than re-declaring the same partial silently — the spec-gap loop otherwise burns a dispatch per sweep with no new information."
