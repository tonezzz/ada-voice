# Dispatch outcome — ada-memory-context-loop-spec-gap

Card: `ada-memory-context-loop-spec-gap` — spec-gap remainder of
`ada-memory-context-loop` (uncovered items R1 digest-generator daily
timer, R4 rollup timer/ssot.jobs.yml entry, plus the DONE WHEN tail).
Branch: `dispatch/20261224-150128-remainder-of-ada-memory-contex`.
Prior dispatch (20261224-141555) already merged ALL code as `36a07ac`
on origin/main — this session was ops close-out, not rebuild.

## What changed / was done

- **Verified the merged code live.** `memory_digest.py --instance tony`
  run from this worktree on idc02
  (`MDDB_BASE_URL=http://100.102.134.91:11023/v1`): digest rewritten —
  25 banks (20 listed, 5 whale), prime block 728 chars; ops-plane doc
  `ada-ha-recall-summary-tony/memory-digest` confirmed fresh via
  `/v1/get` (generated_at 2026-12-24T08:07Z). `--promote` dry-run:
  93 would-promote candidates, 0 demoted (cap 20/bank applies under
  `--apply` in the timer).
- **Ledger rollup timer LIVE on idc03.** Installed
  `ada-memory-search-ledger.{service,timer}` to
  `~/.config/systemd/user/`, `enable --now`, first manual run rc=0 —
  journal shows the 7d rollup (16 searches; fts-first:fallback 11,
  vector 6, fts-first:confident 4; the 2 known zero-hits) and
  `CMS publish ok -> report/memory-search-ledger`. Next fire Mon
  2026-12-28 06:10 +07. The script on idc03 is byte-identical to
  origin/main.
- **Digest timer staged on idc03, left disabled.** Both
  `ada-memory-digest.{service,timer}` files installed, but the timer is
  NOT enabled: `scripts/ada/memory_digest.py` does not exist in the
  idc03 prod checkout yet (idc03 is exactly 3 commits behind
  origin/main — all this card's work). Deploy is operator-gated
  (dispatch-guard blocks deploy/promote scripts), so enabling now
  would only produce daily failures. Post-deploy:
  `systemctl --user enable --now ada-memory-digest.timer`.
- **ssot.jobs.yml registration carded.** `ssot.jobs.yml` lives in the
  chaba repo (outside this dispatch's worktree), so the entries were
  filed as chaba card **ADA-3215**
  (`ssot-jobs-yml-register-ada-memory-digest-e5873b`, dispatch/chaba,
  auto-armed) with the exact YAML, render + converge steps, and a
  `condition_path` on the script so the digest timer can be enabled
  before the deploy lands — runs skip cleanly. ansible disposition +
  spec_verified stamped.
- **Trail doc:** `docs/ssot/jobs/ada/2026-12-24-memory-context-loop-ops.yml`
  — full install/verify/remaining-steps record.

## Remaining operator steps (all gated on the ada-voice deploy)

1. Deploy ada-voice on idc03 via `deploy-ada.sh` (lands 36a07ac +
   outcome doc; nothing else pending — idc03 was 3 commits behind,
   all this card).
2. `systemctl --user enable --now ada-memory-digest.timer` on idc03
   (or let ADA-3215's converge enable the rendered units, which
   supersede the hand-installed pair).
3. Spot-check one session prime for the 'Memory index' block, then
   set `ADA_MEMORY_DIGEST_PRIME=1` in
   `~/.config/secrets/tony-ha/backend.env` on idc03 and restart
   `ada-ha-tony`. Flag stays OFF until that check per the parent spec.

## How to verify

- `ssh idc03 'systemctl --user list-timers | grep memory'` —
  ledger next Mon 06:10; digest present (disabled until step 2).
- `journalctl --user -u ada-memory-search-ledger.service` — first run
  rc=0, CMS publish ok.
- MDDB ops plane `ada-ha-recall-summary-tony/memory-digest` —
  `generated_at` refreshes daily once the timer fires.
- CMS page `report/memory-search-ledger` — refreshed weekly.

spec_coverage:
  - item: "R1 digest generator — per-instance digest doc (counts, top use_count, recent changes, key index) on ops plane, daily timer"
    status: partial
    note: "generator + ops-plane doc verified live again this session; daily timer installed on idc03 but disabled until deploy lands the script (operator-gated)"
  - item: "R4 rollup timer — ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS page"
    status: partial
    note: "rollup IS on a timer — enabled, first run rc=0, CMS page published; ssot.jobs.yml manifest entry carded to chaba as ADA-3215 (repo boundary)"
  - item: "DONE WHEN: digest primed behind flag then enabled"
    status: partial
    note: "prime consumer landed behind ADA_MEMORY_DIGEST_PRIME (default OFF) in 36a07ac; enabling needs deploy + env flip + session-prime spot check — documented operator steps"
  - item: "DONE WHEN: rollup on timer"
    status: done
    note: "ada-memory-search-ledger.timer enabled on idc03, next Mon 2026-12-28 06:10, first run rc=0 -> report/memory-search-ledger"
  - item: "DONE WHEN: >=1 zero-hit -> bench/memory"
    status: done
    note: "2 real prod zero-hit queries added as expect_none cases in 36a07ac (fp_rate 0.0); recurring feed via weekly rollup"
  - item: "DONE WHEN: arm7 joined or descoped"
    status: done
    note: "arm7 joined — tool_call session_event carries hit_keys+hit_banks (36a07ac); 'used in answer' audit remains optional follow-up, not a blocker"

lessons:
  - "dispatch-guard blocks deploy/promote scripts for dispatch sessions — prod deploys + env flips are operator steps; stage everything else and document the exact remaining commands."
  - "ssot.jobs.yml lives in the chaba repo, not ada-voice — cross-repo registration goes through a specced chaba card (auto-arms to queued), not a worktree edit."
  - "render-jobs.py supports condition_path: — declare it on jobs whose script lands via a not-yet-merged branch so timers can be enabled early and skip cleanly."
  - "Hand-installed ~/.config/systemd/user units and ssot.jobs.yml-rendered units share names — installing the hand pair first is safe; converge later overwrites with the rendered (emit_run-equipped) version."
  - "memory_digest.py runs fine off-idc03 with MDDB_BASE_URL=http://100.102.134.91:11023/v1 — ops/CMS planes have fleet-canonical defaults, only the bank plane needs the leader URL."
