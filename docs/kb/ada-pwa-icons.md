# Ada PWA home-screen icon — assets + Android install

Card: `ada-voice-icon-chaba-phone` (2026-12-20). Tony asked how to get an
Ada voice-chat icon on chaba-phone (HONOR NAA-LX2, Android 15 / MagicOS 9).

## Icon assets

`pwa/icons/` — committed PNGs + SVG masters, served by the `/` StaticFiles
mount at `/icons/…` (and under any reverse-proxy mount prefix such as
`/apps/ha/ada-tony/`):

| File | Purpose |
|---|---|
| `icon-192.png` / `icon-512.png` | manifest `purpose:"any"` |
| `icon-maskable-192.png` / `icon-maskable-512.png` | manifest `purpose:"maskable"` (face inside the 80% safe zone) |
| `apple-touch-icon.png` (180) | iOS Add-to-Home-Screen fallback |
| `ada-icon.svg` / `ada-icon-maskable.svg` | editable masters |

The mark is the Ada face lifted verbatim from the `#idle-face` paths in
`pwa/index.html` (cyan `#17dfff` panels, `#087ef2` edge, black stage).
Regenerate with `python3 scripts/pwa-icon-gen.py` (needs headless Chrome).

## Manifest wiring

- `GET /manifest.json` (dynamic route in `pwa_server.py`) and the static
  `pwa/manifest.json` both list the four PNG icons with **relative** srcs
  (`icons/…`) so they resolve under the proxy prefix.
- `GET /i/<token>/manifest.json` (member invites) lists the same files via
  `../../icons/…` — the invite manifest sits two segments below the mount
  root, so the srcs climb back to `<mount>/icons/`. Verified by
  `tests/test_pwa_manifest.py` for both root and `/apps/ha/ada-tony`
  mounts.
- `pwa/index.html` + `pwa/invite/index.html` link `apple-touch-icon`.
  The invite page's manifest link is now `./<token>/manifest.json`
  (relative) — the old absolute `/i/<token>/manifest.json` 404'd under a
  mount prefix.

## Install on chaba-phone (Android / MagicOS)

Android launchers cannot install fully silently — the user must confirm.
Verified on-device 2026-12-20 (HONOR NAA-LX2, Chrome 158-ish, via adb +
`uiautomator`): the ⋮ menu shows **"Install and create shortcut"** for
this PWA (it sits below the fold — scroll the menu once). Fastest path
once the deploy is live:

1. On the phone, open `https://idc03.taila0626a.ts.net/apps/ha/ada-tony/`
   in **Chrome** (`com.android.chrome`). Honor Browser also works but
   Chrome produces a proper WebAPK with the manifest icon.
2. Chrome menu (⋮, top-right) → scroll to **"Install and create shortcut"**
   → confirm the install dialog. The icon is the cyan Ada face; the app
   name comes from the manifest (`short_name`/`name`, e.g. `Chaba AI`).
3. First launch may show the unlock overlay — enter the Ada API key (or
   it inherits an existing pairing via the phoneapp flow / a prior
   unlock on the same Chrome profile — WebAPK shares the profile's
   localStorage for the origin).

Over adb (device `100.92.65.6:5555` via tony-dell) the URL can be opened
and even the menu item tapped remotely (`input tap` + `uiautomator dump`
for coordinates — see dispatch 25691220-214311 for the working sequence);
but a secure lockscreen (face/PIN) blocks all of it, and the final
install confirm still needs the phone awake and unlocked:

```
adb -s 100.92.65.6:5555 shell am start -n com.android.chrome/com.google.android.apps.chrome.Main \
  -a android.intent.action.VIEW -d "https://idc03.taila0626a.ts.net/apps/ha/ada-tony/"
```

Pairing note: `/apps/ha/ada-tony/` is the **owner** instance — the
`/i/<token>` invite flow is for *members* (pending keys + approval
gate, see `ada-member-invite.md`) and is not needed here. If this phone
has never unlocked the PWA before, someone must type the owner API key
once on-device; there is no silent auth path (by design).

## On-device verification (2026-12-20, second pass) — COMPLETE

Full consumer-side verify done remotely over adb on chaba-phone
(unlocked window ~22:30 ICT):

- Chrome ⋮ (`menu_button`, top-right ~672,120) → scroll menu once →
  **"Install and create shortcut"** (`universal_install`) → bottom
  sheet **"Install"** (`option_install`, NOT "Create shortcut" — that
  one opens in a Chrome tab) → confirm dialog **"Install app /
  Chaba AI"** → Install.
- WebAPK minted: `org.chromium.webapk.a346b1851adbe6ac9_v2`
  (installer `com.android.chrome`, firstInstall 22:30:25) — a SECOND
  webapk package; `ad2fff2ecfdce7d3b_v2` remains Chaba Kanban.
- **"Chaba AI" icon on the UniHomeLauncher home screen** — pixel-check
  of a screencap shows the cyan Ada face on black (≈17× the cyan
  pixels of a neighbor icon).
- Icon launch verified via monkey → `WebappActivity` task
  `label="Chaba AI"`, `webapp://webapk-org.chromium.webapk.a346b…`
  intent, landscape standalone (no browser chrome).
- CDP on-device (`adb forward tcp:9333
  localabstract:chrome_devtools_remote`, Chrome 159): the webapk's
  target reports `display-mode: standalone` = **true**, title "Chaba
  AI", and `#unlock-overlay` is `display:none` — the profile's stored
  key carries over, **zero manual taps remained**.

Gotchas for re-driving this remotely: the phone re-locks (face/PIN)
within minutes of screen-off — `wm dismiss-keyguard` cannot bypass it;
raise a board request early. While the Devin/Telegram apps hold
foreground, `am start` VIEW intents may not surface Chrome — send
KEYCODE_HOME first, then the VIEW intent. uiautomator sees Chrome's
native menus fine (web DOM invisible — use CDP for page-side checks).

## Caveats

- **WebAPK icon is baked at install time.** The phone already has one
  WebAPK (`org.chromium.webapk.ad2fff2ecfdce7d3b_v2`) but it wraps
  `http://localhost:8000/` = **Chaba Kanban**, not Ada — leave it alone.
  Install Ada *after* the icon deploy so the branded manifest is what
  Chrome mints from. If an Ada WebAPK was ever installed pre-icons, delete
  it and reinstall to pick up the face.
- Chrome may offer "Add shortcut" (generic) vs "Install app" (WebAPK) —
  either is fine; Install app is the branded standalone experience.
- Member installs (KK etc.) go through the `/i/<token>` invite flow —
  see `ada-member-invite.md`; they now get the same icons plus the
  per-member `ADA-HA-TONY(<Person>)` name.
