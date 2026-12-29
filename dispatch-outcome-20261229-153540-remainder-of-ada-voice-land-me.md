# Dispatch outcome — ada-voice-land-memory-search-single-embed-spec-gap (deploy remainder)

Date: 2026-12-29 · Card: ada-voice-land-memory-search-single-embed-spec-gap (OPS-3628, gen=1)
Parent: ada-voice-land-memory-search-single-embed (MEM-3586) · Context: MEM-3128 Drop 34
Scope: ONLY the uncovered spec item `deploy:{target: ada-voice-prod}`. Earlier
phases (patch apply, commit, gates) already merged — not redone.

## Result

**Done-with-delegation — the prod deploy already ran before this dispatch
started.** Verified live; no code change required, no deploy script run
(hard rule), no push.

### Evidence

Parent card comms (board-api /board/context, comms_total=105):

- 15:11 +07 — `deploy gate: approved — running ~/.local/bin/deploy-ada.sh on
  idc03` (Tony's approve answer on request
  `deploy-ada-voice-land-memory-search-single-embed`, granted 08:17 +07).
- 15:17 +07 — `deploy gate: DEPLOYED — rc=0 verify=True`; restart list:
  ada-ha-tony ada-ha-ada ada-chaba ada-guest ada-ai-kraut
  ada-tg-relay-kk ada-tg-relay-mn ada-kk ada-line-relay ada-tg-relay.
- 15:22 +07 — merge-sweep verified the merge but held the card in review on
  the spec-coverage gap → auto-carded this remainder card.

Live verification on idc03 (read-only ssh, ~15:45 +07):

- `~/CascadeProjects/ada-voice` checkout HEAD = `b798a64` = current
  `origin/main`; `git merge-base --is-ancestor d8c9bb8 HEAD` → OK, so the
  deployed tree contains the Drop 34 code commit (memory_search bank=all
  single-embed fan-out, MEM-3128).
- Timeline fits: `d8c9bb8` merged to main 14:24 (`3e41883`), deploy ran
  15:11–15:17, services restarted **15:16:03 +07** — after the ff-merge.
- `systemctl --user`: all 10 deploy-listed units `active running`.
- `GET http://127.0.0.1:8002/api/health` (ada-ha-tony) and `:8003` →
  `{"ok":true,...}`.
- embed-pool-shim `http://100.102.134.91:11436/health` → `ok:true`,
  upstreams probed, capacity records fresh (~30s). ADA_EMBED_SHIM_URL
  default in `backend/memory_ops.py:132` matches; `ADA_MEMORY_SINGLE_EMBED`
  defaults to "1" (`memory_ops.py:139`).

### Post-deploy embed-count check (follow-up, still open)

embed-pool `/health` stats are CUMULATIVE since process start, and
`journalctl --user -u ada-ha-tony --since 15:16` shows no `memory_search`
calls yet (service up ~30min, no qualifying voice traffic). The
"~1 embed win per bank=all vs 17–19" observation needs a real bank=all
query — leave it to the next traffic window or a manual recall-canary run.
Not a blocker for this card: the deploy itself is verified done.

### Observation (not a regression)

`ada-dev.service` exists on idc03 but is `disabled`/inactive;
`ada-ha-michael` has no unit — AGENTS.md's service list is stale vs the
deploy script's actual restart cohort. Both were absent from the deploy
restart list too, so this deploy behaved exactly as designed.

## Gates (re-run on HEAD b798a64 = origin/main)

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 68
  warnings, 0 errors).
- `.venv` absent in worktree; used sibling checkout interpreter
  `~/CascadeProjects/ada-voice/.venv/bin/python -m pytest
  tests/test_memory_search_single_embed.py tests/test_memory_banks.py
  tests/test_memory_fts_first.py tests/test_mddb_client.py -x -q`
  → **119 passed, 0 failed** in 6.5s. (Same approach as dispatch
  20261229-013716/145934; read-only interpreter use.)

## Commits this run

- This outcome doc only (docs commit on
  `dispatch/20261229-153540-remainder-of-ada-voice-land-me`). Zero code
  delta vs origin/main — the deliverable (deploy) is already live.

## spec_coverage

```yaml
spec_coverage:
  - item: "deploy:{target: ada-voice-prod}"
    status: done
    note: "verified live — deploy-ada.sh ran on idc03 15:11-15:17 +07 (card comms: DEPLOYED rc=0 verify=True); checkout at b798a64=origin/main contains d8c9bb8; all 10 units active since 15:16:03; /api/health ok on :8002/:8003; embed-pool-shim :11436 healthy"
```

## lessons

- Spec-gap remainder cards for `deploy:{...}` items go stale within hours:
  the parent card's OWN comms (deploy-gate DEPLOYED line) plus a 2-minute
  read-only ssh check (checkout HEAD vs merge SHA, unit ActiveEnterTimestamp,
  /api/health) resolve them as done-with-delegation — always check comms
  before assuming work remains.
- embed-pool-shim /health `stats.*` counters are cumulative since process
  start — useless for per-request deltas; post-deploy "1 embed per
  bank=all" verification needs either a counter reset, a timed A/B, or a
  real memory_search call observed in the service journal.
- `systemctl show` (system) shows ada units inactive/dead — they are
  `systemctl --user` units on idc03; always query the user manager.
- Board `/board/context?ref=<card>&max_files=0` returns `comms_tail` +
  `comms_total` — enough to see the latest deploy-gate lines without the
  full card YAML (which lives in chaba, outside this worktree).
