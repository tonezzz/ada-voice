# dispatch outcome — 25691205-164826 ada-ocb-eval-service-on-idc02-

Card: `ada-ocb-eval-fixture-rot-repoint-cases-y-07e0f5` (ADA-1836) —
ada-ocb-eval.service on idc02 failing score=7/10 every 6h since
2026-12-04 06:20; repoint tests/eval_ocb/cases.yml off archived
ADA-1110 to an un-archivable fixture.

## Root cause (confirmed)

`tests/eval_ocb/cases.yml` pinned fixture card ADA-1110
(`ada-smoke-regressions-20261107`), archived out of live `/cards` on
2026-12-04 by the archive-done cap sweep (board at 630 > 600 cap).
`find_card()` exact-matches live cards only; the dead ref fell into
token scoring -> ~135-card ambiguity -> `ok=false` on
card-status-real-ref, card-context-pack, preflight-gates-readonly.
Third fixture-rot recurrence (ADA-0172/ADA-0174 Nov-27, ADA-1110
Dec-04).

## What changed

- **Board fixture card** `ada-ocb-eval-fixture` (**ADA-1837**) created
  via board-api `POST /card` + `POST /request`:
  - `column: done` — terminal, invisible to attention/next-card/
    review-digest/dispatch surfaces (those read backlog/review).
  - `action.type: manual`, `action.verified` unset — merge-sweep
    drains only verified dispatch cards; manual can't be re-armed.
  - permanently-open request `archive-guard-keep-open` (`to: devin`,
    2 options for board-invariants R1) — the archive-done cap-sweep
    exemption by design: `do_archive(cap=true)` and
    `archive-done.py plan()` both skip cards with unanswered requests;
    the verified pass needs `action.verified` which is unset.
    request-sweep ignores done cards, so it never escalates.
- **ada-voice** `tests/eval_ocb/cases.yml` — committed `7ad5b9e` on
  dispatch branch `dispatch/25691205-164826-ada-ocb-eval-service-on-
  idc02-`: all three card cases repointed ADA-1110 -> ADA-1837
  (prompt + args.card_reference + selection_confirmation). Assertions
  now check card **identity** (id `ada-ocb-eval-fixture` + ref
  `ADA-1837`) instead of content words ("regression"), so ordinary
  card edits can't rot the eval either. Header comment documents the
  fixture contract + repoint procedure.
- **idc02** `~/CascadeProjects/ada-voice/tests/eval_ocb/cases.yml` —
  overwritten with the committed bytes (sha256 `d21cea8e…`); shows
  ` M` until the dispatch merge lands and the checkout ff's (same
  self-clean pattern as the 11-27 eval repoint and 12-04 smoke fix).
- **Job trail** — `docs/ssot/jobs/ada/2026-12-05-ocb-eval-permanent-
  fixture.yml`.

## Verification

- `python3 scripts/ocb-eval.py --dry-run` (worktree): **10/10 PASS**
  (one transient board-api flake on the first run — preflight returned
  ok=false under write-lock contention right after card creation;
  clean on rerun).
- `systemctl --user start ada-ocb-eval.service` on idc02:
  `Result=success`, all 10 PASS, `score=10/10`, benchmark
  `ada-ha-scenario-reports/benchmark/ocb-eval-20261205-165702`
  written. Next 6-hourly tick (18:20 +07) uses the same file.
- Fixture card read-back: column=done, request
  `archive-guard-keep-open` status=open with no `answer` — both
  archive-done skip conditions hold.

## Follow-ups

- After the dispatch branch merges to ada-voice main, idc02's checkout
  needs one `git pull --ff-only` to clear the ` M
  tests/eval_ocb/cases.yml` hotfix (bytes identical → self-cleans).
- **Residual rot vector**: if anyone answers
  `archive-guard-keep-open` on ADA-1837, the cap-sweep exemption is
  lost. Done cards surface in no attention/review queue, and the ask
  text warns — exposure is minimal but nonzero. The verified pass
  would also archive it if `action.verified` ever became true; nothing
  stamps verified on a manual done card.
- `ocb-smoke.py` needed no change — its `_fixture_ref()` live
  resolution (1abfdb1) already self-heals.

lessons:
- archive-done has TWO passes with different guards: verified pass
  needs action.verified+aged (open requests do NOT exempt), cap pass
  skips unanswered requests — a done card with a permanently-open
  request and verified unset is un-archivable by design.
- board-api POST /card cannot set requests — create the card, then
  POST /request; `to:` non-tony avoids request-sweep escalation and
  explicit options keep board-invariants R1 (>=2 options) clean.
- Eval assertions on card CONTENT rot with every card edit; assert
  identity (id+ref in the tool's own JSON/pack output) instead.
- First eval run right after board writes can flake on board-api
  write-lock contention — rerun before diagnosing.
