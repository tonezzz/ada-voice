# Dispatch outcome — ada-voice-land-memory-search-single-embed (LAND, Drop 34)

Date: 2026-12-29 · Card: ada-voice-land-memory-search-single-embed (OPS-1116 lane)
Context card: ada-memory-search-bank-all-embed-query-o-bf4b39 (MEM-3128)
Scope: apply Drop 34 patch, commit on session branch, run gates. NO deploy
script, NO push, NO idc03 restarts (deploy gate fires at review via
deploy-preflight).

## Result

**Done — commit `d8c9bb8` on `dispatch/20261229-013716-land-deploy-dispatch-carries-d`,
directly on top of `origin/main` @ `a5bf705`.**

```
d8c9bb8 memory_search bank=all: embed query once client-side (MEM-3128, Drop 34)
a5bf705 fix(deploy): restart ALL pwa_server lanes ...   <- origin/main
```

## What landed

Patch source: `chaba@origin/master` (386f58c) →
`integrations/ada-voice/backend/memory_ops.single-embed-fanout.patch`,
regenerated vs a5bf705 by dispatch 20261229-010128.

`git apply --check` clean against the worktree (still at a5bf705 — origin/main
had not moved). Applied without hand-merge.

Diff scope verified (`git show --stat HEAD`):

- `backend/mddb_client.py` — +11/-2: `vector_search()` accepts optional
  `query_vector`; sends `queryVector` in the payload so mddb skips its own
  server-side embed while still receiving `query` text for pending-doc
  matching / passage terms.
- `backend/memory_ops.py` — +130/-17: `bank=all` path embeds the query ONCE
  via embed-pool-shim :11436 (bge-m3/1024) and passes `queryVector` to every
  per-bank vector-search call. Was: N planes × server-side embed each.
- `tests/test_memory_search_single_embed.py` — +241 new (copied from
  `chaba/integrations/ada-voice/tests/`).

## Gates

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 68
  warnings, 0 errors).
- pytest (targeted set per spec):
  `tests/test_memory_search_single_embed.py tests/test_memory_banks.py
  tests/test_memory_fts_first.py tests/test_mddb_client.py -x -q`
  → **119 passed, 0 failed** in 4.4s. (Includes the 9 new single-embed
  tests; upstream verification reported 9/9 new + 517 regression green
  vs a5bf705.)
- No `.venv` in this dispatch worktree — ran the suite with the sibling
  checkout's interpreter
  (`~/CascadeProjects/ada-voice/.venv/bin/python`), cwd = worktree. Read-only
  use; nothing outside the worktree was modified.

## Post-deploy verification (follow-up check, NOT done here)

After the approved deploy lands and idc03 restarts the ada services:

- embed-pool `/health` (or shim metrics) should show ~1 embed win per
  `memory_search bank=all` call instead of 17–19.
- recall-canary A/B should remain 16/16 identical; bank=all merged rankings
  unchanged (upstream live smoke already showed identical rankings).

## spec_coverage

```yaml
spec_coverage:
  - item: "apply Drop 34 patch in ada-voice dispatch worktree (git apply --check then apply); stop if origin/main moved past a5bf705"
    status: done
    note: "origin/main still a5bf705; patch from chaba master 386f58c applied clean, no hand-merge needed"
  - item: "verify scope: only backend/mddb_client.py + backend/memory_ops.py modified, tests/test_memory_search_single_embed.py added"
    status: done
    note: "git show --stat HEAD: exactly those 3 files, +371/-19"
  - item: "commit on session branch naming MEM-3128 and Drop 34"
    status: done
    note: "d8c9bb8 on dispatch/20261229-013716-land-deploy-dispatch-carries-d"
  - item: "gates: tool-lint.py + targeted pytest (single_embed, memory_banks, memory_fts_first, mddb_client)"
    status: done
    note: "lint clean; 119/119 tests pass"
  - item: "write dispatch-outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on the session branch"
  - item: "deploy:{target: ada-voice-prod}"
    status: not-done
    note: "by design — deploy-preflight owns the ada-voice-prod approve request at review; dispatch-guard blocks deploy scripts/push"
```

## lessons

- Dispatch worktrees have no `.venv`; the sibling main checkout's
  `~/CascadeProjects/ada-voice/.venv/bin/python` works fine as the pytest
  interpreter when cwd is the worktree — no setup needed.
- `git apply --check` against the patch's recorded base (a5bf705) is a fast
  signal whether origin/main moved; here it hadn't, so the apply was
  mechanical.
- For bank='all' embed fan-out fixes, the mddb contract is `queryVector`
  passthrough — server still needs `query` text for pending-doc matching,
  so don't strip it from the payload.
