# Dispatch outcome — remainder: SEC-3081 deploy + verify on idc03 (attempt 2)

**Card:** `ada-voice-ws-log-hygiene-hardening-20261222-spec-gap`
**Branch:** `dispatch/20261223-041314-remainder-of-ada-voice-ws-log-`
**Result:** no-op — spec item 3 was already verified live and the card
auto-closed before this attempt started. Re-verified the live state
on idc03 this session; evidence below.

## What happened

- Attempt 1 of this card (tony-dell, 23:30) deferred correctly — sibling
  deploy card `ada-voice-deploy-sec3081-idc03-20261222` was mid-run.
- Retry (idc02, dispatch 20261222-233739) did the verification: deploy
  landed via the sibling card (idc03 `~/CascadeProjects/ada-voice`
  a12ce31 -> 972ecdc2, gates green, 7/7 units @23:34:37+07), then
  journal-verified hashed device_id / redacted api_key / keyless
  subprotocol channel=web connect. Outcome doc merged to origin/main
  as 28275c8; job trail at
  `docs/ssot/jobs/ada/2026-12-22-sec3081-idc03-deploy-verify.yml`.
- merge-sweep marked the card verified + auto-closed at 2026-12-23
  04:13 — the same minute this attempt (tony-dell rate-limit retry,
  then idc02) started. The reported "prior failure" was only a
  devin-lane rate-limit hold at session start, not a work failure.
- This attempt therefore re-verified rather than re-deployed (a second
  deploy-ada.sh would be wrong — nothing new to ship; idc03 is "behind
  4" only on later docs-only merges).

## Live re-verification (this session, ~04:15 +07)

- `ssh idc03`: checkout still @ `972ecdc2` (the SEC-3081 merge), clean.
- `systemctl --user is-active`: ada-ha-tony, ada-line-relay,
  ada-tg-relay active; `GET :8002/api/health` -> `ok:true`,
  `active_sessions:2`, `degraded:false`. (ada-dev inactive/dead since
  Dec 22 09:40 — pre-deploy, intentionally off lab instance;
  ada-ha-michael has no unit on idc03 — unrelated to this card.)
- `journalctl --user -u ada-ha-tony --since "2026-12-22 23:34:37"`:
  3 `device_id=` lines — ALL `dev-<12hex>` (dev-f71aea60786a,
  dev-16dc6be71436, dev-07d43d348e5c); **0 raw device_id**.
  All `api_key=` are `<redacted>` — **0 unredacted**, including on the
  two 403 auth-denied connects.
- `23:37:29 "WebSocket /ws?channel=web&mode=text" [accepted]` — the
  keyless-URL accept = `ada-auth`/`ada-key.*` subprotocol path live
  (the migrated webchat card transport); paired query-creds connect
  also accepted = `?api_key=` fallback intact.

## Files changed

- `dispatch-outcome-20261223-041314-remainder-of-ada-voice-ws-log-.md`
  — this file (docs-only; committed on the dispatch branch, not pushed
  — merge-sweep owns landing; card already closed).

## How to verify

- Card comms: merge-sweep auto-close note at 2026-12-23 04:13 +
  `pub milestone ... card verified` line.
- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  -> 972ecdc2.
- Journal greps above — rerun any time; counts grow but the
  `grep -v 'device_id=dev-'` / `grep -v 'api_key=<redacted>'` filters
  must stay at 0.

spec_coverage:
  - item: "3. Deploy + verify on idc03 — deploy-ada.sh after merge, journalctl shows device_id=dev-<hash> never raw, no api_key= on new connects, webchat card session connects (channel=web ready)"
    status: done
    note: "Deploy landed via sibling card ada-voice-deploy-sec3081-idc03-20261222 (idc03 @972ecdc2, gates green, units restarted 23:34:37+07). Prior dispatch verified + this session re-verified live: 0 raw device_id, 0 unredacted api_key in ada-ha-tony journal since restart; keyless channel=web [accepted] = ada-key.* subprotocol auth; card auto-closed by merge-sweep 04:13. Trail: docs/ssot/jobs/ada/2026-12-22-sec3081-idc03-deploy-verify.yml"

lessons:
  - Spec-gap remainder cards can be auto-closed by merge-sweep while a rate-limit-delayed retry is still queued — check card comms for an auto-close/verified milestone BEFORE doing work; a same-minute duplicate dispatch is expected fallout, not a new task.
  - 'fleet devin rate-limit hold' start failures leave the card queued for retry on another host — the retry can arrive after the work already landed; treat it as verify-only.
  - idc03 `git status -sb` 'behind N' on the deploy checkout is normal between deploys — later merges are docs-only dispatch outcomes; the SEC-3081 code is present at 972ecdc2 regardless.
  - ada-dev on idc03 is a disabled lab instance intentionally inactive since 2026-12-22 09:40 — not a deploy regression; ada-ha-michael has no unit there (AGENTS.md service list is aspirational/stale).
