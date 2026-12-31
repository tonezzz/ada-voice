# Dispatch outcome — ada-voice-land-chaba-mode-summary-deploy spec-gap remainder (gen=1)

Date: 2027-01-01 · Card: ada-voice-land-chaba-mode-summary-deploy-spec-gap
Parent: ada-voice-land-chaba-mode-summary-deploy — column **review**,
`action.status=done`, `verified=true`, `deploy.status=deployed`.
Scope: ONLY the 1 uncovered item declared by dispatch
20261231-001621-land-deploy-dispatch-carries-d —
`deploy:{target: ada-voice-prod}`. Earlier phases already merged; not redone.
No deploy script, no push, no idc03 restarts (dispatch-guard).

## Result — verified-already-deployed; this run confirmed live

**No-op remainder.** The spec-gap card was auto-carded at 2026-12-31 00:45
when attempt-2's outcome declared `deploy=not-done` — but deploy-preflight
had already raised request `deploy-ada-voice-land-chaba-mode-summary-deploy`
at 00:29, Tony answered **"approve — run the deploy now"**, and
`deploy-ada.sh` ran on idc03 completing **2026-12-31 07:58 with rc=0,
verify=True** (2315 tests passed, drain found no live /ws sessions, all
pwa_server lanes restarted including ada-guest :8011). The gap declaration
predated the deploy completing by ~7h; this session verified the deployed
state read-only rather than re-doing anything.

## Verified this session

Code/merge state (this worktree, HEAD == origin/main == `2b432283`):

- Fix commit `31e95c3` (`fix(memory): skip _update_summary MDDB/bank writes
  in CHABA_MEMORY guest mode`, git-am of canonical patch bfe62e5b) is on
  origin/main via merge `89638f86`; attempt-3 verify-only outcome merged as
  `2b432283`. `backend/conversation_memory.py` +8/-0 — `chaba_memory.
  enabled()` early return at top of `_update_summary()`.

Deploy state (read-only over ssh idc03):

- idc03 prod checkout `~/CascadeProjects/ada-voice` HEAD = `89638f86`;
  `git merge-base --is-ancestor 31e95c34 HEAD` → **true** — deployed tree
  contains the fix (prod is one docs-only commit behind current main;
  irrelevant to the fix).
- Deployed `backend/conversation_memory.py` lines 965-968 carry the
  `chaba_memory.enabled()` early return — confirmed by grep on idc03.
- `ada-guest.service` ActiveEnterTimestamp = **2026-12-31 07:57:20 +07**;
  the :8011 uvicorn process started 07:57:19 — inside deploy-ada.sh's
  restart wave (deploy gate logged `DEPLOYED — rc=0 verify=True`, all lanes
  active afterward).
- Live proof post-deploy: guest session `ae3492f4ed` (caller=guest-phone)
  connected and **closed 2026-12-31 20:47** on the :8011 lane — session end
  is exactly where `_update_summary()` runs. `journalctl --user -u
  ada-guest.service --since "2026-12-31 07:58"` shows **0** occurrences of
  "memory bank" / "unassigned memory bank" — the KeyError spam is gone.

## spec_coverage

```yaml
spec_coverage:
  - item: "deploy:{target: ada-voice-prod} — merge-sweep lands on main; deploy-preflight raises approve at review; deploy-ada.sh on idc03 restarts ada-guest :8011"
    status: done
    note: "all three legs already satisfied: fix on origin/main (89638f86); request deploy-ada-voice-land-chaba-mode-summary-deploy approved by Tony and deploy-ada.sh ran rc=0 at 2026-12-31 07:58 (deploy.status=deployed, verify ok); verified live — idc03 checkout contains 31e95c3, ada-guest restarted 07:57:20, guest session closed 20:47 with zero 'memory bank' KeyErrors since deploy"
```

## lessons

- Spec-gap remainder cards for deploy items go stale within hours: this one
  was auto-carded at 00:45 and the deploy finished at 07:58 the same day —
  ALWAYS GET /card/<parent> and read `deploy.status`/`deployed_at` plus the
  comms tail before doing anything; the answer is usually already there.
- Read-only live verification over `ssh idc03` works fine in dispatch:
  `git merge-base --is-ancestor <sha> HEAD` in the prod checkout +
  `systemctl --user show <svc> -p ActiveEnterTimestamp` + a targeted
  `journalctl --since <deploy>` grep is enough to prove a deploy landed and
  the symptom stopped — no service interaction needed.
- The deploy gate's own record (`deploy.deploy_rc`, `deploy.verify`,
  `deploy.status` on the card JSON) is authoritative — cross-check it
  against journal/process evidence rather than trusting either alone.
