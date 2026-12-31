# Dispatch outcome — ada-voice-land-chaba-mode-summary-deploy (attempt 3 / verify-only)

Date: 2027-01-01 · Card: ada-voice-land-chaba-mode-summary-deploy (OPS-1116 lane)
Parent fix card: ada-voice-chaba-mode-session-summary-wri-1c17d7 (OPS-3126 /
ADA-3238) — CHABA_MEMORY=1 guest lanes ran the full MDDB
summary/session-doc/candidate pass at session end and spammed
`KeyError: 'unknown or unassigned memory bank personal'` on ada-guest.service
(idc03 :8011).
Scope: land stranded commit bfe62e5b onto ada-voice origin/main. Deploy is
NOT this session's job — `deploy:{target: ada-voice-prod}` fires at review via
deploy-preflight. No deploy script, no push, no idc03 restarts (dispatch-guard).

## Result — already landed; this run verified

**No-op landing.** The fix is already on `origin/main`. Attempt 2
(`dispatch/20261231-001621-land-deploy-dispatch-carries-d`, outcome doc
`dispatch-outcome-20261231-001621-land-deploy-dispatch-carries-d.md`) ran
`git am --3way` cleanly, producing fix commit `31e95c3` (content-identical to
canonical patch bfe62e5b — same blob pair `c8d9748..db2cc19`), and merge-sweep
merged the session branch into main as `89638f86`. The attempt-2 unit then
exited 1 (post-merge), which re-queued the card — but the landing itself was
already complete. This session re-verified the merged state rather than
re-applying the patch (applying it again would be an empty/no-op am).

Verified this session on HEAD == origin/main == `89638f86`:

- `git branch -r --contains 31e95c34` → `origin/main` (and the attempt-2
  session branch) — fix is on main.
- `git show 31e95c34 --stat` → **only** `backend/conversation_memory.py`,
  +8/-0: `chaba_memory.enabled()` early return at the top of
  `_update_summary()` (line ~962), before `_load_summary_from_mddb()` /
  `_summarize()` / session-doc / candidate-extraction work.
- Diff inspected: matches the canonical patch shape exactly (comment +
  `from backend import chaba_memory` + `if chaba_memory.enabled(): return`).
- `python3 -c "import ast; ast.parse(...)"` → AST OK.

## Gates (re-run this session on merged main)

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 98
  aliases, 67 scenario-covered, 68 warnings, 0 errors). No `.venv` in this
  worktree — system `python3` (3.14.4, pytest 9.0.2) ran everything.
- `python3 -m pytest tests/test_memory_pending.py
  tests/test_memory_banks.py -q` → **117 passed** in 2.95s.
- Smoke: `CHABA_MEMORY=1 python3 -c "import asyncio; from
  backend.conversation_memory import ConversationMemory;
  asyncio.run(ConversationMemory('smoke')._update_summary())"` → returned
  immediately, **SMOKE OK**, no MDDB/bank access. (Pre-existing unrelated
  RuntimeWarning about `_warm_summary` scheduled with no running loop —
  not introduced by this change.)
- Full suite not re-run here: the deploy gate re-runs it on idc03
  (`.venv/bin/python -m pytest tests/ -x -q`) before any restart.

## Deploy status

`deploy:{target: ada-voice-prod}` remains **not-done** — owned by
deploy-preflight when this card hits review. Approving the raised request runs
`deploy-ada.sh` on idc03: ff-merge main, mass-delete/tool-lint/pytest gates,
drain live `/ws` sessions, restart all pwa_server lanes including
ada-guest (:8011) where the KeyError spam originated. Post-deploy live check:
`journalctl --user -u ada-guest.service` on idc03 should show no 'unknown or
unassigned memory bank' KeyError at session end.

## spec_coverage

```yaml
spec_coverage:
  - item: "PRIMARY: git am the chaba patch attachment onto the dispatch worktree"
    status: done
    note: "already landed by attempt 2 as 31e95c3 (git am --3way clean); verified on origin/main — re-applying would be empty"
  - item: "verify scope: only backend/conversation_memory.py +8 (chaba_memory.enabled() early return)"
    status: done
    note: "git show 31e95c34 --stat: 1 file, +8/-0; diff inspected — early return is the only change"
  - item: "gates: tool-lint + pytest test_memory_pending/test_memory_banks + AST + CHABA_MEMORY smoke"
    status: done
    note: "re-verified on merged main: tool-lint clean; 117 passed; ast.parse OK; smoke returned immediately, no MDDB/bank access"
  - item: "write dispatch outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on dispatch/25700101-000100-land-deploy-dispatch-carries-d"
  - item: "deploy:{target: ada-voice-prod} — merge-sweep lands on main; deploy-preflight raises approve at review; deploy-ada.sh on idc03 restarts ada-guest :8011"
    status: not-done
    note: "owned by deploy-preflight after this card hits review — dispatch-guard forbids deploy scripts/pushes/restarts in-session; code is on main so the gate has nothing left to merge"
```

## lessons

- A post-merge unit exit 1 (rate-limit/killed runner) re-queues an
  already-landed card — check `git branch -r --contains <fix-sha>` and
  `git log origin/main` FIRST; the correct response is verify-only, not
  re-apply (git am of an already-applied patch is an empty commit at best).
- `origin/main` on this card's worktree already contained the fix at
  session start — the "stranded local-only" premise in the card spec was
  stale by the time this attempt ran.
- System `python3` (3.14.4) has pytest 9.0.2 + httpx and runs the
  memory tests fine — no `.venv` or sibling-worktree interpreter needed
  for the targeted gate subset.
