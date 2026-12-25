# dispatch-outcome — ada-voice-notify-durability-across-gemin-c9a48b-spec-gap (run=4)

Card: `ada-voice-notify-durability-across-gemin-c9a48b-spec-gap` (gen=1,
spec-gap-chain run=4). Repo: ada-voice. Branch:
`dispatch/20261226-000708-remainder-of-ada-voice-notify-`.
Uncovered item: **"Deploy per repo AGENTS.md: tool-lint + pytest green,
then deploy-ada.sh on idc03"** — **DONE**: the deploy executed 2026-12-25
19:23–19:30 +07 via the designed deploy-preflight lane (gate card
`ada-voice-prod-deploy-gate-c9a48b` / OPS-3326, approved on the board).
This run verified the post-deploy state; no deploy was run by this
dispatch (dispatch-guard reserves that anyway). Trail:
`docs/ssot/jobs/ada/2026-12-26-notify-durability-deploy-closeout.yml`.

## Evidence (all re-verified this run, ~00:10 +07 2026-12-26)

- **Deploy executed**: `deploy-preflight.service` journal on idc03 —
  started 19:23:08, `ada-voice-prod-deploy-gate-c9a48b: deploy deployed`
  19:30:40, finished rc=0 19:30:48 (~7.7min wall / 2min CPU = script's
  own mass-delete/tool-lint/pytest gates + /ws drain + 7-unit restart +
  health verify; deploy-ada.sh aborts before restart on gate failure, so
  rc=0 ⇒ gates green).
- **Gate card stamped**: `deploy.status=deployed`,
  `deployed_at=2026-12-25 19:30`, `deploy_rc=0`,
  `verify={ok:true,status:200}`; column=done. Comms: "deploy gate:
  approved — running ~/.local/bin/deploy-ada.sh on idc03" 19:23 →
  "DEPLOYED — rc=0 verify=True" 19:30.
- **idc03 checkout**: `~/CascadeProjects/ada-voice` HEAD = `6bddca1` ==
  `origin/main` tip, tree clean. `git merge-base --is-ancestor acfcf6a
  origin/main` → yes (notify-durability L1–L4 merged). Diff
  `155c6039..6bddca1` is docs-only → deployed code == current tip.
- **Units**: all 7 `is-active=active`, `ActiveEnterTimestamp` 19:29:30 –
  19:30:35 +07 (post-deploy cohort; supersedes the 19:01–19:02 first
  deploy). `ada-ai-kraut` — the last unit previously on pre-fix code —
  restarted 19:30:05.
- **Health**: `curl :8002/api/health` → `ok:true, degraded:false,
  active_sessions:0`.
- **Gates (this worktree, HEAD == origin/main)**: `python3
  scripts/tool-lint.py` → clean (74 declared, cap 116, 68 warnings).
  pytest not re-run: zero code delta since last green suite (2259p/5s/
  33sub on 155c6039) and the deploy's own pytest gate passed rc=0 during
  the 19:23–19:30 run.
- **L4 observability**: no new-code journal lines since 19:30 — expected
  (they fire only on resumption-handle change / context rotate / notify
  carry-over / >120s client silence; 0 active sessions). First live
  sighting was already recorded pre-restart (`resumption handle updated
  resumable=True` on :8007 at 11:17).

## spec_coverage

    spec_coverage:
      - item: "Deploy per repo AGENTS.md: tool-lint + pytest green, then deploy-ada.sh on idc03"
        status: done
        note: "deploy-ada.sh ran on idc03 via deploy-preflight for OPS-3326 gate 2026-12-25 19:23-19:30 +07: deploy_rc=0 (gates+drain+restart+verify all green), gate card deploy.status=deployed verify.ok=true; idc03 checkout=6bddca1==origin/main tip clean, all 7 units restarted 19:29-19:30 active, /api/health ok:true; acfcf6a ancestor confirmed; tool-lint clean re-verified this run"

## How to verify

- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'` → `6bddca1`.
- `ssh idc03 'systemctl --user show ada-ha-tony -p ActiveEnterTimestamp --value'` → 2026-12-25 19:29:30 +07 (same for all 7 units).
- Board: card `ada-voice-prod-deploy-gate-c9a48b` → `deploy.status=deployed`, `deploy_rc=0`, `verify.ok=true`.
- `journalctl --user -u deploy-preflight.service --since "2026-12-25 19:23"` on idc03 → "deploy deployed".

## Deliverables

- This outcome doc + `docs/ssot/jobs/ada/2026-12-26-notify-durability-deploy-closeout.yml`
  (committed on the dispatch branch; merge-sweep owns landing — no push).
- Final comms posted to `ada-voice-notify-durability-across-gemin-c9a48b-spec-gap`.

lessons:
  - "Spec-gap remainder whose only uncovered item is a deploy can close as done-with-evidence once the designed lane (deploy:{target} gate card -> deploy-preflight -> deploy-ada.sh) stamps deploy.status=deployed + deploy_rc=0 + verify.ok — re-verify idc03 checkout==origin/main tip and unit ActiveEnterTimestamps rather than re-running anything."
  - "deploy-preflight.service runs every ~4min; a deploy execution shows as a multi-minute run (pytest gate inside) ending with '<card>: deploy deployed' — distinguish it from the routine 3-5s no-op runs by CPU time and the deploy line."
  - "idc03 can take TWO deploys in one evening (19:01 and 19:23-19:30): the second lands docs merges on top; always compare checkout HEAD to CURRENT origin/main tip, not to the commit deployed earlier."
