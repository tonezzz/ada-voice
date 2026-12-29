# Dispatch outcome — ada-voice-land-zombie-session-reaper-deploy (LAND, attempt 4)

Date: 2026-12-30 · Card: ada-voice-land-zombie-session-reaper-deploy (OPS-1116 lane)
Context card: ada-voice-zombie-session-reaper-kill-ws-f21998
Scope: land the stranded reaper work (format-patch of 051c228, stranded
local-only on con01's ada-voice clone) onto ada-voice main + run gates.
NO deploy script, NO push, NO idc03 restarts (deploy gate fires at review
via deploy-preflight).

## Result

**No-op for code — the zombie-session reaper is already on `origin/main`.**
This is the fourth dispatch of this card; attempt 3
(`dispatch-outcome-25691229-233439-land-deploy-dispatch-carries-d.md`,
commit 855f50f2, already merged) reached the same conclusion. Re-verified
independently on the new HEAD:

- `origin/main` = HEAD = `f3088482` (two merges past attempt-3's 3579cb55:
  memory hermeticity fix + the attempt-3 outcome doc — neither touches the
  reaper).
- `197ce764` ("session idle reaper: close half-dead /ws sessions after
  15min silence" — the tony-dell attempt-2 re-application of 051c228) is an
  ancestor of `origin/main` (`git merge-base --is-ancestor` → true).
- Patch fetched cleanly from `chaba@origin/master` →
  `docs/ssot/kanban/attachments/ada-voice-zombie-session-reaper-kill-ws-f21998/reaper-051c228.patch.txt`
  (699 lines, `git -C ~/CascadeProjects/chaba fetch origin master` + `show`).
- **`git apply --reverse --check /tmp/reaper.patch`**: every file
  reverse-applies cleanly EXCEPT
  `docs/ssot/jobs/ada/2026-12-25-zombie-session-reaper.yml` — i.e.
  `pwa_server.py`, `backend/realtime_provider.py`, `.env.example`, and
  `tests/test_session_idle_reaper.py` on HEAD are **byte-identical to the
  patch's post-image**. The YAML "failure" is because main's copy is a
  strict superset (it additionally records the attempt-2 tony-dell
  verification: full suite green, 2275 passed). Re-applying would only
  regress the YAML, so no `git am` was attempted this round — the
  reverse-check is stronger evidence than am's fuzzy merge.
- `git show --stat 197ce764`: exactly the spec'd scope — `.env.example` +9,
  `backend/realtime_provider.py` +7, job yml +118, `pwa_server.py` +140/-1,
  `tests/test_session_idle_reaper.py` +286. Nothing else.
- `python3 -c "import ast; ast.parse(...)"` clean on both touched source
  files.

## Gates (re-run on HEAD f3088482)

- `python3 scripts/tool-lint.py` → **clean** (74 declared, cap 116, 98
  aliases, 67 scenario-covered, 68 warnings, 0 errors).
- `~/CascadeProjects/ada-voice/.venv/bin/python -m pytest
  tests/test_session_idle_reaper.py -q` → **16 passed**, 0 failed in 11.79s.
  (No `.venv` in this dispatch worktree — used the sibling checkout's
  interpreter read-only, same as attempts 3 and the Drop-34 dispatches.)
- Full suite not re-run: attempt 2 recorded it green (2275 passed) on this
  exact code; HEAD has only unrelated merges since. Deploy gate re-runs the
  suite on idc03 with the real venv before any restart.

## Deploy

Not done — by design. `deploy:{target: ada-voice-prod}` on this card fires
at review; deploy-preflight owns `deploy-ada.sh` on idc03 (dispatch-guard
blocks deploy/push in this session). The reaper has been on main since
197ce764; whether prod already runs it depends on the last ada-voice-prod
deploy — deploy-preflight's merge_sha/preflight check resolves that at
review.

## spec_coverage

```yaml
spec_coverage:
  - item: "PRIMARY: git am --3way the attached reaper-051c228.patch.txt in the ada-voice dispatch worktree"
    status: done
    note: "patch fetched from chaba origin/master; git apply --reverse --check proves the 4 code/test/doc files on HEAD are byte-identical to the patch post-state (reaper already landed as 197ce764, ancestor of origin/main @f3088482); only the job-trail YAML differs and main's copy is a superset — am would regress it, so not attempted"
  - item: "FALLBACK: fetch con01 branch + cherry-pick 051c228"
    status: not-done
    note: "not needed — primary path resolved the question (already on main); con01 fetch never attempted"
  - item: "verify scope: pwa_server.py, backend/realtime_provider.py, .env.example, tests/test_session_idle_reaper.py, job yml — nothing else"
    status: done
    note: "git show --stat 197ce764 lists exactly those 5 files; reverse-apply check confirms identical content on HEAD f3088482"
  - item: "gates: python3 scripts/tool-lint.py"
    status: done
    note: "clean — 68 warnings, 0 errors"
  - item: "gates: .venv/bin/python -m pytest tests/test_session_idle_reaper.py -q (expect 16 pass)"
    status: done
    note: "16 passed in 11.79s via sibling checkout .venv (no worktree venv exists)"
  - item: "write dispatch outcome doc with spec_coverage + lessons"
    status: done
    note: "this file, committed on dispatch/25691230-053639-land-deploy-dispatch-carries-d"
  - item: "done-when: session branch carries reaper commit; merge-sweep lands it; deploy-preflight raises approve at review"
    status: partial
    note: "reaper commit 197ce764 already on origin/main (merge-sweep landed the earlier attempt-2 branch); this branch adds only the outcome doc; deploy approve is deploy-preflight's at review, not this session's"
  - item: "deploy:{target: ada-voice-prod}"
    status: not-done
    note: "by design — dispatch-guard blocks deploy-ada.sh/push; deploy-preflight owns promotion at review"
```

## lessons

- `git apply --reverse --check <format-patch>` is a cheap, definitive "is
  this patch already landed?" probe: clean reverse-apply = tree matches the
  post-image byte-for-byte; a failure isolated to the docs/SSOT YAML means
  main has a diverged (usually richer) copy — don't am over it.
- This card has now been dispatched 4× for the same already-landed change —
  the durable fix is card-level: once merge-sweep confirms the context
  card's commit is an ancestor of origin/main, the LAND card can close as
  verified-noop instead of re-running the investigation each retry.
- The tony-dell sibling checkout `~/CascadeProjects/ada-voice/.venv` remains
  a working read-only pytest interpreter for ada-voice dispatch worktrees
  that lack their own `.venv`.
