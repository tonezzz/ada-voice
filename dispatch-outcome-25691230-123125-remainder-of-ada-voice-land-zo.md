# Dispatch outcome — ada-voice-land-zombie-session-reaper-deploy spec-gap remainder (gen=1)

Date: 2026-12-30 · Card: ada-voice-land-zombie-session-reaper-deploy-spec-gap (OPS-3681)
Parent: ada-voice-land-zombie-session-reaper-deploy — column **done** (closed by
tony 2026-12-30 10:11, after attempt-4's merge e4f36c60 at 05:43).
Scope: ONLY the 3 uncovered items declared by dispatch
25691229-233439-land-deploy-dispatch-carries-d — FALLBACK fetch+cherry-pick,
done-when, deploy:{target: ada-voice-prod}. Earlier phases already merged; not
redone. No deploy script, no push, no idc03 restarts (dispatch-guard).

## Result

**Verified-noop — every uncovered item is already satisfied.** This spec-gap
card was auto-carded from attempt-3's outcome (855f50f2); attempt-4
(1451757a / merge e4f36c60) re-verified the same conclusion, and the parent
card then went through review and closed. This run re-verified independently
on the new HEAD **and exercised the FALLBACK literally for the first time**:

- `git -c core.sshCommand=ssh fetch
  con01:/home/tony/CascadeProjects/ada-voice
  refs/heads/dispatch/20261225-193316-problem-half-dead-ws-sessions-` →
  FETCH_HEAD = `051c228b` (parent `6bddca1c`; both are ancestors of
  origin/main).
- `git cherry-pick -n 051c228` on HEAD `4b42784d` (= origin/main): all four
  code/test/doc files auto-merged to **zero diff** — the change is already
  applied as `197ce764` (the tony-dell attempt-2 re-application, ancestor of
  origin/main). The only conflict was `docs/ssot/jobs/ada/2026-12-25-
  zombie-session-reaper.yml` (add/add): main's copy is a strict superset —
  it adds the attempt-2 full-suite-green verification block (+118 vs
  051c228's +111 on that file). Committing the cherry-pick would produce an
  empty commit or regress the YAML, so it was aborted
  (`git reset --hard HEAD`; note `cherry-pick --abort` does not work after
  `-n`). Worktree clean.
- Per-file probe `git diff 051c228^ 051c228 -- <f> | git apply
  --reverse --check`: `pwa_server.py`, `backend/realtime_provider.py`,
  `.env.example`, `tests/test_session_idle_reaper.py` all reverse-apply
  **clean** on HEAD — byte-identical to the con01 commit's post-image. Only
  the job-trail YAML diverges (the superset above).
- `git show --stat` on `051c228` vs `197ce764`: identical 5-file scope
  (.env.example +9, backend/realtime_provider.py +7, job yml, pwa_server.py
  +140/-1, tests/test_session_idle_reaper.py +286).

## Gates (re-run on HEAD 4b42784d = origin/main)

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 98
  aliases, 67 scenario-covered, 68 warnings, 0 errors).
- `~/CascadeProjects/ada-voice/.venv/bin/python -m pytest
  tests/test_session_idle_reaper.py -q` → **16 passed** in 11.71s (no
  `.venv` in this dispatch worktree — sibling checkout's interpreter,
  read-only, same as attempts 3/4).
- Full suite not re-run: the deploy gate re-runs it on idc03; the code under
  test is byte-identical to what attempt-2 verified green (2275 passed).

## Deploy state (verified live, read-only over ssh idc03)

- idc03 prod checkout `~/CascadeProjects/ada-voice` HEAD = `f308848`;
  `git merge-base --is-ancestor 197ce764 HEAD` → **true** — the deployed
  tree contains the reaper.
- All six `uvicorn pwa_server:app` processes on idc03 started 2026-12-29
  22:12 → 2026-12-30 09:11 — every one post-dates the reaper landing
  (2026-12-25) and runs code containing it. `/api/health` on :8002 → ok.
- The `deploy:{target: ada-voice-prod}` gate was owned by deploy-preflight
  at the parent's review; the parent card is **done**, so that gate
  resolved. This session ran no deploy (forbidden by dispatch-guard).

## spec_coverage

```yaml
spec_coverage:
  - item: "FALLBACK: fetch con01 branch + cherry-pick 051c228"
    status: done
    note: "exercised literally: con01 branch fetched (051c228b, parent 6bddca1c); cherry-pick -n yields zero delta on all code files — already applied as 197ce764; only the job-trail YAML add/add-conflicts and main's copy is the correct superset, so aborted with nothing to land"
  - item: "done-when: session branch carries reaper commit; merge-sweep lands it; deploy-preflight raises approve at review"
    status: done
    note: "197ce764 is an ancestor of this branch's HEAD (= origin/main 4b42784d); reaper on origin/main since 2026-12-25; parent card reviewed and closed done 2026-12-30 10:11"
  - item: "deploy:{target: ada-voice-prod}"
    status: done
    note: "verified live read-only: idc03 checkout contains 197ce764 and all pwa_server processes started after it landed; parent card done — gate resolved at review, this session did not and could not deploy"
  - item: "write dispatch outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on dispatch/25691230-123125-remainder-of-ada-voice-land-zo"
```

## lessons

- A spec-gap FALLBACK item can be satisfied literally: fetch the stranded
  branch, then `git cherry-pick -n <sha>` — an empty staged diff (or a
  conflict confined to a docs YAML where main is a superset) is definitive
  proof nothing remains to land. Abort with `git reset --hard HEAD`;
  `cherry-pick --abort` does NOT work after `-n` (no sequencer state).
- `git diff <stranded>^ <stranded> -- <f> | git apply --reverse --check`
  per file is a precise "already landed?" probe even when the landed commit
  has a different sha (tony-dell re-application 197ce764 vs con01 051c228).
- Parent-card state is one board-api GET away:
  `curl /card/<id>` shows column + close timestamp — check it before
  re-verifying deploy; prod containment is confirmable read-only via
  `ssh idc03 'git merge-base --is-ancestor <sha> HEAD'` plus `ps -o lstart`
  on the uvicorn processes (all post-date the landing → running the code).
- This reaper card has now consumed 5 dispatches all concluding
  already-landed; the spec-gap loop needs a verify-live-state-then-close
  path rather than re-running the landing investigation each gen.
