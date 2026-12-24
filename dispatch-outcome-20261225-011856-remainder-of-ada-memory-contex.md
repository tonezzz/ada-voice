# Dispatch outcome — ada-memory-context-loop-spec-gap-spec-gap (gen=2 run=1)

Card: `ada-memory-context-loop-spec-gap-spec-gap` — spec-gap remainder of
`ada-memory-context-loop-spec-gap`. Branch:
`dispatch/20261225-011856-remainder-of-ada-memory-contex`.

This session was verify + execute-the-approved-ff, not rebuild: all code
landed yesterday (36a07ac + f120475, both in origin/main). The one
pending approved action — board request
`ada-3052-enablement-is-done-digest-prime-43271a` answered YES at
2026-12-24 15:56 ("ff idc03 checkout to origin/main after merge, before
Fri 05:50") — had NOT been executed; idc03 sat at 4d1e8fe, missing the
f120475 GUIDANCE_BUDGET render fix, so the 05:50 +07 timer fire would
have regenerated index-starved digest docs.

## What changed / was done

- **Executed the approved ff on idc03:** `git fetch` +
  `merge --ff-only origin/main` — checkout `4d1e8fe` -> `950d767`
  (= origin/main). Tree was clean. Delta: f120475 (digest render budget
  + unit MDDB_BASE_URL pin), acfcf6a (notify-durability — dormant until
  next service restart; NOT restarted, approval covered checkout ff
  only), docs/outcome files.
- **Regenerated all 7 digest docs with the fixed render:**
  `systemctl --user start ada-memory-digest.service` on idc03 — rc=0.
  Journal: tony 26 banks / 862-char prime block, ada-dev+tony-dev 875,
  kk 753, kk-dev 726, michael 697, dev 163. Promote pass 0/0
  (idempotent). Ops-plane `ada-ha-recall-summary-tony/memory-digest`
  fetched via `:11025/v1/get` — generated_at 2026-12-24T18:20:33Z,
  prime block 864 chars: 4 standing rules + per-bank counts/key hints +
  "also searchable" rollup.
- **Re-verified live state:** `ADA_MEMORY_DIGEST_PRIME=1` in
  ada-ha-tony process environ, service active, `/api/health` ok;
  `ada-memory-digest.timer` next Fri 2026-12-25 05:50 +07;
  `ada-memory-search-ledger.timer` next Mon 2026-12-28 06:10 +07; CMS
  `ada-cms-pages/memory-search-ledger-20261224` kind=report
  path=`report/memory-search-ledger`.
- **Trail doc:** `docs/ssot/jobs/ada/2026-12-25-memory-context-loop-gen2-run1-closeout.yml`.

## Remaining (not blockers for this card's repo scope)

1. **ADA-3215** (chaba repo) still owns the ssot.jobs.yml manifest
   entries — carded, spec_verified, ansible-stamped, action.status=
   queued target_host=idc03; blocked by transient idc03 load. YAML edit
   is chaba-repo boundary — cannot land from this worktree.
2. acfcf6a notify-durability sits on disk dormant until next routine
   service restart.

## How to verify

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  -> 950d767; `grep -n GUIDANCE_BUDGET scripts/ada/memory_digest.py` ->
  L80 present.
- `ssh idc03 'journalctl --user -u ada-memory-digest.service --since
  today'` -> 01:20 run rc=0, all 7 instances written.
- MDDB ops `:11025/v1/get` `ada-ha-recall-summary-tony/memory-digest`
  -> generated_at today, prime block ~860 chars with Memory index.
- `ssh idc03 'systemctl --user list-timers | grep memory'` -> digest
  Fri 05:50, ledger Mon 06:10.
- Board: ADA-3215 action.status=queued.

spec_coverage:
  - item: "R1 digest generator — per-instance digest doc (counts, top use_count, recent changes, key index) on ops plane, daily timer"
    status: done
    note: "generator live for all 7 instances; daily timer enabled (next Fri 05:50 +07); idc03 ff'd to origin/main this session so the fire uses the f120475 fixed render — manual regen rc=0 verified, tony prime block 864 chars"
  - item: "R4 rollup timer — ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS page"
    status: partial
    note: "rollup IS on a live enabled timer -> CMS page report/memory-search-ledger verified; ssot.jobs.yml manifest entries confirmed absent on chaba origin/master — registration carded ADA-3215 (queued, target_host=idc03); YAML is chaba-repo boundary, cannot land from ada-voice worktree"
  - item: "DONE WHEN: digest primed behind flag then enabled"
    status: done
    note: "ADA_MEMORY_DIGEST_PRIME=1 in ada-ha-tony process environ (re-verified this session), service active + healthy; digest doc fresh with prime block — enabled for tony instance"

lessons:
  - "A board-approved 'ff checkout to origin/main' is executable in-session as a bare git merge --ff-only when the tree is clean — check what the delta touches before deciding whether services need restart (oneshot timer scripts pick up new code next fire; backend changes stay dormant)."
  - "mddb /v1/get shape is POST <plane-base>/v1/get — the plane base already includes /v1; /v1/<collection>/get 404s."
  - "systemd --user list-timers NEXT column shows '-' LAST for never-fired timers — enabled+scheduled, not broken."
  - "Re-dispatched spec-gap cards: check board request status first — an answered YES on a prior run is an executable approval, and the ff it names may be the only remaining work."
