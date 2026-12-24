# Dispatch outcome — ada-memory-context-loop (attempt 2)

Card: `ada-memory-context-loop` — Design 2026-12-22 (Gemini Live has NO
prompt caching; every injected token re-bills per turn → signal-per-token).
Branch: `dispatch/20261224-141555-design-2026-12-22-tony-gemini-`, commit
`36a07ac` (11 files, +1255/-4). Prior attempt delivered nothing; this one
lands all remaining arms R1–R6.

## What changed

- **`scripts/ada/memory_digest.py`** (new, ~610 lines) — per-instance
  digest generator. For every instance in the banks registry: plane
  `/v1/stats` counts, bounded active-doc listings (cap 2000; whale banks
  like devin-handoff/246k docs skip the pull), top-10 by `use_count`,
  top-5 by `last_verified`, key index (cap 300/bank). Banks sharing one
  collection merge to a single prime line. Upserts ONE ops-plane doc
  `ada-ha-recall-summary-<instance>` / key `memory-digest` with a
  `<!-- prime -->` budgeted block (~900+200 char ceiling). `--promote`
  (arm 3) flips `meta.prime=true` on active docs with
  `use_count>=ADA_PRIME_PROMOTE_UC(10)` or recent-verify+`use_count>=3`,
  capped 20/bank/run, tagged `prime_auto`/`prime_reason`/`prime_at` so
  `--demote` reverses only auto-flags. Dry-run default.
- **`backend/memory_ops.py`** — `session_prime_text` digest consumer
  behind `ADA_MEMORY_DIGEST_PRIME` (default OFF): one
  `get_document` (8s budget) extracts the marked block, caps at
  `ADA_MEMORY_DIGEST_PRIME_MAX` (1200) on a line boundary, injects as a
  "Memory index" part INSTEAD of the legacy 4-listing 'Known facts' +
  3 prime-flag queries; missing doc falls back to legacy. Also fixed
  the insertion-order bug in the legacy prime-flag path: prime docs now
  sort by `_prime_doc_rank` (use_count desc, last_verified desc) before
  the 4-slot cap — required once auto-promote flags many docs.
- **`backend/realtime_provider.py`** — `tool_call` session_event for
  `ada_memory_search` now carries `hit_keys` (top-3) + `hit_banks`:
  ledger↔transcript join for surfaced-vs-used attribution (arm 7).
- **systemd user units** — `scripts/ada-memory-digest.{service,timer}`
  (daily 05:50, `--all --promote --apply`) and
  `scripts/ada-memory-search-ledger.{service,timer}` (Mon 06:10,
  `memory_search_ledger_report.py --days 7` → CMS
  `report/memory-search-ledger`). Install post-merge on idc03; register
  in chaba `ssot.jobs.yml` (entries drafted in the job record).
- **`tests/bench/memory_recall_cases.yml`** — 2 real prod zero-hit
  queries → `expect_none` cases (`skip-thai-trading-fragment`,
  `skip-system-error-log`), verified fp_rate 0.0 on the live fts-first
  arm.
- **Tests** — `tests/test_memory_digest.py` (13) + 5 new prime tests in
  `test_memory_recall_extras.py`.
- **`docs/ssot/jobs/ada/2026-12-24-memory-context-loop.yml`** — job
  record with changes, ssot.jobs.yml entries needed, install steps,
  verification evidence.

## Verified live

- Digest generated for tony: 25 banks (20 listed, 5 whale), prime block
  ~728 chars; doc confirmed on ops plane.
- Promote/demote full cycle on dev-scratch: bumped `use_count`→12,
  `--promote --apply` set `prime=true/prime_auto=true/prime_reason/
  prime_at`; `--demote --apply` reversed cleanly; meta restored.
- Bench: both new zero-hit cases pass (`false_positive_rate: 0.0`).
- `pytest tests/` → **2222 passed, 8 skipped**; `tool-lint` clean.

