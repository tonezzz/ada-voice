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
Fastest path once the deploy is live:

1. On the phone, open `https://idc03.taila0626a.ts.net/apps/ha/ada-tony/`
   in **Chrome** (`com.android.chrome`). Honor Browser also works but
   Chrome produces a proper WebAPK with the manifest icon.
2. Chrome menu (⋮) → **Install app** / **Add to Home screen** → confirm.
   The icon is the cyan Ada face; the app name is `ADA-HA(Tony)` (or
   `ADA-HA-Michael`/`ADA-PWA_NAME` per instance env).
3. First launch may show the unlock overlay — enter the Ada API key (or
   it inherits an existing pairing via the phoneapp flow).

Over adb (device `100.92.65.6:5555` via tony-dell) the URL can be opened
remotely; the install tap still needs a finger:

```
adb -s 100.92.65.6:5555 shell am start -a android.intent.action.VIEW \
  -d "https://idc03.taila0626a.ts.net/apps/ha/ada-tony/" com.android.chrome
```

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
