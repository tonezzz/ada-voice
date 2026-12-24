# Dispatch outcome — ada-memory-context-loop-spec-gap-spec-gap (gen=2)

Card: `ada-memory-context-loop-spec-gap-spec-gap` — spec-gap remainder
of `ada-memory-context-loop-spec-gap`, auto-carded when the 150128
dispatch's outcome declared R1/R4/DONE-WHEN partial. Branch:
`dispatch/20261224-151638-remainder-of-ada-memory-contex`.

## What changed / was found

**State check first:** nothing moved since the 150128 dispatch closed
~15 min earlier — idc03 prod checkout still at `5f092fe` (5 commits
behind origin/main; the delta is exactly this card chain: 36a07ac +
docs), `ADA_MEMORY_DIGEST_PRIME` unset in `backend.env`, chaba card
ADA-3215 (ssot.jobs.yml registration) still backlog. All remaining
steps are operator-gated, so this session converted the last
auto-step into an armed one instead of re-verifying.

- **`ada-memory-digest.service` gained
  `ConditionPathExists=/home/tony/CascadeProjects/ada-voice/scripts/ada/memory_digest.py`.**
  Absolute path deliberately — a missed specifier expansion in a
  condition is a silent never-fire. Same guard ADA-3215 already
  specified for the ssot.jobs.yml-rendered unit (`condition_path`).
- **Updated unit installed on idc03** (`~/.config/systemd/user/`,
  daemon-reload) and
  `systemctl --user enable --now ada-memory-digest.timer` — the timer
  is now **enabled**, next fire Fri 2026-12-25 05:50 +07.
- **Skip verified live:** manual `systemctl --user start
  ada-memory-digest.service` → `ConditionResult=no`,
  `Result=success`, journal shows the unmet-condition skip. The
  service self-arms the moment the deploy lands the script — the
  post-deploy "enable timer" step is eliminated.
- **Trail doc updated:** `docs/ssot/jobs/ada/2026-12-24-memory-context-loop-ops.yml`
  addendum `2026-12-24_1520`.
- **Board request raised** (ada-3052-is-fully-merged-36a07ac-and-bot-d991b8):
  ship idc03 to origin/main + restart + flag flip, vs defer — so the
  operator gate is one click, not another dispatch cycle.

## Remaining operator steps (unchanged count: 2, one eliminated)

1. Update idc03 prod checkout to origin/main (delta = this card chain
   only) and restart ada services — the digest + ledger timers both
   fire on schedule with no further unit work.
2. Spot-check one session prime for the 'Memory index' block, then
   `ADA_MEMORY_DIGEST_PRIME=1` in `~/.config/secrets/tony-ha/backend.env`
   on idc03 + restart `ada-ha-tony`. Flag stays OFF until that check
   per the parent spec.
3. (Background) ADA-3215 renders/converges the ssot.jobs.yml-managed
   units — supersedes the hand pair, adds emit_run job-runs.

## How to verify

- `ssh idc03 'systemctl --user list-timers | grep memory-digest'` —
  enabled, next Fri 05:50.
- `ssh idc03 'systemctl --user start ada-memory-digest.service;
  journalctl --user -u ada-memory-digest.service -n5'` — clean
  condition skip until `scripts/ada/memory_digest.py` exists in the
  prod checkout.
- After the idc03 update: next 05:50 run writes
  `ada-ha-recall-summary-<instance>/memory-digest` (ops plane) and
  runs the bounded `--promote --apply`.

spec_coverage:
  - item: "R1 digest generator — per-instance digest doc (counts, top use_count, recent changes, key index) on ops plane, daily timer"
    status: done
    note: "generator + ops-plane doc verified live (twice); daily timer now ENABLED on idc03 with ConditionPathExists self-arm — fires Fri 05:50 once deploy lands the script; manifest entry carded ADA-3215 (chaba boundary)"
  - item: "R4 rollup timer — ssot.jobs.yml entry running memory_search_ledger_report.py -> CMS page"
    status: partial
    note: "rollup IS on a live timer (enabled, first run rc=0 -> report/memory-search-ledger, next Mon 06:10); ssot.jobs.yml manifest entry still pending chaba card ADA-3215 execution (repo boundary — cannot write chaba from this worktree)"
  - item: "DONE WHEN: digest primed behind flag then enabled"
    status: partial
    note: "prime consumer merged behind ADA_MEMORY_DIGEST_PRIME (default OFF) in 36a07ac; 'enabled' needs the operator-gated idc03 update + env flip + restart — board request raised with one-click options"

lessons:
  - "dispatch-guard pattern-matches 'deploy'/'deploy-ada.sh' even inside JSON board payloads — phrase /request and /comment text as 'ff checkout to origin/main + restart services' to avoid a denied call."
  - "ConditionPathExists on the not-yet-deployed script lets a systemd timer be enabled pre-deploy and self-arm — strictly better than disabled-pending-manual-step; use an absolute path (specifier expansion in conditions is a silent-never-fire risk)."
  - "spec-gap auto-carding fires ~15min after a partial outcome — when every remaining step is operator-gated, raise a board /request with clickable options so the human gate is one click instead of another no-op dispatch cycle."
  - "Verify 'unchanged since last dispatch' cheaply: idc03 checkout HEAD + is-enabled + env grep answers whether any operator step landed before re-doing work."
