# Dispatch outcome — ada-voice-icon-merge-rescue

Card: `ada-voice-icon-merge-rescue` (merge rescue for
`ada-voice-icon-chaba-phone` / ADA-2872). The idc02 dispatch finished the
icon work and pushed
`dispatch/20261220-203337-tony-asked-on-2026-12-20-20-29` (head
`e2622047a559a07f0d05333a622d4ed45cef1e45`) but idc02's noninteractive
https push had no username, so merge-sweep could not land it. This run
performed the landing + deploy only — no feature reimplementation.

## What happened

- Fetched the branch on tony-dell; head matched the observed
  `e2622047` exactly (commits `9f8d228e` feat + `e2622047` outcome doc
  on base `21b2b861`).
- Diff audit `origin/main...branch`: 15 files, all inside the
  icon/doc/manifest/test set — `pwa/icons/*` (SVG masters + 5 PNGs),
  `pwa/manifest.json`, `pwa/index.html`, `pwa/invite/index.html`,
  `pwa_server.py` (`_pwa_icons()` wiring for `/manifest.json` and
  `/i/<tok>/manifest.json`), `scripts/pwa-icon-gen.py`,
  `tests/test_pwa_manifest.py`, `docs/kb/ada-pwa-icons.md`, and the
  branch's own dispatch-outcome doc. No unrelated files.
- Merged `--no-ff` onto `origin/main` (`21b2b861`) as merge commit
  **`ce0ee110a2f8f535ba6a9c81e0372fc4ae50a065`** — repo convention
  ("Merge branch 'dispatch/…'"); both commits preserved, branch not
  rewritten. Pushed `HEAD:main` to `github.com/tonezzz/ada-voice` via
  tony-dell's `~/.git-credentials` store (the declared
  `push:ada-voice` runner — live probe confirmed it works; no routing
  contradiction).
- Fast-forwarded tony-dell's `~/CascadeProjects/ada-voice` checkout
  `f23ebd63 → ce0ee110` (was clean). Required because idc03's
  `deploy-ada.sh` fetches `origin` = dell's *local* path — the GitHub
  push alone would have deployed stale code (known pitfall, handled).
- Commented `ce0ee110` on both `ada-voice-icon-chaba-phone` and this
  card via the board API.
- Ran `~/.local/bin/deploy-ada.sh` on idc03: ff'd idc03 checkout
  `f23ebd63 → ce0ee110`, tools snapshot synced (81 rows), tool-lint
  clean, **pytest 2122 passed** (351s), no live ws sessions to drain,
  restarted all 7 ada units — all `active`. Deploy complete at
  `ce0ee110`.

## Verification (post-deploy, phone-visible tailnet mount)

`https://idc03.taila0626a.ts.net/apps/ha/ada-tony/manifest.json` now
returns the dynamic route's manifest (`ADA_PWA_NAME=Chaba AI` from the
unit's backend.env) with all four icons:

- `icons/icon-192.png` 192x192 `any`
- `icons/icon-512.png` 512x512 `any`
- `icons/icon-maskable-192.png` 192x192 `maskable`
- `icons/icon-maskable-512.png` 512x512 `maskable`

All five icon files (4 manifest + apple-touch) fetch **200** through
the `/apps/ha/ada-tony/` mount with byte sizes matching the committed
PNGs exactly (21606 / 109630 / 20429 / 108603 / 19620). Relative srcs
resolve under the proxy prefix as designed.

Phone-side install intentionally NOT done — pairing/install tracked on
`ada-voice-icon-chaba-phone` (see `docs/kb/ada-pwa-icons.md` for the
Chrome install steps; WebAPK icon bakes at install time, so install
after this deploy).

## spec_coverage

- item: "Fetch/inspect dispatch/20261220-203337 branch; verify head e2622047"
  status: done
  note: head matched exactly; 2 commits (9f8d228e + e2622047) on 21b2b861
- item: "Verify icon work only, no unrelated files"
  status: done
  note: 15-file diff all within outcome/doc/icon/manifest/test set
- item: "Land to origin/main preserving commits, no branch rewrite"
  status: done
  note: merge commit ce0ee110 pushed to origin/main; branch untouched
- item: "Comment resulting main SHA on ada-voice-icon-chaba-phone + this card"
  status: done
  note: ce0ee110a2f8f535ba6a9c81e0372fc4ae50a065 posted to both cards
- item: "Deploy via idc03 deploy-ada.sh; verify manifest icons over tailnet mount"
  status: done
  note: deploy complete ce0ee110, all services active, manifest serves 192/512 any+maskable, icons 200
- item: "Do not install anything on the phone"
  status: done
  note: no phone-side action taken; install tracked separately

## Lessons

- tony-dell's https push to tonezzz/ada-voice works via
  `~/.git-credentials` store + `gh` auth — the idc02 failure was
  host-specific, not a repo/cred problem. Routing declaration confirmed.
- After pushing to GitHub, dell's `~/CascadeProjects/ada-voice` main
  must still be ff'd before idc03 deploy or the deploy silently gates
  old code — do both steps every merge-rescue.
- `git fetch origin <branch>` then `git fetch origin main` overwrites
  FETCH_HEAD — inspect the branch via its `origin/<branch>` ref, not
  FETCH_HEAD.
