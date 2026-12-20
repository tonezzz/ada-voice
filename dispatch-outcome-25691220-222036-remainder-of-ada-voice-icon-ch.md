# Dispatch outcome — ada-voice-icon-chaba-phone-spec-gap-spec-gap

Card: `ada-voice-icon-chaba-phone-spec-gap-spec-gap` (OPS-2889) —
spec-gap remainder of `ada-voice-icon-chaba-phone-spec-gap`, covering
ONLY item 4: consumer-side phone verification (install affordance +
installed icon opens PWA + record remaining manual tap). Items 1–3
were already merged/done by earlier dispatches — not redone.

## Item 4 — DONE (fully verified on-device, zero manual taps remained)

The phone re-locked (face/PIN) right after the previous dispatch ended;
a board request was raised (`chaba-phone-re-locked-face-pin-i-verifie-4f03d7`).
At ~22:30 the phone became reachable again (deviceLocked=0, awake) and
the whole install was driven remotely over adb in one pass:

1. `am start` VIEW intent → Chrome foreground on
   `https://idc03.taila0626a.ts.net/apps/ha/ada-tony/` (url_bar
   confirmed via uiautomator).
2. ⋮ `menu_button` (672,120) → one menu scroll → tapped
   **"Install and create shortcut"** (`universal_install`).
3. Bottom sheet → tapped **"Install"** (`option_install`) — NOT
   "Create shortcut" (that variant opens in a Chrome tab, no WebAPK).
4. Confirm dialog **"Install app / Chaba AI"** → Install.
5. ~5s later Play services minted
   `org.chromium.webapk.a346b1851adbe6ac9_v2`
   (installer `com.android.chrome`, firstInstallTime 2026-12-20
   22:30:25). The pre-existing
   `org.chromium.webapk.ad2fff2ecfdce7d3b_v2` (Chaba Kanban,
   localhost:8000) was left untouched.
6. **Home-screen icon**: "Chaba AI" present on UniHomeLauncher
   (uiautomator node + screencap pixel-check: cyan #17dfff Ada-face
   pixels ≈1185 vs ≈106 for a neighbor icon — branded, not generic).
7. **Icon opens PWA**: `monkey -p org.chromium.webapk.a346b… LAUNCHER`
   → `WebappActivity` task `label="Chaba AI"`, intent
   `webapp://webapk-org.chromium.webapk.a346b1851adbe6ac9_v2`,
   landscape, no browser chrome.
8. **CDP gold check** (adb forward `chrome_devtools_remote`, phone's
   own Chrome 159): the webapk target reports
   `matchMedia('(display-mode: standalone)') === true`, title "Chaba
   AI", and `#unlock-overlay` computed `display:none` — the stored
   profile key carries into the WebAPK, so first launch needed NO
   API-key entry.

**Remaining manual tap: none.** Every step was remote-driven; the only
human dependency was the phone being awake+unlocked for ~2 min, which
Tony provided (whether in response to the board request or coincidentally).

Also verified this pass: prod manifest + all 5 icon files still 200
with correct sizes; on-device `Page.getInstallabilityErrors` = `[]`.

## Commits

- `docs/kb/ada-pwa-icons.md` — added the completed on-device
  verification section: exact remote-drive tap sequence, WebAPK package
  name, standalone/CDP evidence, and re-drive gotchas (re-lock timing,
  foreground-app interference, uiautomator-vs-CDP split).

## spec_coverage

```yaml
spec_coverage:
  - item: "4. Verify consumer-side on the phone: install affordance + installed icon opens PWA; record remaining manual tap"
    status: done
    note: "Driven remotely on chaba-phone: ⋮ → Install and create shortcut → Install → 'Install app/Chaba AI' confirm; WebAPK org.chromium.webapk.a346b1851adbe6ac9_v2 minted 22:30:25; 'Chaba AI' icon on launcher (cyan-face pixels verified); launch → WebappActivity standalone, CDP display-mode:standalone=true, unlock overlay hidden — zero manual taps remained. Evidence + tap sequence in docs/kb/ada-pwa-icons.md"
```

## Notes for the board

- Board request `chaba-phone-re-locked-face-pin-i-verifie-4f03d7` on
  this card is **moot** — the unlock it asked for arrived and the work
  completed; no answer needed, safe to dismiss.
- The phone now has the Ada PWA installed and unlocked; tapping the
  "Chaba AI" home-screen icon opens Ada voice chat standalone.
- Helper scripts used (ephemeral, not committed): `/tmp/phone-ui.py`
  (adb dump/tap wrapper) and `/tmp/cdp-*.mjs` (node CDP client over
  `adb forward tcp:9333 localabstract:chrome_devtools_remote`). The
  forward was removed after use.

lessons:
- On Honor/MagicOS the ⋮ install flow is THREE confirmations deep:
  menu item → bottom-sheet "Install" (vs "Create shortcut") → "Install
  app" dialog. Tapping the sheet's "Create shortcut" instead yields a
  Chrome-tab shortcut, not a WebAPK.
- Phone Chrome exposes CDP over `adb forward tcp:PORT
  localabstract:chrome_devtools_remote` with no extra setup — page-side
  assertions (display-mode, overlay visibility) work even while
  uiautomator only sees native chrome. Python urllib/http.client to the
  forward blackholed in this sandbox; node fetch+WebSocket worked.
- `Page.getAppManifest` hangs on Chrome/159 Android — skip it; fetch
  the manifest URL through Runtime.evaluate instead (or just curl prod).
- When other apps (Devin/Telegram) hold foreground, `am start` VIEW
  intents report success but Chrome never surfaces — KEYCODE_HOME then
  re-issue the intent.
- The phone's screen-off → deviceLocked=1 transition is fast (~4-5 min
  idle); an unlock window must be used immediately, and
  `wm dismiss-keyguard` is useless on face/PIN.
