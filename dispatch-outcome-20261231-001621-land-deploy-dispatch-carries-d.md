# Dispatch outcome — ada-voice-land-chaba-mode-summary-deploy (attempt 2)

Date: 2026-12-31 · Card: ada-voice-land-chaba-mode-summary-deploy (OPS-1116 lane)
Parent fix card: ada-voice-chaba-mode-session-summary-wri-1c17d7 (OPS-3126 /
ADA-3238) — CHABA_MEMORY=1 guest lanes ran the full MDDB
summary/session-doc/candidate pass at session end and spammed
`KeyError: 'unknown or unassigned memory bank personal'` on ada-guest.service
(idc03 :8011).
Scope: land stranded commit bfe62e5b onto ada-voice origin/main. Deploy is
NOT this session's job — `deploy:{target: ada-voice-prod}` fires at review via
deploy-preflight. No deploy script, no push, no idc03 restarts (dispatch-guard).

## Attempt-1 postmortem

Attempt 1 (2026-12-30 17:11, tony-macbook) fetched the patch, committed the
fix locally as `e53c8ed` on `dispatch/20261230-171220-land-deploy-dispatch-
carries-d`, then the unit was killed by a provider rate-limit before close-out
could push (merge-sweep: exit_code=1). The commit survived in the local
clone — verified byte-identical diff to the canonical patch (same blob pair
`c8d9748..db2cc19`). This attempt re-applied the canonical patch on a fresh
worktree rather than trusting the stranded local commit.

## Result

**Landed.** `git am --3way /tmp/chaba-mode-summary.patch` applied clean on
HEAD `8fc7fd0` (= origin/main at cut time; upstream had moved past the patch's
verified base `4b42784` but `backend/conversation_memory.py` was untouched, so
no fuzz was needed).

- Session branch: `dispatch/20261231-001621-land-deploy-dispatch-carries-d`
- Fix commit: `31e95c3` — `fix(memory): skip _update_summary MDDB/bank writes
  in CHABA_MEMORY guest mode` (author/date preserved from bfe62e5b via git am)
- `git show --stat HEAD`: **only** `backend/conversation_memory.py`, +8/-0 —
  `chaba_memory.enabled()` early return at the top of `_update_summary()`
  (line ~962), before any MDDB summary/session-doc/candidate-extraction work.
- `python3 -c "import ast; ast.parse(...)"` → OK.

## Gates

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 98
  aliases, 67 scenario-covered, 68 warnings, 0 errors).
- `.venv/bin/python -m pytest tests/test_memory_pending.py
  tests/test_memory_banks.py -q` → **117 passed** in 3.30s. (No `.venv` in
  this dispatch worktree — used the sibling attempt-1 worktree's venv
  interpreter read-only, same as prior ada-voice dispatches.)
- Smoke: `CHABA_MEMORY=1 python3 -c "import asyncio; from
  backend.conversation_memory import ConversationMemory;
  asyncio.run(ConversationMemory('smoke')._update_summary())"` → returned
  immediately, **SMOKE OK**, no MDDB/bank access. (Pre-existing unrelated
  RuntimeWarning about `_warm_summary` scheduled with no running loop during
  construction — not introduced by this patch.)
- Full suite not re-run here: the deploy gate re-runs it on idc03
  (`.venv/bin/python -m pytest tests/ -x -q`) before any restart.

## spec_coverage

```yaml
spec_coverage:
  - item: "PRIMARY: git am the chaba patch attachment onto the dispatch worktree"
    status: done
    note: "patch read from chaba origin/master attachment; git am --3way clean on 8fc7fd0 -> commit 31e95c3"
  - item: "verify scope: only backend/conversation_memory.py +8 (chaba_memory.enabled() early return)"
    status: done
    note: "git show --stat HEAD: 1 file, +8/-0; diff inspected — early return is the only change"
  - item: "gates: tool-lint + pytest test_memory_pending/test_memory_banks + AST + CHABA_MEMORY smoke"
    status: done
    note: "tool-lint clean; 117 passed; ast.parse OK; smoke returned immediately with no MDDB/bank access"
  - item: "write dispatch outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on dispatch/20261231-001621-land-deploy-dispatch-carries-d"
  - item: "deploy:{target: ada-voice-prod} — merge-sweep lands on main; deploy-preflight raises approve at review; deploy-ada.sh on idc03 restarts ada-guest :8011"
    status: not-done
    note: "owned by deploy-preflight after this card hits review — dispatch-guard forbids deploy scripts/pushes/restarts in-session; post-merge check: journalctl --user -u ada-guest.service on idc03 should show no 'unknown or unassigned memory bank' KeyError at session end"
```

## lessons

- A rate-limit kill (exit_code=1) can leave a fully-formed fix commit on the
  dead attempt's local branch — check `git branch` for prior
  `dispatch/<ts>-land-deploy-dispatch-carries-d` branches before re-deriving
  work; `git show <sha>` confirms content equality with the canonical patch.
- `git am` preserves the original author/date — the landed commit 31e95c3
  differs from attempt-1's e53c8ed only in committer identity, not content.
- This worktree has no `.venv`; the sibling dispatch worktree's venv python
  runs the gates fine (read-only interpreter, tests write only into this
  worktree).