## How to verify / finish the loop

1. Merge → on idc03: `cp scripts/ada-memory-*.{service,timer}
   ~/.config/systemd/user/ && systemctl --user daemon-reload &&
   systemctl --user enable --now ada-memory-digest.timer
   ada-memory-search-ledger.timer`; add the two `ssot.jobs.yml` entries
   from the job record.
2. After first timer run: spot-check `ada-ha-recall-summary-tony/
   memory-digest` freshness, then set `ADA_MEMORY_DIGEST_PRIME=1` in the
   ada service env and compare one session prime's token delta.
3. Rollup page `report/memory-search-ledger` refreshes weekly; zero-hit
   feed feeds future bench cases (R5 is now a repeatable loop).

spec_coverage:
  - item: "R1 digest generator — per-instance digest doc (counts, top use_count, recent changes, key index) on ops plane, daily timer"
    status: partial
    note: "generator + live tony doc done; daily firing needs unit install post-merge (units committed)"
  - item: "R2 prime wiring — session_prime_text fetches ONE digest doc, compact Memory index section, env-gated ADA_MEMORY_DIGEST_PRIME default OFF"
    status: done
    note: "landed + unit-tested; flag stays OFF until live-verified per spec"
  - item: "R3 auto-promote — job flips meta.prime on high use_count/recent docs, bounded, reversible, journal-logged"
    status: done
    note: "--promote/--demote verified end-to-end on dev-scratch; ships in daily timer with --apply"
  - item: "R4 rollup timer — ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS page"
    status: partial
    note: "units committed + ssot.jobs.yml entries drafted in job record; chaba-repo registration + install are post-merge ops"
  - item: "R5 zero-hit -> bench feedback — top zero-hit queries become expect_none/expect cases"
    status: done
    note: "2 real prod zero-hits from the ledger added + verified fp_rate 0.0; weekly cadence continues via rollup"
  - item: "R6 outcome attribution — tool_call session_event carries top-3 hit keys for ledger<->transcript join"
    status: done
    note: "hit_keys+hit_banks on ada_memory_search tool_call events; 'used in answer' audit remains future work (join keys now exist)"
  - item: "Arm 1 memory key index in session prime"
    status: done
    note: "delivered via digest prime block (per-bank one-liners + top keys) behind ADA_MEMORY_DIGEST_PRIME"
  - item: "Arm 4 per-bank one-liner in ada_memory_search tool description"
    status: done
    note: "landed prior session (_memory_bank_names 'name (hint)')"
  - item: "Arm 5 durable search ledger to ops collection"
    status: done
    note: "landed prior session; first real data reviewed (21 searches, 12 degraded)"
  - item: "DONE WHEN: digest primed behind flag then enabled; rollup on timer; >=1 zero-hit -> bench/memory; arm7 joined or descoped"
    status: partial
    note: "flag-enable + timer install are post-merge ops gates; zero-hit->bench done; arm7 join keys landed"

lessons:
  - "Two dispatch worktrees exist for this card — dispatch-wt-20261024-* is a stale non-git leftover; always pwd/verify the 20261224 path before writing (bit me twice)."
  - "MDDB plane routing: bank collections need MDDB_BASE_URL=<leader>:11023 — from idc02 that's http://100.102.134.91:11023/v1, NOT 127.0.0.1 (no local leader) and NOT 100.123.163.11 (that's idc02 itself = ops plane only)."
  - "ada-ha-recall-summary- was already in OPS_COLLECTION_PREFIXES — the digest collection needed zero planes changes; check the prefix list before adding one."
  - "YAML job records: ': ' inside plain scalars (e.g. 'dev-scratch: bumped', 'default-OFF: enable') breaks safe_load — quote those list items."
  - "Prime-flag listings are insertion-ordered (oldest first) — any capped 'top-N' selection over them must sort by use_count or auto-promoted flags pin stale docs forever."
