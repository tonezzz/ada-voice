# Dispatch outcome — rebuild-gesture-controls-using-yolo-190356

Card: rebuild-gesture-controls-using-yolo-190356 (OPS-1839)
Runner: tony-dell · repo: ada-voice
Branch: dispatch/25691205-190233-rebuild-gesture-controls-using

## What the card asked vs what exists

"Investigate and prototype YOLO-based hand gesture controls for
desk-companion interaction." This exact card was already dispatched and
completed on 2026-11-20 (attempts 20261120-213624/215246; commits
`ae425e0` + `d49f7d2`, both ancestors of `origin/main` — job doc
`docs/ssot/jobs/ada/2026-11-20-gesture-controls-yolo.yml`). The feature:

- `backend/gesture_controls.py` — `GestureController` state machine
  (wave arms, swipe_left/right navigate, palm_hold opens settings,
  drop dismisses+disarms; hysteresis, cooldowns, arm timeout) fed by
  `GestureService` consuming the shared `PoseService.results()` stream
  (Hailo `yolov8s_pose` HEF, MoveNet CPU fallback — one camera consumer)
- `backend/main.py` — `/ws/gesture` event stream, `GET/PATCH
  /api/gestures` (persisted via `monitor_state`)
- `frontend/` — status chip, settings toggle, panel navigation handlers
- `backend/tools.d/gesture_controls.py` — Ada-side status/enable/disable
  tool, mutations behind the standard confirm gate

No commits touched the gesture path since it merged — nothing regressed.

## What changed this session

Review for latent bugs found one real defect, now fixed:

- **Latch leak across disable→enable**: `GestureService.set_enabled`
  reset only `state`/`armed_until`; per-hand latches
  (`hold_fired`, `raised_since`, `swipe_cooldown_until`, `samples`)
  survived. Reproduced: arm → palm_hold → disable → enable → re-arm →
  hold produced zero events — the first `palm_hold` after any toggle
  was silently swallowed until the hand dropped below the hysteresis
  band. Reachable in production because the `gesture_controls` tool
  exposes enable/disable to Ada.
- Fix: new `GestureController.reset()` clears all detection state;
  `set_enabled(False)` calls it. `last_event` intentionally kept for
  status continuity.
- `tests/test_gesture_controls.py` — added
  `test_set_enabled_clears_per_hand_latches` regression test.

Also written: `docs/ssot/jobs/ada/2026-12-05-gesture-controls-yolo-verify.yml`
(SSOT trail for this verification pass).

## Result / verify

- `pytest tests/test_gesture_controls.py -x -q` → **22 passed** (was 21)
- `pytest tests/test_frontend_contract.py tests/test_scenarios.py -x -q`
  → 45 passed
- `pytest tests/test_scenarios.py -x -q -k gesture` → 1 passed
- `python3 scripts/tool-lint.py` → clean (75 declared, cap 116)
- System `python3` (3.14) has pytest/httpx — no venv needed this run.

## Not done / follow-ups

- Finger-level gestures (pinch, fist, point) are out of scope for the
  current pipeline: `yolov8s_pose` emits 17 body keypoints, no hand
  landmarks. That would need a hand-landmark model + pipeline change —
  candidate for a future card if wanted.
- Chaba-side vcast/gesture apps and `yolo-gesture.service` health are a
  separate track (see `2026-11-26-vcast-yolo-hand-pointer.yml`).
- Deploy/restart not performed (forbidden for dispatch).

lessons:
- Kanban cards can be re-dispatched after their work already merged —
  always `git merge-base --is-ancestor <feature-commit> origin/main`
  and read docs/ssot/jobs/ for the card ID before rebuilding.
- `GestureService.set_enabled` reset controller state but not the
  per-hand `_hands` latches — toggling a feature off/on must reset ALL
  detection state, not just the visible state fields.
- System python3 on tony-dell now has pytest+httpx (3.14.4); the old
  "use the main checkout's venv" workaround from idc02 may not apply
  on this host — probe `python3 -c "import pytest"` first.
