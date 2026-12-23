# dispatch-outcome — speaker-auto-learn-quarantine-impl

Card: `speaker-auto-learn-quarantine-impl` (OPS-3106), repo ada-voice.
Branch: `dispatch/20261223-080532-blocked-on-design-decision-imp`,
commit `2585d2b` — pushed to origin for merge-sweep.

## Design pick

The card was BLOCKED on Tony's option choice for
`speaker-auto-learn-quarantine`. Board comms show he answered the
request at **2026-12-23 06:37**: "Hybrid (recommended): foreign-print
gate in auto_learn + quarantine flag + contested-session suppression".
Implemented exactly that option set per the card spec.

## What changed

**`backend/speaker_id.py`** — all three hybrid legs:

1. **Foreign-print gate in `auto_learn`** — after the existing
   own>=`AUTO_LEARN_MIN_CONF` (0.60) floor, max cosine vs every print
   of every OTHER enrolled profile (media sinks included); refuse when
   `best_other >= own` or `best_other >=
   ADA_SPEAKER_AUTO_LEARN_FOREIGN_MIN` (default 0.60). Same scan shape
   as `enroll()`'s contamination guard — closes the asymmetry that let
   polluted centroids self-reinforce.
2. **Quarantine flag** — `meta[quarantined]` + `meta[learn_refusals]`
   persisted via `_save_enrolled`/`_load_enrolled`, exposed in
   `enrolled_info` (and therefore `GET /api/speakers`). `auto_learn`
   early-returns when set. `_note_learn_refusal` counts consecutive
   foreign-gate refusals, auto-sets the flag at
   `ADA_SPEAKER_QUARANTINE_REFUSALS` (default 3) and fires
   `on_quarantine` once; a successful learn resets the streak.
   `set_quarantine(name, quarantined)` is the single mutation point;
   `enroll(force=True)` clears both keys — force re-enroll IS the
   manual recovery path.
3. **Contested-session suppression** — `SpeakerSession._note_contested`
   counts aborted pending speaker switches (overwrite by a different
   candidate + pending cleared by stable hit/miss) and `name=None`
   chunks scoring >= the session identify threshold; at
   `ADA_SPEAKER_SESSION_CONTESTED` (default 3) the session sets
   `_auto_learn_suspended` for its lifetime and both `auto_learn` call
   sites are gated on it.

**`backend/tools.d/speaker_profiles.py`** — new `quarantine`/`release`
actions behind `_may_mutate` (identical gate to `remove`); declaration,
action param, `_MUTATING`, module docstring updated.

**`backend/tool_guide.yml`** — speaker_profiles entry documents the two
actions.

**`pwa_server.py`** — `identifier.on_quarantine` wired beside
`on_shadow` to `provider._emit_ops_event("speaker_quarantine", ...)`.

**Tests** — `tests/test_speaker_id.py`: `AutoLearnQuarantineTest` (8) +
`SessionContestedAutoLearnTest` (3); `tests/test_speaker_profiles_tool.py`:
`QuarantineActionTest` (7). Trail:
`docs/ssot/jobs/ada/2026-12-23-speaker-auto-learn-quarantine-impl.yml`.

## Verification

- `tool-lint`: **clean** (68 pre-existing warnings).
- `pytest tests/ -x -q`: **2195 passed, 5 skipped** on a worktree venv
  built from `backend/requirements.txt` minus torch/speechbrain
  (huge; `speaker_id` degrades gracefully without them — no test needs
  the model). Speaker-focused: 45 + 38 + 32 pass incl. all 18 new.
- Deploy gates per spec ran locally; **idc03 deploy NOT run** — see
  spec_coverage. `deploy-ada.sh` ff-merges `origin/main` on idc03, and
  dispatch rails bar commit-to-main; the change must land via
  merge-sweep first. Post-merge step: `~/.local/bin/deploy-ada.sh` on
  idc03 (it re-runs both gates itself).

## Notes / judgment calls

- "Refusals" counted = foreign-gate refusals only; a chunk failing the
  own>=0.60 floor returns False without touching the streak (it was
  never learnable anyway).
