# Dispatch outcome — remainder: SEC-3081 deploy + verify on idc03

**Card:** `ada-voice-ws-log-hygiene-hardening-20261222-spec-gap`
**Branch:** `dispatch/20261222-233739-remainder-of-ada-voice-ws-log-`
**Result:** spec item 3 verified DONE live on idc03 — no code changes
needed; the sibling deploy card landed the delta and this dispatch
confirmed the production journal. Docs-only commit (this outcome +
job trail).

## What happened

- Attempt 1 (tony-dell, 23:30) correctly refused to race the sibling
  deploy card `ada-voice-deploy-sec3081-idc03-20261222`
  (25691222-232913) which was mid-`deploy-ada.sh`, then exited 1
  before the deploy finished.
- This attempt (idc02, 23:37+) found the deploy already landed:
  idc03 `~/CascadeProjects/ada-voice` @ `972ecdc2` (= origin/main,
  clean), `deploy-ada.sh` gates green (tool-lint + 2182 pytest),
  drain 0 sessions, 7/7 default `ada-*` units restarted 23:34:37+07,
  `/api/health` → `{"ok":true}`. Deploy card posted DONE 23:38.

## Live verification (journal-direct, not the deploy card's word)

`journalctl --user -u ada-ha-tony --since 23:34:37` — 4 ws connects,
all `channel=web&mode=text`:

- `device_id=dev-f71aea60786a` / `dev-16dc6be71436` /
  `dev-07d43d348e5c` — **hashed everywhere, zero raw device_id**
  (dev-16dc6be71436 == sha256("deploy-verify-sec3081")[:12], the
  deploy card's probe).
- `api_key=<redacted>` on every connect — **zero unredacted
  api_key=**, including on two 403 auth-denied connects (scrubbing
  applies before the auth verdict).
- 23:37:29 keyless `/ws?channel=web&mode=text` → `[accepted]` — no
  api_key and no device_id in the URL = **subprotocol auth path**
  (`ada-auth` / `ada-key.*`); session reached `text-mode provider
  (channel=web caller=ha-devinver)` with 48 lane tools declared.
  The paired query-creds connect also accepted = `?api_key=` fallback
  intact for old lanes.
- Fleet sweep: every `ada-*.service` journal since restart — zero
  raw `device_id=` / unredacted `api_key=` lines.
- Served card is the new code: `curl :8002/cards/ada-webchat-card.js`
  on idc03 contains the `ada-auth, ada-key.*` subprotocol offer +
  `?api_key=` fallback; boards WP embeds ride the same static mount,
  no WP-side change.

## Observation (not a spec blocker)

`ada-ha-ada` (:8006 lab) and `ada-chaba` (:8008 house persona) run the
same `pwa_server.py` but are outside `deploy-ada.sh`'s default
`ADA_SERVICES` restart list — still on pre-SEC-3081 code until their
next restart. Zero `/ws` connects on either in 24h, so nothing is
leaking; noted in the job trail as a follow-up candidate.

Job trail: `docs/ssot/jobs/ada/2026-12-22-sec3081-idc03-deploy-verify.yml`.

spec_coverage:
  - item: "3. Deploy + verify on idc03 — deploy-ada.sh after merge, journalctl shows device_id=dev-<hash> never raw, no api_key= on new connects, webchat card session connects (channel=web ready)"
    status: done
    note: "Deploy landed via sibling card ada-voice-deploy-sec3081-idc03-20261222 (idc03 @972ecdc2, gates green, 7/7 units @23:34:37, health ok). Verified live: 0 raw device_id + 0 unredacted api_key across all ada-* journals since restart; keyless subprotocol connect accepted → channel=web session w/ tools declared; served card JS carries ada-key.* code. Trail: docs/ssot/jobs/ada/2026-12-22-sec3081-idc03-deploy-verify.yml"

lessons:
  - For deploy+verify remainder cards, check sibling deploy cards FIRST — the deploy vehicle is often a separate card already mid-run; verifying the landed state beats racing deploy-ada.sh (a second run would corrupt the drain/restart window).
  - journalctl grep proof beats trusting the deploy card's comm: `grep 'device_id=' | grep -v 'device_id=dev-'` and `grep 'api_key=' | grep -v 'api_key=<redacted>'` over ALL ada-*.service units since the restart timestamp gives a fleet-wide zero-leak attestation in one pass.
  - The 'ready' WS frame isn't journaled — channel=web proof = the keyless-URL [accepted] line plus the session=<id> 'text-mode provider (channel=web …)' + lane-tools-declared lines that follow it.
  - deploy-ada.sh's default ADA_SERVICES list is not every pwa_server unit — ada-ha-ada/ada-chaba stay on stale code until their own restart (idle on /ws today, but worth a follow-up card if they should join the fleet set).
