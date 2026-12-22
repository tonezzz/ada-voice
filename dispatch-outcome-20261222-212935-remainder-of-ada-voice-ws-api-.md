# Dispatch outcome — remainder: rotate devin-spike-20261222 (SEC-3013/SEC-2888)

**Card:** `ada-voice-ws-api-key-leaks-into-uvicorn-2248c0-spec-gap`
**Task:** `20261222-212935-remainder-of-ada-voice-ws-api-` on idc02
**Result:** key rotated live on idc03 and verified — old journal-exposed
secret returns 401, new secret returns 200, phone consumer updated.

## What was done

Spec item: "rotate devin-spike-20261222 key after fix lands". The log-scrub
fix (`1a2280e`, merged to `origin/main` as `01c543a`) was confirmed landed;
idc03's checkout was still 3 behind (deploy pending — normal flow, not done
here per dispatch rules).

Rotation executed entirely server-side on idc03 so the new secret never
entered a transcript:

1. `~/.config/secrets/tony-ha/keys.json` (ada-ha-tony's `ADA_KEYS_FILE`):
   replaced `devin-spike-20261222.key` in place — same name, device binding
   (`termux-spike`), issued date preserved; added `rotated_at` audit field.
   Backup: `keys.json.bak-20261222-rotation` (0600).
   - old key sha256[:8] `3515e6d8` → new `912a1867`
2. New key delivered to the only consumer — phone `~/ada-spike.key` — via
   nested ssh stdin (`id_ed25519_phone -p 8022`), mode 600; phone file
   sha256[:8] verified = `912a1867`.
3. Staging copy removed; new secret now lives only in keys.json + phone.

Why in-place swap and not the HTTP API: `auth.reinvite_key()` keeps the same
key value on resurrect, and `create_key`/`import_key` 409 on any taken name
including tombstones — the API cannot rotate a secret under an existing
name. `_key_entries()` re-reads the file per auth check, so no restart was
needed.

## Verification (all on idc03, against 127.0.0.1:8002)

- New key + `x-device-id: termux-spike` → `GET /api/auth/keys` = **200**
- Old leaked key (recovered from journal `termux-spike` lines) + same
  device header → **401** — exposed secret is dead
- `keys.json` re-parses clean; sweep of all `~/.config/secrets/**/keys*.json`
  shows `devin-spike-20261222` exists only in `tony-ha/keys.json`

Note: device-bound keys 401 without the bound `device_id` — the first
verification attempt failed for that reason, not a bad key.

## Follow-ups (not done here)

- **Deploy to idc03 still pending** — checkout 3 behind origin/main at
  rotation time. Until `deploy-ada.sh` runs, any `?api_key=` use still
  lands in journal. Safe ordering held because the only consumer (Phase-0
  spike script) is dormant; deploy before Phase-1 phone work.
- Journal history retains the OLD key — now worthless; optional
  `journalctl --vacuum-*` scrub per ada-secrets-hygiene §3 step 2.
- Trail: `docs/ssot/jobs/ada/2026-12-22-devin-spike-key-rotation-sec3013.yml`

spec_coverage:
  - item: "rotate devin-spike-20261222 key after fix lands"
    status: done
    note: "Rotated in place on idc03 tony-ha/keys.json 2026-12-22 21:33; old sha8 3515e6d8 -> 401, new sha8 912a1867 -> 200 (device-bound); phone ~/ada-spike.key updated. Fix 1a2280e on origin/main; idc03 deploy pending but consumer dormant — see watch items"

lessons:
  - Device-bound issued keys 401 on any request missing the bound device_id (enforce_device) — test rotations with x-device-id or the 401 looks like a failed rotation.
  - The key HTTP API cannot rotate a secret under an existing name: reinvite keeps the key value, create/import 409 on taken names incl. tombstones — in-place keys.json edit is the only path.
  - tony-ha uses a custom ADA_KEYS_FILE (~/.config/secrets/tony-ha/keys.json), not the default ~/.config/secrets/ada-ha-<inst>-keys.json — check backend.env first.
  - ada-ha-* services on idc03 are systemd --user units; plain `systemctl is-active` reports inactive — use `systemctl --user`.
