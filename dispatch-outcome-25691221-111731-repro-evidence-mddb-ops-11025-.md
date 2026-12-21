# Dispatch outcome — ada-voice phantom write-claim / Thai dispatch repro

Card: ada-voice-phantom-write-claim-thai-dispatch-20261221
Branch: dispatch/25691221-111731-repro-evidence-mddb-ops-11025- (commit 010c155e)

## What was found

The phantom gate worked as designed — `phantom_write_claim` and
`phantom_claim_revoice` both fired on the mddb-ops:11025 session
fd451a1e53 claims. The gap was downstream: `_send_claim_correction`
ended every re-voice nudge with "No tools, no markup", so the forced
correction turn could only narrate again — producing the second
unbacked verbal promise seen at 10:49:42. Two adjacent gaps:

- `_revoice_in_flight` was cleared at the FIRST `turn_complete` after
  arming, so once corrections were allowed to call tools, a mid-task
  segment boundary would consume the no-rearm guard.
- Nothing in DEVIN_INSTRUCTIONS/KANBAN told the model that a Thai
  affirmation (จัดการเลย/ทำเลย/ใช่) of a proposed card write or dispatch
  must be answered with the tool call in that same turn.

## What changed (backend/realtime_provider.py)

- New `_PROMISE_CLAIM_RE` detects forward-promise frames (I'll / I will /
  gonna / let me / dispatching; TH เดี๋ยว/จะ/จัดการให้/ส่งต่อให้) inside
  claim text that already tripped `_phantom_claim`.
- `_send_claim_correction` now branches: promise-shaped claims get a
  nudge inviting the backing tool call ("the tool call is the honest
  correction"); done-claims keep the strict "No tools" correction so an
  unprompted retry can't double-write. `confirmed=true` consent gates
  in the tool runner still apply.
- `_revoice_in_flight` persists through the correction turn's mid-task
  boundaries and releases only at its final boundary.
- DEVIN_INSTRUCTIONS + the KANBAN paragraph now state that an
  affirmation of a proposed card write/dispatch (incl. Thai
  จัดการเลย/ทำเลย) must be answered with the kanban/devin call in the
  same turn — a spoken "on it" is a phantom claim.

## Tests

`tests/test_provider_events.py`:
- `RevoiceToolCallSession` + `RevoiceToToolCallTests` — revoice →
  kanban action='file' tool call executes; done-claim nudge still says
  "No tools"; re-voice guard survives a tool-using correction turn
  (read-only call + second unbacked claim → still exactly one
  phantom_claim_revoice).
- `PromiseClaimRegexTests` — promise vs done-claim framing.

Verified: `pytest tests/test_provider_events.py` 64 passed;
`pytest tests/ -x -q` 2130 passed / 8 skipped;
`scripts/tool-lint.py` clean.

Trail: docs/ssot/jobs/ada/2026-12-21-phantom-revoice-backing-tool-call.yml

## How to verify live

Next promise-shaped phantom on ada-ha-events-tony should show a
`tool_call` (kanban/devin) inside the correction turn between the
`phantom_claim_revoice` ops event and the corrected narration.

spec_coverage:
  - item: "Inspect phantom_write_claim / phantom_claim_revoice handling and tool-calling instructions"
    status: done
    note: "backend/realtime_provider.py claim gate, re-voice nudge, confirm regex, DEVIN/KANBAN instructions all reviewed; gaps named above."
  - item: "After phantom_claim_revoice (or Thai confirm of fix/dispatch), Ada invokes the backing board/dispatch tool instead of another unbacked promise"
    status: done
    note: "Promise-claim nudges now permit/instruct the backing call; re-voice guard persists across tool-using correction turns; confirm→call instruction added for Thai affirmatives. Live behavior is model-dependent — unit path verified, ops-event observation is the live check."
  - item: "Add unit/regression test covering the revoice -> tool-call path"
    status: done
    note: "RevoiceToToolCallTests + PromiseClaimRegexTests in tests/test_provider_events.py; full suite green."

lessons:
  - "The re-voice nudge's 'No tools, no markup' tail is load-bearing — any correction path that should perform an action needs a promise/done split or it can only re-narrate."
  - "_revoice_in_flight was consumed at the first turn_complete; once correction turns can call tools, one-shot guards keyed to 'this boundary' must key to 'this turn's final boundary' (tools_pending) instead."
  - "Thai affirmative coverage already existed in _CONFIRM_RE (จัดการเลย/ทำเลย/ส่งเลย) — the missing piece was instruction-side: the model needs to be told a confirmed proposal is a same-turn call, not another promise."
