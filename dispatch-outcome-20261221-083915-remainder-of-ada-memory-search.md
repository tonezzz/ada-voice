# dispatch-outcome — ada-memory-search-cms-plane-circuit-breaker-spec-gap

Card: `ada-memory-search-cms-plane-circuit-breaker-spec-gap` (remainder)
Parent: `ada-memory-search-cms-plane-circuit-breaker`
Branch: `dispatch/20261221-083915-remainder-of-ada-memory-search`

## What this dispatch covered

The parent dispatch (25691221-081213) implemented and tested the full
spec: `ADA_CMS_PLANE_TIMEOUT_S` (2.5s) per-plane read timeout,
in-process CMS circuit breaker (2 failures → open 45s, half-open probe),
`degraded:true`/`cms_plane_skipped:true` fast-skip in `memory_ops`, and
11 new tests. Its outcome doc declared exactly one uncovered item:

- **DONE-WHEN: PR/branch is merged for staging/prod deploy**

## Finding: already merged

Verified in this worktree after `git fetch origin main`:

- `git merge-base --is-ancestor f98aa302 origin/main` → **MERGED**.
  `origin/main` tip is `a24e72d` — the merge of the parent dispatch
  branch `dispatch/25691221-081213-root-cause-verified-live-2026-`
  (which itself exists on origin). Merge-sweep/kanban-act already
  landed the work on main; no push was needed or permitted.
- Staging/prod deploy is the standard gated path (`deploy-ada.sh` on
  idc02/idc03, per AGENTS.md) — dispatch rails forbid deploying from
  a worktree, so "merged for deploy" is satisfied by the merge itself.

## Re-verification on the merged tree

Fresh `.venv` built from `backend/requirements.txt` + pytest:

- `pytest tests/test_cms_plane_circuit.py -x -q` → **11 passed**
- `pytest tests/test_memory_banks.py tests/test_memory_pending.py
  tests/test_memory_recall_extras.py tests/test_memory_write_guard.py
  tests/test_bge_memory_shadow.py -x -q` → **168 passed**

No code changes were required — this was a verify-only remainder.

## Deliverables

- `docs/ssot/jobs/ada/2026-12-21-memory-search-cms-plane-circuit-breaker.yml`
  — appended `spec_gap_verify_20261221-083915` section recording the
  merge verification and re-test results.
- This outcome doc.

spec_coverage:
  - item: "DONE-WHEN: PR/branch is merged for staging/prod deploy"
    status: done
    note: f98aa302 confirmed ancestor of origin/main (tip a24e72d) via merge-base after fetch; deploy rides the gated deploy-ada.sh path — dispatch cannot/should not deploy
  - item: "(context) tighter CMS-plane read timeout ADA_CMS_PLANE_TIMEOUT_S default 2.5s"
    status: done
    note: backend/mddb_client.py:57-58; merged in f98aa302; re-verified tests pass
  - item: "(context) in-process CMS circuit breaker, 2 failures -> open 45s cooldown, half-open probe"
    status: done
    note: backend/mddb_client.py breaker state machine; merged in f98aa302
  - item: "(context) memory_search fast-skips CMS banks with degraded:true + cms_plane_skipped:true"
    status: done
    note: backend/memory_ops.py fan-out pre-filter; merged in f98aa302
  - item: "(context) unit tests for healthy fan-out, wedged-CMS fast return, breaker open/skip/recover"
    status: done
    note: tests/test_cms_plane_circuit.py — 11 passed on merged tree
  - item: "(context) opencode/ada_mcp.py CMS legs if applicable"
    status: done
    note: assessed by parent dispatch — no change needed; documented in job yml

lessons:
- Dispatch worktrees may lack .venv — `python3 -m venv .venv && pip install -r backend/requirements.txt pytest pytest-asyncio` is enough to run the suite.
- "PR/branch merged" spec items can be verified read-only with `git fetch origin main && git merge-base --is-ancestor <sha> origin/main` — no push needed when merge-sweep already landed it.
