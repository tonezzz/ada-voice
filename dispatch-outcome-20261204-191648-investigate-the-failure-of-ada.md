# dispatch outcome — 20261204-191648 investigate-the-failure-of-ada

Card: `timer-alert-idc02-ada-ocb-smoke` (attempt 2) — investigate
`ada-ocb-smoke.service` failure on idc02 + redeploy runner-agent from
chaba to idc02.

## Root cause (smoke service)

`ada-ocb-smoke.service` failed every hour since 05:00 +07 with
exit-code. Journal shows the cascade starts at `find_card ADA-1110`:
`LookupError: card reference 'ADA-1110' matched 131 cards` — the fixture
ref has 0 live hits, so `bridge.find_card()` falls through exact
id/ref/alias matching into token scoring and ties 131 cards.
`ada_context_pack` ("card snapshot missing") and `ada_preflight` fail
downstream for the same reason.

Trigger pinned via chaba git log: commit `7e95f2c6478` at
**2026-12-04 04:25 +07** moved `ada-smoke-regressions-20261107.yml`
(ref ADA-1110, the fixture chosen by the 11-27 fix) into
`cards/archive/`. First failed run: 05:00. This is the **third**
fixture-rot recurrence (ADA-0172 → ADA-1110 → archived) — the pinned-ref
approach was guaranteed to keep breaking.

## What changed

- **ada-voice** `scripts/ocb-smoke.py` — committed `1abfdb1` on dispatch
  branch `dispatch/20261204-191648-investigate-the-failure-of-ada`:
  new `_fixture_ref(bridge)` resolves one live card per run — first
  `done`-column card by id from `bridge._board_cards()` (570 live cards,
  470 done; deterministic, currently OPS-1558 / `2026-11-30-eddd81`).
  `find_card`, `ada_context_pack`, and `ada_preflight` all use it, so
  card archiving can never strand the fixture again. Check renamed to
  `find_card fixture`; resolved ref appears in the detail string.
- **idc02** `~/CascadeProjects/ada-voice` — `scripts/ocb-smoke.py`
  overwritten with the committed bytes (sha256 `38aafbca…`); shows ` M`
  until the dispatch merge lands and the checkout ff's (same
  self-clean pattern as the 11-27 run).
- **idc02** `~/.local/bin/runner-agent` — re-installed via
  `install -m 0755` from `~/CascadeProjects/chaba/scripts/board/runner-agent.py`.
  sha256 `818411773b38…` == chaba checkout file == origin/master file ==
  `runner-tooling.manifest.json` pin. Drift had already self-healed
  (sync-runner-tools/_self_update); the copy is a verified no-op.
- **Job trail** — `docs/ssot/jobs/ada/2026-12-04-ocb-smoke-live-fixture-runner-agent-idc02.yml`.

## Verification

- `python3 scripts/ocb-smoke.py --dry-run` (worktree): all 6 checks PASS
  (fixture OPS-1558, wall 6.0s).
- `systemctl --user start ada-ocb-smoke.service` on idc02: `Result=success`,
  all 6 PASS, `benchmark/ocb-smoke-20261204-192454` + ocb-bench rollup
  written to ada-ha-scenario-reports. Next hourly tick (20:00 +07) uses
  the same fixed file.
- `sha256sum ~/.local/bin/runner-agent` = `818411773b384c8d97ec5e1d073697a487764880358bdd048395242bab8b7f65`
  = manifest pin.

## Follow-ups

- After the dispatch branch merges to ada-voice main, idc02's checkout
  needs one `git pull --ff-only` to clear the ` M scripts/ocb-smoke.py`
  hotfix (bytes identical → self-cleans, per 11-27 precedent).
- `find_card` still token-scores dead strict refs (`^[A-Z]+-\d+$`) into
  noisy N-card ambiguity LookupErrors — the fail-fast proposed in card
  comms 11-27 was never implemented. Worth a card if it bites real
  callers; the smoke no longer depends on it.
- chaba checkout on idc02 is ~44 behind origin/master; hourly
  `chaba-repo-sync.timer` owns it (runner-agent.py identical either way).

lessons:
- Smoke fixtures pinned to card refs rot on every archive move —
  resolve the fixture live per run (first done-column card by id) so
  archiving can't strand it; this is the 3rd recurrence of the pattern.
- `journalctl --user -u <svc>` on the host + `git log` on the card repo
  pins trigger timing exactly — the 04:25 archive commit matched the
  first 05:00 failure to the minute.
- Check `sha256sum` of BOTH installed tool and repo source AND the
  runner-tooling manifest pin before "redeploying" — sync-runner-tools
  had already healed runner-agent; the copy was a verified no-op.
- `systemctl --user start <oneshot>.service` is the established verify
  path — it runs the real unit incl. ExecStartPost bench rollup.