- Contested suspension is session-lifetime sticky (no decay) — a
  flip-flopping session stays suspect; new sessions start clean.
- `best_other >= own` is subsumed by the 0.60 floor at default env
  (own>=0.60 is required to reach the gate); it only adds coverage when
  `ADA_SPEAKER_AUTO_LEARN_FOREIGN_MIN` is tuned above
  `AUTO_LEARN_MIN_CONF`. Tested with the floor patched to 0.90.
- Design doc (`docs/ssot/jobs/ada/2026-12-23-speaker-auto-learn-quarantine-design.yml`)
  lives in the chaba repo — outside this worktree; implemented from the
  card spec's hybrid section, which enumerates the same three legs.

spec_coverage:
  - item: "(1) foreign-print gate inside SpeakerIdentifier.auto_learn — max cosine vs every print of every OTHER enrolled profile, refuse when best_other>=own or best_other>=ADA_SPEAKER_AUTO_LEARN_FOREIGN_MIN (default 0.60)"
    status: done
    note: "backend/speaker_id.py auto_learn + _note_learn_refusal; tests test_refuses_foreign_print_at_floor / test_refuses_when_other_beats_own"
  - item: "(2) per-profile meta[quarantined] flag persisted via _save/_load_enrolled, exposed in enrolled_info, auto_learn early-returns when set, speaker_profiles gains quarantine/release actions behind _may_mutate, auto-set after ADA_SPEAKER_QUARANTINE_REFUSALS (default 3) consecutive refusals + on_quarantine ops-event wire in pwa_server, cleared by release/force-enroll"
    status: done
    note: "all sub-parts implemented; tests test_refusal_streak_quarantines_and_fires_event, test_quarantine_flag_roundtrips, test_force_enroll_clears_quarantine, QuarantineActionTest (7), pwa_server _on_quarantine -> speaker_quarantine ops event"
  - item: "(3) SpeakerSession contested-event counter (switch-pending churn + name=None&conf>=threshold) suspending auto_learn at ADA_SPEAKER_SESSION_CONTESTED (default 3)"
    status: done
    note: "_note_contested + _auto_learn_suspended gate both call sites; SessionContestedAutoLearnTest x3"
  - item: "Tests in tests/test_speaker_id.py vector-stub style + speaker_profiles tool tests"
    status: done
    note: "18 new tests; 2195 passed full suite"
  - item: "Deploy gates tool-lint+pytest"
    status: done
    note: "tool-lint clean; pytest 2195 passed on worktree venv"
  - item: "then deploy-ada.sh on idc03"
    status: not-done
    note: "requires merge to origin/main first — deploy-ada.sh ff-merges origin/main and dispatch rails bar commit-to-main/push-to-main. Branch 2585d2b pushed for merge-sweep; post-merge run ~/.local/bin/deploy-ada.sh on idc03 (gates re-run inside the script)"

lessons:
  - "Deploy-spec dispatch cards still can't deploy in-session: deploy-ada.sh ff-merges origin/main and merge-sweep owns the merge post-verification — implement+test+push the dispatch branch, mark the deploy item not-done with the post-merge command."
  - "ada-voice origin pushurl is git@github-ada-pi:tonezzz/ada-pi.git — GitHub redirects the renamed repo to tonezzz/ada-voice; pushes land correctly (verified: branch visible on the fetch remote)."
  - "Fresh dispatch worktrees have no .venv — build a minimal one (numpy httpx fastapi pydantic google-genai pyyaml pillow uvicorn[standard] av soundfile qrcode faster-whisper pytest) and skip torch/speechbrain (~2.5GB); speaker_id/tests degrade gracefully without them."
  - "tool-lint descsize counts AST content lines of the DECLARATION description (max 4 lines/300 chars) — keep action lists terse, prose goes in tool_guide.yml."
  - "Vector-stub cosine tests: t+k symmetric constructions give own==best_other within fp noise — use QR-orthogonal prints for deterministic best_other>=own coverage."
