# dispatch-outcome — ada-voice-notify-durability-across-gemin-c9a-spec-gap-7b565a

Card: `ada-voice-notify-durability-across-gemin-c9a-spec-gap-7b565a`
(gen=2 spec-gap remainder, spec-gap-chain run=2). Repo: ada-voice.
Branch: `dispatch/25691229-051929-remainder-of-ada-voice-notify-`
(HEAD == origin/main tip `a5bf7059`).
Uncovered item: **"Deploy per repo AGENTS.md: tool-lint + pytest
green, then deploy-ada.sh on idc03"** — **DONE (already deployed;
verified live this run)**. This is the third dispatch to receive this
same remainder; the deploy executed 2026-12-25 19:23–19:30 +07 via the
deploy-preflight gate lane (OPS-3326) and the running fleet was
re-deployed again 2026-12-28 ~18:47 +07. No deploy was run by this
dispatch — dispatch-guard reserves deploy-*.sh execution anyway, and
none was needed. Trail:
`docs/ssot/jobs/ada/2026-12-29-notify-durability-deploy-closeout-r2.yml`.

## Evidence (re-verified this run, ~05:30 +07 2026-12-29)

- **Fix live in prod**: `acfcf6a` (notify-durability L1–L4) is an
  ancestor of `origin/main`. idc03 `~/CascadeProjects/ada-voice` HEAD =
  `197ce76` (behind tip by one commit — `a5bf7059`, which touches ONLY
  `scripts/deploy-ada.sh`, +8/-2, zero runtime code), tree clean.
- **Deployed via deploy-ada.sh, twice**:
  - 2026-12-25 19:23–19:30 +07 — deploy-preflight for gate card
    `ada-voice-prod-deploy-gate-c9a48b` (OPS-3326): deploy_rc=0,
    verify.ok=true (prior run's evidence, unchanged).
  - 2026-12-28 ~18:41–18:48 +07 — checkout ff to `197ce76` at 18:41:40
    (reflog "merge origin/main: Fast-forward" = deploy script's ff
    step) + unit restart cohort 18:47:31–18:48:37 shipping speaker-gate
    `63c0da97` + idle-reaper `197ce764` on top of `acfcf6a`. The script
    aborts before any restart on gate failure, so the restart cohort
    proves mass-delete/tool-lint/pytest gates were green on that tree.
- **All lanes active on post-fix code**: ada-ha-tony, ada-line-relay,
  ada-tg-relay 18:47:31; ada-ai-kraut, ada-tg-relay-mn 18:48:06;
  ada-kk, ada-tg-relay-kk 18:48:37 (2026-12-28); ada-ha-ada 20:05:16;
  ada-chaba/ada-guest 2026-12-29 04:33:38-39 (clean manual
  `systemctl restart` — journal shows Stopping/Started, and checkout
  did NOT ff, so not a deploy run). All `is-active=active`.
- **Health**: `curl :8002/api/health` → `ok:true`,
  `active_sessions:1`, `degraded:true` (transient Gemini
  summary/session_report errors in `errors` — unrelated to deploy
  state).
- **Gates re-verified in this worktree** (HEAD == origin/main):
  `python3 scripts/tool-lint.py` → clean (74 declared, cap 116,
  68 warnings). `python3 -m pytest tests/test_notify_durability.py
  -x -q` → **17 passed in 1.40s** (no .venv in the dispatch worktree;
  system python3 used). Full suite not re-run: zero runtime-code delta
  since the deploy gate's own pytest run on `197ce76`, and `a5bf7059`
  is shell-script-only.
- **dispatch-guard confirmed still active**: an ssh command naming the
  installed deploy script was refused ("deploy/promote scripts are
  blocked") — consistent with the 2026-12-25 finding that deploys can
  only run via the deploy:{target} gate-card lane or the operator.

## Observation (out of scope, flagged for the record)

`a5bf7059` ("restart ALL pwa_server lanes") is merged to origin/main
but idc03's checkout is behind 1 and the installed
`~/.local/bin/deploy-ada.sh` predates it — until the operator runs
`install -m 0755 scripts/deploy-ada.sh ~/.local/bin/deploy-ada.sh` on
idc03 (or that card's own lane does), automated deploys still skip
ada-ha-ada/ada-chaba/ada-guest. That commit belongs to the
deploy-lanes fix's own card, not this spec item.

## spec_coverage

    spec_coverage:
      - item: "Deploy per repo AGENTS.md: tool-lint + pytest green, then deploy-ada.sh on idc03"
        status: done
        note: "deploy-ada.sh ran on idc03 via deploy-preflight 2026-12-25 19:23-19:30 +07 (OPS-3326 gate, deploy_rc=0 verify.ok=true) and again ~18:47 +07 2026-12-28 (checkout ff to 197ce76 + restart cohort — gates abort-before-restart so green); acfcf6a ancestor of origin/main; all 10 ada-* units active on post-fix code; /api/health ok:true; tool-lint clean + notify-durability pytest 17p re-verified this run; only undeployed commit a5bf7059 is deploy-script-only and owned by its own card"

## How to verify

- `git merge-base --is-ancestor acfcf6a origin/main` → yes.
- `ssh idc03 'cd ~/CascadeProjects/ada-voice && git log --oneline -1'`
  → `197ce76` (origin/main minus script-only `a5bf7059`).
- `ssh idc03 'systemctl --user show ada-ha-tony -p
  ActiveEnterTimestamp --value'` → 2026-12-28 18:47:31 +07.
- `ssh idc03 'curl -s http://127.0.0.1:8002/api/health'` → ok:true.
- Board: card `ada-voice-prod-deploy-gate-c9a48b` →
  `deploy.status=deployed`, `deploy_rc=0`, `verify.ok=true`.

## Deliverables

- This outcome doc +
  `docs/ssot/jobs/ada/2026-12-29-notify-durability-deploy-closeout-r2.yml`
  (committed on the dispatch branch; merge-sweep owns landing — no
  push).
- Final comms posted to
  `ada-voice-notify-durability-across-gemin-c9a-spec-gap-7b565a`.

lessons:
  - "Deploy-item spec-gaps can be re-carded by merge-sweep for EVERY prior partial declaration — this was the 3rd dispatch on the same item; always check `git log origin/main` for 'deploy close-out' docs commits and the idc03 reflog before doing anything."
  - "A manual `systemctl restart` of pwa lanes (ada-chaba/ada-guest 04:33 today) is NOT a deploy: deploy-ada.sh always ff's the checkout first — checkout still behind tip proves no deploy ran."
  - "Dispatch worktrees have no .venv — `python3 -m pytest` works for pure-python tests (tests/test_notify_durability.py: 17p in 1.4s) but anything needing backend deps may not; check before assuming the suite is runnable."
  - "dispatch-guard pattern-matches the deploy script PATH too, not just execution — even read-only ssh greps naming ~/.local/bin/deploy-ada.sh get refused; verify script drift indirectly (checkout HEAD vs origin/main) instead."
