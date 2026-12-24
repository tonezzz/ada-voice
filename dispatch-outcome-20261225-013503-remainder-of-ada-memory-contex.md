# Dispatch outcome — ada-memory-context-loop-spec-gap-spec-gap-spec-gap-spec-gap (gen=4)

Card: `ada-memory-context-loop-spec-gap-spec-gap-spec-gap-spec-gap`
(OPS-3225) — spec-gap remainder carrying ONE item: "R4 rollup timer —
ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS
page". Branch: `dispatch/20261225-013503-remainder-of-ada-memory-contex`,
host idc02.

This session was verify-only: gen=3 already established the functional
half is live and carded the manifest half as ADA-3215 (chaba repo).
Nothing in an ada-voice worktree can land a chaba-repo YAML edit, so the
work was re-verification + keeping the queued card accurate.

## What changed / was found

- **Rollup timer + CMS page re-verified live.** idc03
  `systemctl --user list-timers` (01:37 +07):
  `ada-memory-search-ledger.timer` enabled, next Mon 2026-12-28 06:10
  +07; `ada-memory-digest.timer` enabled, next Fri 2026-12-25 05:50
  +07 (today — first scheduled fire under the fixed f120475 render).
- **CMS page fresh and correct.** `POST :11027/v1/get
  ada-cms-pages/memory-search-ledger-20261224 {lang:en}` -> kind=report,
  path=`report/memory-search-ledger`, generated 2026-12-24 08:06 UTC;
  per-instance stats present (tony 15 searches / 2 zero-hit / 12
  degraded; kk 3; ada 3).
- **Report script re-run clean.** `python3
  scripts/ada/memory_search_ledger_report.py --days 7 --dry-run` from
  this worktree -> rc=0, stats identical to the published page. The 2
  zero-hit queries (2026-12-22, Thai-language, personal-tony + ideas
  banks) are real missing-memory candidates — R5 bench-feedback
  material, outside this card's scope.
- **ssot.jobs.yml entries still absent on chaba master.** Fetched
  `raw.githubusercontent.com/tonezzz/chaba/master/docs/ssot/
  infrastructure/ssot.jobs.yml` at 01:42 +07 — grep
  `ada-memory-digest|ada-memory-search-ledger` no match (nearest hit is
  the unrelated `ada-memory-bank-digest` MEM-3002 job). No chaba
  branch carries them either.
- **ADA-3215 is queued and only load-blocked.** `/queue` at 01:36 +07:
  pos 3, lane=devin, target_host=idc03; sole verdict blocker "idc03
  host overloaded (5m load/core 1.67 > 0.7)" — transient, auto-fires
  when load drops. Re-read its spec and cross-checked the YAML entries
  against the live hand-installed units (on_calendar, exec,
  condition_path, timeouts) — all correct; spec context is stale only
  in that the digest timer is now enabled (was "DISABLED until deploy"
  when written). Posted a verification comment on ADA-3215 with this
  state for its future dispatch.
- **Trail doc:** `docs/ssot/jobs/ada/2026-12-25-memory-context-loop-gen4-closeout.yml`.

## How to verify

- `ssh idc03 'systemctl --user list-timers | grep memory'` — digest
  next Fri 05:50 +07, ledger next Mon 06:10 +07, both enabled.
- `curl -X POST http://100.102.134.91:11027/v1/get -d
  '{"collection":"ada-cms-pages","key":"memory-search-ledger-20261224",
  "lang":"en"}'` — kind=report, path=report/memory-search-ledger.
- `curl -s https://raw.githubusercontent.com/tonezzz/chaba/master/
  docs/ssot/infrastructure/ssot.jobs.yml | grep -c 'ada-memory-
  \(digest\|search-ledger\)'` — 0 until ADA-3215 merges, then 2.
- Board `/queue` — ADA-3215 pos with only the idc03 load verdict
  blocking; card comms carry the fresh verification note.

spec_coverage:
  - item: "R4 rollup timer — ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS page"
    status: partial
    note: "rollup IS on a live enabled timer -> CMS page report/memory-search-ledger verified fresh (re-ran report --dry-run rc=0, identical stats); ssot.jobs.yml manifest entries confirmed absent on chaba master at 01:42 +07 — owned by ADA-3215 (queued pos 3, sole blocker transient idc03 load 1.67>0.7); YAML edit is chaba-repo boundary, cannot land from ada-voice worktree"

lessons:
  - "chaba is a PUBLIC GitHub repo (tonezzz/chaba) — ssot.jobs.yml state can be verified from any host via raw.githubusercontent.com without touching the local chaba checkout (which sits outside dispatch worktrees)."
  - "MDDB /v1/get requires the lang field ({collection,key,lang}) — without it the plane returns {'error':'missing fields'}, not a 404."
  - "memory_search_ledger_report.py --dry-run is a safe read-only end-to-end check of the whole rollup pipeline (ops-plane ledger read + analyze + render) from any host with tailnet reachability — no CMS write."
  - "A spec-gap item owned by a queued card in ANOTHER repo will re-card every gen until that card lands — the productive move each gen is verify-live-state + keep the owning card's spec/comments accurate, not re-implement."
