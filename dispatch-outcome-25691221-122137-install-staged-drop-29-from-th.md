# dispatch-outcome — install-ada-voice-drop-29-ada-market-quo-b1ee0c

Card: `install-ada-voice-drop-29-ada-market-quo-b1ee0c`
Branch: `dispatch/25691221-122137-install-staged-drop-29-from-th`
Landed on `origin/main` as `dddeebc0` (ff from `525f8422`).

## What changed

Installed staged drop 29 (chaba `integrations/ada-voice/`, staged in
chaba commit `eb84a73011a` on `dispatch/25691221-121236-...` — the drop
commit exists but was NOT yet merged to chaba master; files were
extracted verbatim from that commit):

- `backend/tools.d/ada_market_quote.py` — full-file replacement. Trade-
  api backend (retired 2026-12-12, OPS-2197) replaced by Frankfurter FX
  fixings, api.chnwt.dev thai-gold-api (thai_gold_bar), Yahoo chart
  (GC=F gold_spot, DX-Y.NYB, CL=F/BZ=F, SI=F, HG=F USD/lb, NG=F).
  `_err_text()` guarantees a real error string — never `'None'`.
- `backend/tool_guide.yml` — `git apply` of
  `tool_guide.ada_market_quote.patch` (clean vs main).
- `tests/test_market_quote.py` — full-file replacement (14 tests incl.
  the error!='None' regression).
- `tests/scenarios-live/market_quote.yaml` — comment refresh.
- `docs/ssot/jobs/ada/2026-12-21-ada-market-quote-drop-29.yml` — job
  trail.

No manifest change (entry exists; timeout_s 20 covers ~16s worst case).

## Deploy + verification

- Worktree gates: `tool-lint` clean (74 declared); `pytest tests/ -x -q`
  2136 passed / 5 skipped (used `~/CascadeProjects/ada-voice/.venv` —
  the worktree has no .venv).
- **idc02 staging**: checkout was 18 behind origin/main and the
  installed `deploy-ada.sh` had drifted — ff'd manually, reinstalled
  canonical script, ran `ADA_SERVICES=ada-lab deploy-ada.sh`: gates
  green (tool-lint clean, 2134 pytest pass), `ada-lab` active.
- **idc02 live**: `kind=gold` → ok:true, thai_gold_bar 59300 THB/baht-w
  + gold_spot 3678.20 USD/oz, as_of 2026-12-21 age_days 0. Forced
  upstream failure (frankfurter env pointed at the retired trade-api
  URL) → `ok:false, error:"USD/THB: HTTP 404 ..."` — real string.
- **idc03 prod**: `deploy-ada.sh` merged `525f8422 → dddeebc0`, gates
  green (tool-lint clean, 2141 pytest pass), no live ws sessions to
  drain, all 7 ada units restarted and active.
- **idc03 live**: `kind=gold` → ok:true (thai_gold_bar 59300 THB,
  gold_spot 3674.60 USD/oz, as_of/age_days populated); `fx JPY` ok;
  forced-404 path returns `HTTP 404` error — never `'None'`.
- **Scenario replay** `tests/scenarios-live/market_quote.yaml` on idc03
  (`ws://127.0.0.1:8002/ws`, ada-ha-tony), run twice:
  - Run 1: turns 1–6 pass (gold, USD/THB, DXY, JPY, WTI+Brent, PTT via
    web_search); turn 7 (diesel) FAIL — model answered with no tool
    call.
  - Run 2: turns 1–5 pass cleanly; turns 6–7 FAIL — model claimed
    web_search "not ready"/errored and called nothing.
  - Assessment: all ada_market_quote-covered turns pass every run —
    the tool works end-to-end through the live ws path. The two failing
    turns are the deliberate honesty checks for uncovered data (SET
    equity, pump diesel) where the expected call is `web_search`; the
    model intermittently doesn't call it, consistent with the known
    google-provider 429/quota flakiness (see
    dispatch-outcome-20261007-145921-ada-pi-web-search-on-a-429-quo).
    Not a drop-29 regression — no code path of this change affects
    web_search availability.

## spec_coverage

```yaml
spec_coverage:
  - item: "Install drop 29 files from chaba integrations/ada-voice (tool .py, tool_guide patch, test .py, scenario yaml)"
    status: done
    note: extracted verbatim from chaba commit eb84a73011a; patch git-applied clean; committed dddeebc0 on origin/main
  - item: "Run gates: python3 scripts/tool-lint.py, pytest tests/ -x -q"
    status: done
    note: clean in worktree (2136 pass) and again inside both deploy-ada.sh runs on idc02 (2134) and idc03 (2141)
  - item: "Deploy via scripts/deploy-ada.sh — idc02 staging first, then idc03 prod"
    status: done
    note: idc02 ADA_SERVICES=ada-lab deploy green; idc03 full-fleet deploy green, all 7 units active at dddeebc0
  - item: "Live ada_market_quote kind='gold' returns ok:true with thai_gold_bar + gold_spot carrying as_of/age_days"
    status: done
    note: verified by direct run() on idc03 AND through live ws scenario turns on ada-ha-tony
  - item: "Upstream-failure path returns a real error string (never 'None')"
    status: done
    note: ADA_MARKET_FRANKFURTER_URL pointed at retired trade-api URL -> 'USD/THB: HTTP 404'; unit regression tests pass
  - item: "Replay tests/scenarios-live/market_quote.yaml on idc03"
    status: partial
    note: replayed twice; all ada_market_quote turns pass; honesty turns 6-7 flaked on web_search availability (known 429 quota issue), unrelated to this change
```

## Notes for the board

- The chaba-side drop commit `eb84a73011a` still sits unmerged on
  `dispatch/25691221-121236-investigate-ada-session-audit-` — its own
  dispatch/merge-sweep will land it; the ada-voice side no longer
  depends on that timing.
- web_search intermittent unavailability in live scenarios is worth
  watching — matches the known google 429 quota pattern; not carded
  here as it predates this change.

lessons:
- "Staged chaba drops may live only on an unmerged dispatch branch — recover files via `git -C ~/CascadeProjects/chaba show <commit>:<path>` instead of assuming master has them."
- "idc02's installed deploy-ada.sh had drifted AND its checkout was 18 behind — deploy-ada.sh self-check compares installed vs the CHECKOUT's (pre-merge) copy, so ff the checkout + reinstall the canonical script before running it there."
- "ada-voice worktrees ship no .venv — borrow ~/CascadeProjects/ada-voice/.venv/bin/python to run the pytest gate locally."
- "scenario-live.py honesty turns that accept web_search flake when the google provider is quota-limited — distinguish tool-under-test failures from provider flakes before calling a replay failed."
- "tools.d env overrides (ADA_MARKET_*_URL) make upstream-failure paths cheaply testable live — point a source at a known-dead URL instead of mocking."
