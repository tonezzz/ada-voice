# Dispatch outcome — ada-voice-land-memory-search-single-embed (LAND, Drop 34, attempt 2)

Date: 2026-12-29 · Card: ada-voice-land-memory-search-single-embed (OPS-1116 lane)
Context card: ada-memory-search-bank-all-embed-query-o-bf4b39 (MEM-3128)
Scope: apply Drop 34 patch, commit on session branch, run gates. NO deploy
script, NO push, NO idc03 restarts (deploy gate fires at review via
deploy-preflight).

## Result

**No-op for code — Drop 34 is already on `origin/main`.** Attempt 1
(dispatch/20261229-013716) committed the patch as `d8c9bb8` + outcome doc
`0bca969` on its session branch; merge-sweep's first pass held on
'suite timeout (300s)' at 01:48, but a later sweep merged that branch into
main at **14:24 +07** via merge `3e41883`. `origin/main` HEAD is now
`eef1d1a`, which contains both commits.
```
eef1d1a Merge commit '28ef5da...' into HEAD          <- origin/main
3e41883 Merge commit '0bca969...' into HEAD          <- brings Drop 34 in
de6c5f2 fix(reconnect): flap cooldown ...
0bca969 docs: dispatch outcome — Drop 34 single-embed land (MEM-3128)
d8c9bb8 memory_search bank=all: embed query once client-side (MEM-3128, Drop 34)
a5bf705 fix(deploy): restart ALL pwa_server lanes ...
```

Verified `git merge-base --is-ancestor`: `d8c9bb8` and `0bca969` are both
ancestors of HEAD. Patch content confirmed present in the tree:
`backend/mddb_client.py` `vector_search(query_vector=...)` → `queryVector`
payload (lines ~324-341), `backend/memory_ops.py` `_embed_query_pool` /
`_single_embed_client` single-embed fan-out, and
`tests/test_memory_search_single_embed.py` exists. No `git apply` needed —
re-applying would double-apply.

## Gates (re-run on merged HEAD eef1d1a)

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 68
  warnings, 0 errors).
- `python3 -m pytest tests/test_memory_search_single_embed.py
  tests/test_memory_banks.py tests/test_memory_fts_first.py
  tests/test_mddb_client.py -x -q` → **119 passed, 0 failed** in 5.2s.
- No `.venv` in this dispatch worktree; used system `python3`/`pytest`
  (3.14.4) — suite is self-contained for these files.

## Deploy state

- Tony approved `deploy-ada-voice-land-memory-search-single-embed` at
  08:17 +07 ("approve — run the deploy now").
- `deploy.preflight.merge_sha` on the card is still null (recorded 01:52,
  before the merge) — deploy-preflight can now resolve it: the deployable
  code is `d8c9bb8` on `origin/main` @ `eef1d1a`.
- This dispatch ran NO deploy script and NO push per hard rules;
  deploy-preflight owns execution when the card hits review.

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
    note: "not needed — attempt-1 branch already merged to origin/main @3e41883 (14:24 +07); d8c9bb8+0bca969 are ancestors of HEAD eef1d1a, patch content verified in tree"
  - item: "verify scope: only backend/mddb_client.py + backend/memory_ops.py modified, tests/test_memory_search_single_embed.py added"
    status: done
    note: "confirmed via git show --stat d8c9bb8 (attempt 1) and file presence on HEAD"
  - item: "commit on session branch naming MEM-3128 and Drop 34"
    status: done
    note: "d8c9bb8 already on origin/main via merge 3e41883; this run adds only the attempt-2 outcome doc"
  - item: "gates: tool-lint.py + targeted pytest (single_embed, memory_banks, memory_fts_first, mddb_client)"
    status: done
    note: "re-verified on merged HEAD: lint clean, 119/119 pass"
  - item: "write dispatch-outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on dispatch/20261229-145934-land-deploy-dispatch-carries-d"
  - item: "deploy:{target: ada-voice-prod}"
    status: not-done
    note: "by design — Tony approved 08:17; deploy-preflight owns deploy-ada.sh execution at review (dispatch-guard blocks deploy/push here)"
```

## lessons

- merge-sweep's 'suite timeout (300s)' hold is NOT terminal — the same
  session branch merged cleanly ~13h later (3e41883 @ 14:24). Before
  re-applying a patch, always `git merge-base --is-ancestor` the prior
  attempt's commits against origin/main; a re-dispatch of a 'failed'
  merge can be a pure no-op.
- `deploy.preflight.merge_sha: null` + `status: preflight` on the card
  means the approve was granted but the merge hadn't landed at preflight
  time — once main contains the change, review-time deploy-preflight
  resolves normally; no re-approval needed.
- System `python3 -m pytest` works for the targeted ada-voice memory/mddb
  tests even without a worktree `.venv` — faster than locating the sibling
  checkout's interpreter.
