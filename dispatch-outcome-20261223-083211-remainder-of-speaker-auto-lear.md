# dispatch-outcome — speaker-auto-learn-quarantine-impl-spec-gap

Card: `speaker-auto-learn-quarantine-impl-spec-gap` (spec_coverage
gap auto-carded from `speaker-auto-learn-quarantine-impl`, OPS-3106).
Repo: ada-voice. Branch:
`dispatch/20261223-083211-remainder-of-speaker-auto-lear`.

## What this dispatch covered

The parent impl dispatch (20261223-080532) declared exactly one spec
item uncovered: **"then deploy-ada.sh on idc03"** — it could not deploy
in-session because deploy-ada.sh ff-merges `origin/main` and the change
had to land via merge-sweep first. This dispatch ran that deploy.

## Deploy evidence (idc03)

- Pre-state: `~/CascadeProjects/ada-voice` clean on `main` @ `972ecdc2`;
  `origin/main` ahead by the quarantine merge `6cd77e1` plus
  docs-only dispatch outcomes. Installed `~/.local/bin/deploy-ada.sh`
  byte-identical to repo canonical (self-drift gate passes;
  `scripts/deploy-ada.sh` untouched by the pending diff).
- `~/.local/bin/deploy-ada.sh` on idc03:
  - ff-merge `972ecdc2 -> 6cd77e1b8af` (contains `2585d2b` —
    foreign-print gate + quarantine flag + contested-session
    suppression + speaker_profiles quarantine/release + pwa_server
    on_quarantine wire)
  - tools snapshot synced: 81 tool rows
  - mass-delete gate: silent
  - tool-lint: clean (68 pre-existing warnings)
  - pytest: **2200 passed**, 33 subtests, 225s
  - drain: 1 live /ws session on ada-ha-tony held the full 45s grace,
    restarted anyway (per-turn transcript append — nothing lost)
  - restart + verify: **7/7 units active** — ada-ha-tony,
    ada-ai-kraut, ada-tg-relay-kk, ada-tg-relay-mn, ada-kk,
    ada-line-relay, ada-tg-relay
- Post-deploy verify: HEAD = `6cd77e1`, tree clean;
  `backend/speaker_id.py` carries the quarantine code (19 refs),
  `tools.d/speaker_profiles.py` the actions (3 refs), `pwa_server.py`
  the `on_quarantine` wire (2 refs); `GET :8002/api/health` ->
  `ok:true`; journal since restart shows no tracebacks and live
  `voice.speaker_id` identify logging; `/api/speakers` 401s
  unauthenticated as designed.

## Trail

`docs/ssot/jobs/ada/2026-12-23-speaker-auto-learn-quarantine-deploy.yml`
— deploy record with evidence + watch items.

No code changes in this worktree — deploy-only remainder. Outcome doc
+ trail yml committed on the dispatch branch; not pushed (merge-sweep
owns landing).

## How to verify

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  -> `6cd77e1`
- `ssh idc03 'systemctl --user is-active ada-ha-tony ada-ai-kraut
  ada-tg-relay-kk ada-tg-relay-mn ada-kk ada-line-relay ada-tg-relay'`
  -> 7× active
- `ssh idc03 'curl -fsS http://127.0.0.1:8002/api/health'` -> ok:true
- `ssh idc03 'journalctl --user -u ada-ha-tony --since "<deploy time>"
  --no-pager | grep speaker'` -> voice.speaker_id lines; watch for
  `speaker_quarantine` ops events on future auto-set.

## Rollback (if ever needed)

`git revert 6cd77e1`-range on ada-voice + redeploy, or checkout
`972ecdc2` + restart units — per AGENTS.md deploy flow. Not needed;
deploy is clean.

spec_coverage:
  - item: "then deploy-ada.sh on idc03"
    status: done
    note: "ran ~/.local/bin/deploy-ada.sh on idc03: merged 972ecdc2->6cd77e1, tool-lint clean, 2200 pytest pass, drain honored, 7/7 units active; post-verify HEAD=6cd77e1 + health ok + speaker_id live in journal"
  - item: "(1) foreign-print gate inside SpeakerIdentifier.auto_learn"
    status: done
    note: "already merged upstream as 2585d2b — verified present in deployed tree (parent dispatch declared done; this dispatch confirms it is what shipped)"
  - item: "(2) meta[quarantined] flag + speaker_profiles quarantine/release + on_quarantine ops-event"
    status: done
    note: "same — shipped in 6cd77e1; grep-verified on idc03 checkout"
  - item: "(3) SpeakerSession contested-event counter suspending auto_learn"
    status: done
    note: "same — shipped in 6cd77e1"
  - item: "Tests in tests/test_speaker_id.py + speaker_profiles tool tests; deploy gates tool-lint+pytest"
    status: done
    note: "18 new tests upstream; gates re-ran inside deploy-ada.sh on idc03 itself (2200 passed)"

lessons:
  - "Deploy-spec-gap remainders CAN run in-session: once the impl branch is merged to origin/main, ssh idc03 + ~/.local/bin/deploy-ada.sh is the whole job — the script re-runs both gates itself."
  - "idc03 checkout was 8 commits behind (docs-only merges included) — deploy-ada.sh ff-merges whatever origin/main holds; that's the designed flow, no need to cherry-pick."
  - "Pre-deploy drift check is cheap insurance: diff installed ~/.local/bin/deploy-ada.sh vs repo scripts/deploy-ada.sh and confirm scripts/deploy-ada.sh isn't in the pending diff (self-drift gate compares pre-merge)."
  - "Live-session drain will often expire on a busy ada-ha-tony — that's expected; per-turn transcript append means the cut reply loses nothing already spoken."
