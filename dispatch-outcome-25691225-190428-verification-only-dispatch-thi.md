# Dispatch outcome — ada-voice-prod-deploy-gate-c9a48b (verification-only)

Date: 2026-12-25 (UTC+7). Card: `ada-voice-prod-deploy-gate-c9a48b` — carries the
`deploy: {target: ada-voice-prod}` gate (OPS-1116). This dispatch verified state
only; no deploy script was run, no unit was restarted, nothing was pushed.

## Headline finding

**The ada-voice prod deploy already ran today at ~19:01–19:02 +07.** All seven
prod units on idc03 have `ActiveEnterTimestamp` newer than the 10:23 threshold,
and the idc03 checkout is already at `origin/main` tip `155c6039`. The deploy
gate request `deploy-ada-voice-prod-deploy-gate-c9a48b` should be **held or
aborted** — approving it would re-run an already-completed deploy.

## Verification evidence

1. **idc03 checkout** — `cd ~/CascadeProjects/ada-voice && git log --oneline -1`
   → `155c603 fix(storm-breaker): usage errors and confirm-gate denials never
   trip the circuit`; `git status --short` clean; `git rev-parse origin/main` →
   `155c6039f057f6abe362b7e7e60b2a560b7e757b`. HEAD == origin/main tip (expected
   c92da94 or later; origin/main was 95204b1 at filing — now 7 commits ahead).
2. **Ancestry** — `git merge-base --is-ancestor acfcf6a origin/main` → yes;
   `git merge-base --is-ancestor c92da94 origin/main` → yes (and c92da94 is an
   ancestor of the idc03 checkout HEAD). Notify-durability L1–L4 + prime fix are
   merged and deployed.
3. **Gates** — `python3 scripts/tool-lint.py` → clean (74 declared, cap 116,
   68 warnings). origin/main code changed since 95204b1
   (`backend/tool_runner/common.py`, `backend/tools.d/kanban.py`,
   `tests/test_kanban.py`, `tests/test_tool_runner.py` + docs), so pytest was
   run in this worktree (HEAD == origin/main) via the canonical venv:
   `2259 passed, 5 skipped, 137 warnings, 33 subtests passed in 249.45s`.
4. **Unit restart timestamps (idc03, `systemctl --user show <unit>
   -p ActiveEnterTimestamp --value`)** — ALL newer than 2026-12-25 10:23:
   - ada-ha-tony        Fri 2026-12-25 19:01:15 +07
   - ada-ai-kraut       Fri 2026-12-25 19:01:50 +07
   - ada-tg-relay-kk    Fri 2026-12-25 19:02:20 +07
   - ada-tg-relay-mn    Fri 2026-12-25 19:01:50 +07
   - ada-kk             Fri 2026-12-25 19:02:20 +07
   - ada-line-relay     Fri 2026-12-25 19:01:15 +07
   - ada-tg-relay       Fri 2026-12-25 19:01:15 +07
5. **Health** — `curl http://127.0.0.1:8002/api/health` on idc03 →
   `{"ok":true, ... "active_sessions":0, "degraded":false}`. No live /ws
   sessions at check time; the deploy's own drain already handled any that
   existed at 19:01.

## Result

Deploy target `ada-voice-prod` is **already at origin/main `155c6039` with all
units restarted ~19:01 +07 and health green**. No further action needed from
deploy-preflight; recommend aborting/holding the gate request rather than
approving a redundant deploy.

spec_coverage:
  - item: "1. ssh idc03: record checkout HEAD + git status (expected c92da94 or later)"
    status: done
    note: "idc03 HEAD = 155c6039 == origin/main tip; status clean; later than c92da94"
  - item: "2. Confirm acfcf6a + c92da94 are ancestors of origin/main"
    status: done
    note: "both merge-base checks pass; notify-durability L1-L4 + prime fix merged"
  - item: "3. Gates: tool-lint always; pytest only if origin/main changed since 95204b1"
    status: done
    note: "tool-lint clean; code did change since 95204b1 so pytest ran: 2259p/5s/33sub green"
  - item: "4. Unit ActiveEnterTimestamp check — flag if deploy already ran"
    status: done
    note: "all 7 units restarted 19:01-19:02 +07 > 10:23 threshold — deploy already ran"
  - item: "5. curl :8002/api/health — record active_sessions"
    status: done
    note: "ok:true, active_sessions:0, degraded:false"

## Deliverables

- This outcome doc (committed in the dispatch worktree; merge-sweep owns
  landing — no push per dispatch rules).
- Card comms updates posted to `ada-voice-prod-deploy-gate-c9a48b`.

## How to verify

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'` → 155c6039.
- `ssh idc03 'systemctl --user show ada-ha-tony -p ActiveEnterTimestamp --value'`
  → 2026-12-25 19:01:15 +07.
- `ssh idc03 'curl -s http://127.0.0.1:8002/api/health'` → ok:true.

lessons:
  - "Deploy-gate verification cards can arrive after the deploy already ran — always check unit ActiveEnterTimestamp vs the filing threshold before assuming a deploy is pending."
  - "When the dispatch worktree HEAD already equals origin/main tip, running pytest here with the canonical checkout's .venv is a faithful proxy for the deploy gates."
  - "idc03 origin/main ref and checkout HEAD move together after deploy-ada.sh; rev-parse origin/main on the host confirms the deployed commit."
