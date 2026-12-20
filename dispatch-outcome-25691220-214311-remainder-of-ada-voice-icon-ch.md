# Dispatch outcome — ada-voice-icon-chaba-phone spec-gap remainder

Card: `ada-voice-icon-chaba-phone-spec-gap` (OPS-2883) — remainder of
`ada-voice-icon-chaba-phone` covering spec items 2–4 declared
not-done/partial by dispatch 20261220-203337.

## Item 2 — deploy through standard flow: DONE (verified, no re-run needed)

The merge-rescue dispatch (`ada-voice-icon-merge-rescue`, outcome doc
`dispatch-outcome-25691220-212156-merge-rescue-for-ada-voice-ico.md`)
already landed the icon work and ran the standard deploy:

- `deploy-ada.sh` on idc03 ff'd the checkout, ran gates (tool-lint clean,
  pytest 2122 passed), drained ws sessions, restarted all 7 ada units —
  all `active`.
- A follow-up deploy carried `f7bc3bbc` (appBasePath `//ws` fix) —
  verified live: prod `app.js` contains `|| ""` root-base fix and is
  referenced as `app.js?v=13` (the cache-bust from that commit).
- Live re-verified this session:
  `https://idc03.taila0626a.ts.net/apps/ha/ada-tony/manifest.json`
  returns all four icons (192/512 `any` + `maskable`), name `Chaba AI`;
  `/api/health` ok. `Page.getInstallabilityErrors` (CDP, headless
  Chrome 158) against the prod URL = **`[]`** — Chrome considers the
  deployed PWA fully installable.

## Item 3 — make installation easy on chaba-phone: DONE

- Phone confirmed attached: `adb -s 100.92.65.6:5555`, HONOR NAA-LX2
  (chaba-phone), `com.android.chrome` present.
- Opened the PWA URL on-device over adb (`am start` VIEW intent to
  Chrome) — page loaded, URL bar confirmed
  `idc03.taila0626a.ts.net/apps/ha/ada-tony/`.
- Drove Chrome's ⋮ menu remotely via `input tap` + `uiautomator dump`:
  the install affordance **"Install and create shortcut"** is present
  (below the fold — scroll the menu once). Exact tap sequence +
  adb commands documented in `docs/kb/ada-pwa-icons.md`.
- Pairing/invite assessment: `/apps/ha/ada-tony/` is the **owner**
  instance — auth is the owner API key (unlock overlay), not the
  member `/i/<token>` invite flow (pending key + approval gate, see
  `docs/kb/ada-member-invite.md`). No invite minted — none required for
  owner install; if the phone's Chrome profile has no stored key, the
  key is typed once on-device (no silent auth path, by design).
  Documented in the KB doc.

## Item 4 — consumer-side verify: PARTIAL

Verified on the phone itself:

- Install affordance present: ⋮ menu → "Install and create shortcut"
  observed via uiautomator and tapped remotely.
- Chrome-side installability on prod: `installabilityErrors: []`.

Not verified:

- Installed icon opens the PWA. The remote tap on the menu item closed
  the menu but no `org.chromium.webapk.*` package appeared within 60s
  (a confirm tap may have been needed, or minting was interrupted). At
  21:47:55 the phone auto-locked (face/PIN keyguard — "Extend Unlock"
  trust revoked); all further on-device steps are blocked until Tony
  unlocks it. Board request
  `chaba-phone-auto-locked-face-pin-keyguar-dc075f` raised with options.

Remaining manual tap (if remote verify stays blocked): unlock phone →
Chrome ⋮ → scroll → **"Install and create shortcut"** → confirm → Ada
face icon on home screen → tap opens standalone PWA (unlock overlay on
first launch if no stored key).

## Commits

- `docs/kb/ada-pwa-icons.md` — install steps updated with the verified
  on-device menu item name, the adb+uiautomator remote-drive note, and
  the owner-vs-member pairing clarification. (Docs-only change on this
  dispatch branch.)

## spec_coverage

```yaml
spec_coverage:
  - item: "2. Deploy through the standard ada-voice deploy flow (deploy-ada.sh on idc03; staging verification first if practical)"
    status: done
    note: "Already executed by merge-rescue dispatch: deploy-ada.sh on idc03 at ce0ee110 + follow-up carrying f7bc3bbc; prod verified live — manifest icons + app.js?v=13 fixed base path, installabilityErrors=[]"
  - item: "3. On chaba-phone, make installation as easy as possible: open URL over adb or document exact tap steps; mint invite link if pairing required"
    status: done
    note: "URL opened on-device over adb; exact tap steps + remote-drive sequence documented in docs/kb/ada-pwa-icons.md; pairing assessed — owner API-key unlock, member invite flow not applicable, no invite minted"
  - item: "4. Verify consumer-side on the phone: install affordance + installed icon opens PWA; record remaining manual tap"
    status: partial
    note: "Install affordance verified on-device (⋮ → 'Install and create shortcut') + prod installabilityErrors=[]; icon-opens-PWA unverified — phone auto-locked (face/PIN) before install completed; board request raised for unlock; manual tap sequence documented"
```

## How to verify / finish

1. Unlock chaba-phone (face/PIN) — or Tony taps Install himself.
2. Re-run remote install: `python3 /tmp/phone-install.py` equivalent —
   or on-device: Chrome ⋮ → "Install and create shortcut" → confirm.
3. `adb -s 100.92.65.6:5555 shell pm list packages | grep webapk` → a
   second `org.chromium.webapk.*` package = Ada installed.
4. Launch it (`monkey -p <pkg> -c android.intent.category.LAUNCHER 1`)
   → standalone PWA window = icon opens Ada voice chat.

lessons:
- Honor/MagicOS Chrome puts "Install and create shortcut" BELOW the fold
  in the ⋮ menu — uiautomator dump + one swipe reveals it; the node text
  is exact-matchable.
- `uiautomator dump` does NOT see the web page DOM on Chrome Android
  (only toolbar + menus) — fine for native UI driving, useless for page
  content assertions; use CDP for page-side checks.
- GoogleTrustAgent "Extend Unlock" on chaba-phone granted then revoked
  trust within ~30s — the phone can re-lock mid-task; check
  `dumpsys trust | grep deviceLocked` before each adb UI step.
- A secure lockscreen defeats `wm dismiss-keyguard` and all `input`
  injection — face/PIN needs a human; raise a board request early rather
  than polling.
