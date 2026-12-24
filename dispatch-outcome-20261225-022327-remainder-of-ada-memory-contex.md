# Dispatch outcome — ada-memory-context-loop-spec-gap-spec-gap-sp-spec-gap-78ba11 (gen=5)

Card: `ada-memory-context-loop-spec-gap-spec-gap-sp-spec-gap-78ba11`
— spec-gap remainder carrying ONE item: "R4 rollup timer —
ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS
page". Branch: `dispatch/20261225-022327-remainder-of-ada-memory-contex`,
host idc02.

Verify-only gen, same shape as gen=4: the functional half of R4 is
live and re-verified; the ssot.jobs.yml manifest half is chaba-repo
work owned by queued card ADA-3215, blocked only by transient idc03
overload. Nothing in an ada-voice worktree can advance it.

## What changed / was found

- **Rollup timer + CMS page re-verified live (third gen running).**
  idc03 `systemctl --user list-timers --all` (02:24 +07):
  `ada-memory-search-ledger.timer` enabled, next Mon 2026-12-28 06:10
  +07; `ada-memory-digest.timer` enabled, next Fri 2026-12-25 05:50
  +07 (today — first scheduled fire under the f120475 fixed render).
- **CMS page fresh and correct.** `POST :11027/v1/get
  ada-cms-pages/memory-search-ledger-20261224 {lang:en}` -> meta
  kind=report, path=`report/memory-search-ledger`, generated
  2026-12-24 08:06 UTC, contentMd present; per-instance stats (tony
  15 searches / 2 zero-hit / 12 degraded).
- **Report script re-run clean.** `python3
  scripts/ada/memory_search_ledger_report.py --days 7 --dry-run` ->
  rc=0, stats identical to the published page. The 2 zero-hit queries
  remain R5 bench-feedback material, outside this card's scope.
- **ssot.jobs.yml entries still absent on chaba master.** Fetched
  `raw.githubusercontent.com/tonezzz/chaba/master/docs/ssot/
  infrastructure/ssot.jobs.yml` at 02:24 +07 — no `ada-memory-digest`
  or `ada-memory-search-ledger` job ids (nearest unrelated hit:
  `ada-memory-bank-digest` MEM-3002).
- **ADA-3215 still queued, sole blocker transient load.** `/queue` at
  02:24 +07: pos 3, lane=devin, target_host=idc03; only verdict
  blocker "idc03 host overloaded (5m load/core 2.15 > 0.7)" — idc03
  loadavg ~2.0/core on 4 cores; every other host defers on the
  target_host pin (tony-omen/mn01 additionally push-guard-blocked for
  chaba). Auto-fires when load drops; gen=4's verification comment
  (01:37 +07) still accurate, no new comment posted.
- **Root-caused the recurring cosmetic warning.** Journal shows
  `Invalid URL, ignoring: docs/ssot/jobs/ada/2026-12-24-memory-
  context-loop.yml` on every ledger-unit start — the hand-installed
  `.service` line 11 `Documentation=` carries a second whitespace-
  separated token that is a relative path, which systemd parses as a
  URI. Benign; the ADA-3215 rendered units carry no `Documentation=`
  line, so it disappears on converge. No unit edit made (verify-only;
  superseded soon anyway).
- **Trail doc:** `docs/ssot/jobs/ada/2026-12-25-memory-context-loop-gen5-closeout.yml`.

## How to verify

- `ssh idc03 'systemctl --user list-timers --all | grep -E "search-ledger|memory-digest"'` —
  ledger next Mon 06:10 +07, digest next Fri 05:50 +07, both enabled.
- `curl -X POST http://100.102.134.91:11027/v1/get -d
  '{"collection":"ada-cms-pages","key":"memory-search-ledger-20261224",
  "lang":"en"}'` — meta kind=report, path=report/memory-search-ledger,
  contentMd present.
- `python3 scripts/ada/memory_search_ledger_report.py --days 7 --dry-run` —
  rc=0, stats match the CMS page.
- `curl -s https://raw.githubusercontent.com/tonezzz/chaba/master/
  docs/ssot/infrastructure/ssot.jobs.yml | grep -c 'ada-memory-
  \(digest\|search-ledger\)'` — 0 until ADA-3215 merges, then 2.
- Board `/queue` — ADA-3215 pos 3, sole blocker idc03 load verdict.

spec_coverage:
  - item: "R4 rollup timer — ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS page"
    status: partial
    note: "rollup IS on a live enabled timer -> CMS page report/memory-search-ledger verified fresh (re-ran report --dry-run rc=0, identical stats, third consecutive gen); ssot.jobs.yml manifest entries confirmed absent on chaba master at 02:24 +07 — owned by ADA-3215 (queued pos 3, sole blocker transient idc03 load/core 2.15>0.7); YAML edit is chaba-repo boundary, cannot land from ada-voice worktree"

lessons:
  - "systemd `Documentation=` takes whitespace-separated URIs — a trailing relative path token logs 'Invalid URL, ignoring' on every daemon-reload; cosmetic only, and rendered units from ssot.jobs.yml won't carry the line."
  - "CMS /v1/get docs store meta values as single-element lists and markdown under `contentMd` (not `content`) — parse accordingly when verifying published pages."
  - "`systemctl --user list-timers` output truncates under `| head` — the ledger timer sorts after the daily jobs; use `--all | grep` for a complete check."
  - "A spec-gap item owned by a queued card in ANOTHER repo re-cards every gen until it lands — third confirmation: verify-live-state + keep the owning card accurate is the whole job; do not re-post identical verification comments within the hour."
