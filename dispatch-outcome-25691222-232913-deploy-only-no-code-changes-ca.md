# Dispatch outcome — ada-voice-deploy-sec3081-idc03-20261222

Deploy-only card. Carries the SEC-3081 delta (ws credential hygiene
hardening, origin/main 972ecdc2) live on idc03 production. No code
changes were made or needed — the delta was already merged + tested
upstream (2174 pytest at merge time).

## What happened

1. **Prereq (known pitfall):** idc03's `origin` fetches tony-dell's
   LOCAL checkout via `url.ssh://tony-dell/...insteadOf` — confirmed
   live in idc03 git config. tony-dell `~/CascadeProjects/ada-voice`
   main was at a12ce31 (behind 3). ff-only merged it to origin/main
   972ecdc2 so the idc03 fetch sees the delta. Tree was clean; no
   commits created on main.
2. **idc03 state confirmed:** checkout a12ce31 clean, behind origin/main
   by exactly 8275bb8/b2bba33/972ecdc2; all 7 ada-* units active;
   deploy-ada.sh installed copy == repo canonical (no drift).
3. **Deploy:** `~/.local/bin/deploy-ada.sh` on idc03 — ff-merged
   a12ce31 -> 972ecdc2, mass-delete gate silent, tool-lint clean,
   pytest 2182 passed (231s), drain found 0 live /ws sessions, all 7
   units restarted and verified active at 23:34:37 +07.
4. **Producer verify:** all units `active`; GET
   http://127.0.0.1:8002/api/health -> `ok:true`, active_sessions:0.
5. **Consumer verify (the point of the card):**
   - Fake-key probe `device_id=deploy-verify-sec3081&api_key=ada-FAKE...`
     -> HTTP 403 (auth still enforced). Journal shows
     `device_id=dev-16dc6be71436&api_key=<redacted>` — hash verified:
     sha256('deploy-verify-sec3081')[:12] == 16dc6be71436.
   - Real auth probes using purpose key `ha-devinver` (bound device
     `devin-verify-1007`; key read from keys.json server-side, never
     printed):
     * **Subprotocol (new SEC-3081 path):** `Sec-WebSocket-Protocol:
       ada-auth, ada-key.<key>` + `x-device-id` header, clean URL
       `/ws?channel=web&mode=text` -> **101**, server echoed
       `Sec-WebSocket-Protocol: ada-auth`. Journal request line:
       `WebSocket /ws?channel=web&mode=text [accepted]` — zero
       secrets anywhere in the line.
     * **Query fallback (old client path):** `?device_id=&api_key=` ->
       **101**; journal shows `device_id=dev-07d43d348e5c
       &api_key=<redacted>` (hash == sha256('devin-verify-1007')[:12]);
       `caller=ha-devinver` session established, text-mode provider up.
   - Device-bound auth NOT broken: bound key + matching device_id
     passed `enforce_device` compare_digest on both paths.
   - Leak sweep: all 7 ada-* journals since restart — every
     `api_key=` is `<redacted>`, every `device_id=` is `dev-<12hex>`;
     zero raw occurrences.
6. **Webchat residual:** server accepts BOTH transports live (proven
   above). The subprotocol probe produced exactly the "channel=web
   with no api_key= at all" journal line the card called bonus proof.
   First real boards-WP webchat connect self-heals: query fallback ->
   successful connect clears `_queryKey` -> next connect re-probes
   subprotocol (per merged card JS).
7. **Trail:** deployment record appended to
   `docs/ssot/jobs/ada/2026-12-22-ws-credential-hygiene-hardening.yml`.

## spec_coverage

    spec_coverage:
      - item: "Step 1 — ssh idc03, confirm checkout at a12ce31-or-older and origin/main ahead by 8275bb8/b2bba33/972ecdc2"
        status: done
        note: "confirmed a12ce31 clean, behind 3; also ff'd tony-dell main (idc03 origin insteadOf-fetches dell local path)"
      - item: "Step 2 — run ~/.local/bin/deploy-ada.sh on idc03 (snapshot/fetch/ff/gates/drain/restart/verify)"
        status: done
        note: "merged a12ce31->972ecdc2; lint clean; 2182 pytest pass; 0 sessions drained; 7/7 units active"
      - item: "Step 3 — producer verify: units active + GET :8002/api/health ok:true"
        status: done
        note: "all 7 is-active; health ok:true active_sessions:0 at 23:35"
      - item: "Step 4 — consumer verify: fake-key probe 403 + journal api_key=<redacted> AND device_id=dev-<12hex>, never raw; real client connect still works"
        status: done
        note: "403 probe logged dev-16dc6be71436 (hash verified); two 101 accepts via real bound key ha-devinver on BOTH subprotocol and query paths"
      - item: "Step 5 — webchat residual: server accepts both paths; note self-heal; bonus = channel=web line with no api_key="
        status: done
        note: "bonus achieved — subprotocol probe logged 'WebSocket /ws?channel=web&mode=text' [accepted] with no api_key=; real widget self-heals per merged JS"
      - item: "Step 6 — comment outcome + evidence on the card"
        status: done
        note: "progress + final comms posted to ada-voice-deploy-sec3081-idc03-20261222"

## Files changed (this worktree only — no deploy code touched)

- `docs/ssot/jobs/ada/2026-12-22-ws-credential-hygiene-hardening.yml` —
  appended `deployment:` record with live evidence.
- `dispatch-outcome-25691222-232913-deploy-only-no-code-changes-ca.md` —
  this file.

Committed on `dispatch/25691222-232913-deploy-only-no-code-changes-ca`.
Not pushed (card does not ask for push; merge-sweep owns landing).

## How to verify

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  -> 972ecdc2
- `ssh idc03 'systemctl --user is-active ada-ha-tony'` -> active
- `ssh idc03 'journalctl --user -u ada-ha-tony --since "2026-12-22
  23:34" --no-pager | grep "WebSocket /ws"'` -> `[accepted]` lines with
  `api_key=<redacted>` and `device_id=dev-*` only.
- `curl https://idc03.taila0626a.ts.net/apps/ha/ada-tony/api/health`
  -> ok:true

## Rollback (if ever needed)

`git revert 972ecdc2` on ada-voice + redeploy, or checkout a12ce31 +
restart units — per card spec. Not needed; deploy is clean.

lessons:
- idc03 `origin` fetches tony-dell's LOCAL checkout via url.insteadOf —
  ALWAYS ff dell's ~/CascadeProjects/ada-voice main to GitHub
  origin/main before deploy-ada.sh, even when idc03's origin/main ref
  already looks current (it was — a prior fetch had run).
- Real-auth live verification without handling secrets: read the bound
  key server-side from ADA_KEYS_FILE (tony-ha/keys.json for
  ada-ha-tony), drive a raw-socket WS handshake on 127.0.0.1:8002 —
  key never enters the transcript, journal shows only redacted/hashed.
- `ha-devinver` (device devin-verify-1007) in tony-ha/keys.json is the
  purpose-built verify key — prefer it over touching real member keys
  (avoids TOFU rebinds on unbound entries).
- SEC-3081 bonus proof is easy to produce on demand: subprotocol
  handshake yields a journal line with channel=web and NO api_key= at
  all — stronger than waiting for organic webchat traffic.
