# dispatch outcome — 25691208-170719 investigate-the-failure-of-ada

Card: `timer-alert-idc02-ada-ocb-smoke` — ada-ocb-smoke.service on
idc02 failing hourly; redeploy runner-agent from chaba.

## Root cause (confirmed)

`ada-ocb-smoke.service` runs `scripts/ocb-smoke.py` from idc02's
`~/CascadeProjects/ada-voice` checkout. Commit `c6bb041` ("phase-2
thin adapter — board views via board-api /board/* doors", OPS-1890)
landed on idc02 via `pull --ff-only` at **2026-12-07 16:38 +07** and
deleted the private `_pick_cards` helper — picking moved server-side
to board-api `/board/pick` behind the registered `ada_card_pick`
tool. `ocb-smoke.py` still called `bridge._pick_cards("sweep", 7, 3)`,
so every hourly run since **17:00 Dec-07** (25 consecutive failures)
died with `AttributeError: module 'ada_mcp_smoke' has no attribute
'_pick_cards'`. All other checks kept PASSing.

## What changed

- **ada-voice** `scripts/ocb-smoke.py` — committed `d2d0f4b` on
  dispatch branch `dispatch/25691208-170719-investigate-the-failure-of-ada`:
  - pick check renamed `_pick_cards sweep` → `ada_card_pick sweep`,
    now calls the registered tool (`strategy="sweep", limit=3,
    days=7`) and asserts on `doc["picks"]` — exercises the real
    `/board/pick` door plus the tool envelope.
  - preflight check clears `bridge.PENDING_NEXT_SELECTIONS` first:
    `ada_card_pick` issues selection tokens into that menu, and a
    non-empty menu correctly rejects non-menu cards with
    `selection_not_in_current_menu` — verified live when the first
    dry-run failed exactly that way before the clear was added.
- **idc02** `~/CascadeProjects/ada-voice/scripts/ocb-smoke.py` —
  overwritten with the committed bytes (sha256 `a2cb11bd…`); shows
  ` M` until the dispatch merge lands and the checkout ff's (same
  self-clean pattern as the 11-27/12-04/12-05 hotfixes).
- **idc02** `~/.local/bin/runner-agent` — re-installed via
  `install -m 0755` from `~/CascadeProjects/chaba
  scripts/board/runner-agent.py`. sha256 `a758bebf…` == chaba repo
  source == origin/master blob == `runner-tooling.manifest.json`
  pin. `_self_update`/sync-runner-tools had already converged it —
  the install was a verified byte-identical no-op.
- **Job trail** — `docs/ssot/jobs/ada/2026-12-08-ocb-smoke-pick-repoint-runner-agent-idc02.yml`.

## Verification

- `python3 scripts/ocb-smoke.py --dry-run` (worktree, live
  board-api+MDDB, read-only): **6/6 PASS** — `ada_card_pick sweep`
  3 picks `['OPS-2063','OPS-2055','KNB-1163']`.
- `systemctl --user start ada-ocb-smoke.service` on idc02:
  `Result=success`, all 6 PASS,
  `benchmark/ocb-smoke-20261208-171017` + `ocb-bench` rollup
  (153 calls, 11 tools) written to `ada-ha-scenario-reports`.
  Next hourly tick (18:00 +07) uses the same file.
- runner-agent four-way hash match (installed binary, idc02 chaba
  checkout, tony-dell chaba + origin/master blob, manifest pin).

## Follow-ups

- After the dispatch branch merges to ada-voice main, idc02's
  checkout needs one `git pull --ff-only` to clear the ` M
  scripts/ocb-smoke.py` hotfix (bytes identical → self-cleans).
- Smoke checks now ride the public tool surface — a future bridge
  rename of `ada_card_pick` or a `picks` envelope change will fail
  the smoke the same way (loud, hourly — acceptable tripwire).

lessons:
- Phase-2 adapter (c6bb041) deleted private helpers (_pick_cards,
  _sweep_*) that scripts/ocb-smoke.py reached into — smoke scripts
  calling bridge._private() break silently-ish on refactors; prefer
  the registered @mcp.tool() surface.
- ada_card_pick populates PENDING_NEXT_SELECTIONS with one-time
  tokens; a non-empty menu makes _selection_gate reject
  non-menu card_reference (selection_not_in_current_menu) — any
  multi-tool smoke must reset the menu between pick and preflight.
- runner-agent on idc02 was already converged (sha256 == manifest
  pin == origin/master) — _self_update/sync-runner-tools heal drift
  before manual redeploys; verify hashes before assuming drift.
