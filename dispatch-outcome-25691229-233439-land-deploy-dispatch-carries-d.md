# Dispatch outcome — ada-voice-land-zombie-session-reaper-deploy (LAND, attempt 3)

Date: 2026-12-29 · Card: ada-voice-land-zombie-session-reaper-deploy (OPS-1116 lane,
ref OPS-3372)
Context card: ada-voice-zombie-session-reaper-kill-ws-f21998
Scope: land the stranded reaper work (patch 051c228 / commit on
`dispatch/20261225-193316-problem-half-dead-ws-sessions-`, con01-local-only) onto
ada-voice main + run gates. NO deploy script, NO push, NO idc03 restarts
(deploy gate fires at review via deploy-preflight).

## Result

**No-op for code — the zombie-session reaper is already on `origin/main`.**

`git am --3way /tmp/reaper.patch` (patch fetched cleanly from
`chaba@origin/master` →
`docs/ssot/kanban/attachments/ada-voice-zombie-session-reaper-kill-ws-f21998/reaper-051c228.patch.txt`)
conflicted add/add on exactly one file:
`docs/ssot/jobs/ada/2026-12-25-zombie-session-reaper.yml`. Investigation showed
why: the reaper already landed as **`197ce764`** ("session idle reaper: close
half-dead /ws sessions after 15min silence", same author/date/message as
051c228 — the tony-dell attempt-2 re-application via
`dispatch/25691226-023750-problem-half-dead-ws-sessions-`), and `197ce764` is an
ancestor of `origin/main` @ `3579cb55` (verified `git merge-base
--is-ancestor`). The code files auto-merged because the patch content is
already present; the YAML conflicted only because main's copy is a *superset*
(attempt-2 verification notes: full suite green 2275 passed on tony-dell's
.venv). Re-applying would double-apply / regress the YAML, so the am was
aborted (`git am --abort`, tree clean).

```
3579cb55 Merge commit '8d4daadc...' into HEAD          <- origin/main = HEAD
...
197ce764 session idle reaper: close half-dead /ws sessions after 15min silence
```

## Content verification on HEAD (3579cb55)

- `pwa_server.py`: `SESSION_IDLE_REAP_S` env (default 900), `_idle_reap_blocker`,
  `_session_idle_reaper` task — all present.
- `backend/realtime_provider.py`: `_notify_queued_at` monotonic stamp — 3 sites
  (init + both notify enqueue paths).
- `.env.example:80`: `# ADA_SESSION_IDLE_REAP_S=900` documented.
- `tests/test_session_idle_reaper.py`: present, last touched by 197ce764.
- `docs/ssot/jobs/ada/2026-12-25-zombie-session-reaper.yml`: present on main
  with the fuller attempt-2 trail.
- `git show --stat 197ce764`: exactly the spec'd scope — `.env.example` +9,
  `backend/realtime_provider.py` +7, job yml +118, `pwa_server.py` +140/-1,
  `tests/test_session_idle_reaper.py` +286. Nothing else.

## Gates (re-run on merged HEAD 3579cb55)

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 98 aliases,
  67 scenario-covered, 68 warnings, 0 errors).
- `~/CascadeProjects/ada-voice/.venv/bin/python -m pytest
  tests/test_session_idle_reaper.py -q` → **16 passed**, 0 failed in 18.4s.
  (No `.venv` in this dispatch worktree — used the sibling checkout's
  interpreter read-only, same as the Drop-34 dispatches.)

## Deploy

Not done — by design. `deploy:{target: ada-voice-prod}` on this card fires at
review; deploy-preflight owns `deploy-ada.sh` on idc03 (dispatch-guard blocks
deploy/push in this session). The reaper code has been on main since before
this dispatch; whether prod already runs it depends on the last ada-voice-prod
deploy — deploy-preflight's merge_sha/preflight check resolves that at review.

## spec_coverage

```yaml
spec_coverage:
  - item: "PRIMARY: git am --3way the attached reaper-051c228.patch.txt in the ada-voice dispatch worktree"
    status: done
    note: "patch fetched from chaba origin/master and git am attempted; aborted after discovering 197ce764 (same change, attempt-2 tony-dell re-application) is already an ancestor of origin/main — only conflict was the job YAML where main's copy is a superset"
  - item: "FALLBACK: fetch con01 branch + cherry-pick 051c228"
    status: not-done
    note: "not needed — primary path resolved the question (already on main); con01 fetch never attempted"
  - item: "verify scope: pwa_server.py, backend/realtime_provider.py, .env.example, tests/test_session_idle_reaper.py, job yml — nothing else"
    status: done
    note: "git show --stat 197ce764 lists exactly those 5 files; all verified present on HEAD 3579cb55"
  - item: "gates: python3 scripts/tool-lint.py"
    status: done
    note: "clean — 68 warnings, 0 errors"
  - item: "gates: .venv/bin/python -m pytest tests/test_session_idle_reaper.py -q (expect 16 pass)"
    status: done
    note: "16 passed in 18.4s via sibling checkout .venv (no worktree venv exists)"
  - item: "write dispatch outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on dispatch/25691229-233439-land-deploy-dispatch-carries-d"
  - item: "done-when: session branch carries reaper commit; merge-sweep lands it; deploy-preflight raises approve at review"
    status: partial
    note: "reaper commit 197ce764 already on origin/main (merge-sweep landed the earlier attempt-2 branch); this branch adds only the outcome doc; deploy approve is deploy-preflight's at review, not this session's"
  - item: "deploy:{target: ada-voice-prod}"
    status: not-done
    note: "by design — dispatch-guard blocks deploy-ada.sh/push; deploy-preflight owns promotion at review"
```

## lessons

- A "stranded local-only" dispatch branch can already be rescued by a LATER
  dispatch of the same card (attempt 2 on tony-dell re-applied via git am and
  merged) — before re-applying a format-patch, `git merge-base --is-ancestor`
  the known landed commit AND check `git log --all --grep=<subject>`; an
  add/add conflict on the job-trail YAML is the tell that main already has a
  superset.
- `git am --3way` auto-merging the code files while conflicting only on the
  docs YAML is a reliable signature of "patch already landed, docs copy
  diverged" — abort rather than hand-resolve toward the older YAML.
- The tony-dell sibling checkout `~/CascadeProjects/ada-voice/.venv` is a
  working read-only pytest interpreter for ada-voice dispatch worktrees that
  lack their own `.venv`.
