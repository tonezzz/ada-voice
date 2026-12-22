# Dispatch outcome — ada-voice WS api_key leaks into uvicorn logs (SEC-3013/SEC-2888)

**Card:** `ada-voice-ws-api-key-leaks-into-uvicorn-2248c0` (attempt 2 — attempt 1
committed nothing; this run lands the full fix)
**Branch:** `dispatch/20261222-204833-found-2026-12-22-during-chaba-` @ `1a2280e`
**Result:** fix implemented, tested (2165 passed), and verified end-to-end
against real uvicorn 0.35.0.

## What was wrong

Two uvicorn log streams write the full path+query to journal:

- `uvicorn.error` — `"WebSocket /ws?device_id=…&api_key=ada-…" [accepted]`
  (the line seen live on idc03)
- `uvicorn.access` — `"GET /path?query HTTP/1.1" <status>` for every HTTP
  request — meaning **any** `?api_key=` on any endpoint leaked too, and
  invite/redeem **path** tokens (`/i/<tok>`, `/redeem/<tok>`,
  `/api/invite/<tok>[/redeem]`, `/api/chaba/ha-bridge/<tok>`) leaked as
  well (audit item: yes, other endpoints logged secrets).

## What changed (options a+b = c, both)

1. **`backend/log_redact.py` (new)** — `SecretScrubFilter` attached to
   `uvicorn.access` + `uvicorn.error` at import time in `pwa_server.py`
   and `backend/main.py`. Rewrites secret query params (`api_key`,
   `token`, `key`, `secret`, `password`, `session`, `sig`, `invite`,
   `redeem`, …) and the token segment of the invite/redeem path prefixes
   to `<redacted>`. `device_id`/`channel`/`chat_id` stay visible.
   Verified safe: uvicorn configures logging in `Config.__init__` before
   importing the app, and `dictConfig` never clears `logger.filters`.
2. **`backend/auth.py`** — `websocket_caller`/`websocket_authorized` now
   resolve `x-api-key` + `x-device-id` headers (order: header → query →
   session cookie, mirroring HTTP `caller_name`). New `ws_connect()`
   client helper sends the key as a header, tolerating websockets
   `<14` (`extra_headers`) vs `>=14` (`additional_headers`).
3. **Clients migrated off query keys:**
   - `pwa/app.js`, `pwa/guest/guest.js`, `pwa/cards/ada-chat-card.js` —
     drop `api_key` from the ws URL entirely; they already mint the
     `ada_session` cookie via `POST /api/auth/session` before connecting.
   - `backend/line_relay.py`, `backend/tg_relay.py`,
     `scripts/scenario-live.py`, `tests/bench/ws-load.py` — connect via
     `auth.ws_connect()` (header auth).
   - `pwa/cards/ada-webchat-card.js` — **kept** `?api_key=`: it is a
     cross-origin widget on the boards WP site (no cookie possible —
     CORS `allow_credentials=False`, SameSite=Lax; browsers cannot set WS
     headers). The scrub filter is what protects it. Subprotocol auth
     would be the follow-up if we want it fully out of the URL.
4. **Docs:** `docs/kb/ada-secrets-hygiene.md` gained a "Request-URL
   secrets" section recording the rule and the new transports.

## Verification

- `pytest tests/` — **2165 passed, 8 skipped** (incl. new
  `tests/test_log_redact.py` + header-auth cases in `test_auth.py`).
- `python3 scripts/tool-lint.py` — clean.
- Live uvicorn 0.35.0 smoke (worktree venv, scratch app):
  - header-auth connect logged `"WebSocket /ws?device_id=probe&channel=web" [accepted]` — no key at all;
  - legacy `?api_key=` connect logged `"WebSocket /ws?api_key=<redacted>&device_id=probe2" [accepted]`;
  - `GET /i/<redacted>?api_key=<redacted> HTTP/1.1` — invite path token and query key both scrubbed.

## Follow-ups (not done here — need idc03/ops)

- **Rotate `devin-spike-20261222`** (and audit other keys that connected
  over `?api_key=` since logging began — journal history predates this
  fix). Per ada-secrets-hygiene §3 the exposed key is live until rotated;
  the scrub only stops *new* leakage.
- Deploy via `~/.local/bin/deploy-ada.sh` on idc03 (normal flow; this
  branch is not pushed per dispatch rules).
- Optional: ws subprotocol auth for `ada-webchat-card` to remove the
  last query-key client.
- Note: sibling card `ada-ws-apikey-query-log-hygiene` (SEC-2888) was
  dispatched in parallel on mn01 — likely duplicate scope; whichever
  lands second should dedupe.

spec_coverage:
  - item: "(a) strip query string from uvicorn access log for /ws (log path only)"
    status: done
    note: "Exceeded — backend/log_redact.py redacts secret params on BOTH uvicorn.access and uvicorn.error while keeping device_id/channel; verified live against uvicorn 0.35.0"
  - item: "(b) move auth to a header/subprotocol for WS (extend websocket_caller to headers)"
    status: done
    note: "x-api-key + x-device-id headers supported (header→query→cookie); ws_connect() helper; relays/scripts/browser clients migrated where transport allows"
  - item: "(c) both"
    status: done
    note: "Both layers landed in one commit 1a2280e"
  - item: "audit whether other endpoints log secrets (invite/redeem URLs)"
    status: done
    note: "Found: /i/<tok>, /redeem/<tok>, /api/invite/<tok>, /api/chaba/ha-bridge/<tok> path tokens + any ?api_key= HTTP query hit uvicorn.access — all covered by the same filter; documented in docs/kb/ada-secrets-hygiene.md §4"
  - item: "rotate devin-spike-20261222 key after fix lands"
    status: not-done
    note: "Ops action on idc03 — outside worktree scope; flagged as required follow-up (key already in journal history)"

lessons:
  - The `WebSocket /ws?... [accepted]` journal line is uvicorn.error (websockets_impl.asgi_send), NOT uvicorn.access — filter both loggers.
  - websockets.connect header kwarg renamed at v14: `extra_headers` → `additional_headers`; auth.ws_connect() sniffs `websockets.__version__`.
  - dictConfig replaces handlers but never clears logger.filters — import-time filter install in the ASGI module survives uvicorn startup.
  - Browser WS cannot send headers and cross-origin widgets get no cookie — query api_key must remain a supported fallback; server-side log scrubbing is the only universal fix.
