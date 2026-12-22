# Dispatch outcome — ada-voice-ws-api-key-leaks-into-uvicorn-2248c0

## What was found

`journalctl -u ada-ha-tony` logged the full WS handshake request target —
uvicorn 0.35 logs `' %s - "WebSocket %s" [accepted]'` on the `uvicorn.error`
logger with `get_path_with_query_string(scope)`, so `?api_key=ada-<secret>`
landed in plaintext journal on every connect. The same leak existed on the
HTTP side: `uvicorn.access` logs `path?query` for every request, and the
app accepts `?api_key=` on REST calls plus bearer tokens in URL paths
(`/i/<invite-tok>`, `/redeem/<tok>` → 302 to `/?api_key=<raw key>`,
`/api/invite/<tok>`, `/api/chaba/ha-bridge/<tok>`).

## What changed (option c — both)

- **`backend/log_redact.py` (new)** — `logging.Filter`s on `uvicorn.access`
  and `uvicorn.error` rewrite the logged request target: secret path
  segments and secret query-param values become `<redacted>`; benign params
  (device_id, channel, chat_id, mode) are preserved. Segment-anchored so it
  works under the `/apps/ha/ada-tony/` proxy prefix. `install()` runs at
  `pwa_server`/`backend.main` import — covers every service regardless of
  launch flags.
- **`backend/auth.py`** — `websocket_caller`/`websocket_authorized` now
  resolve the key from `x-api-key` header → `ada-key.*`
  Sec-WebSocket-Protocol → legacy `?api_key=` query (first credential that
  resolves wins; session-cookie fallback unchanged). `x-device-id` header
  now satisfies device binding like `?device_id=` did.
  `websocket_subprotocol()` returns the offered `ada-key.*` protocol for
  `accept()` to echo (browsers require the server to pick one).
- **`pwa_server.py`** — installs log redaction; `/ws` echoes the offered
  subprotocol on accept.
- **`backend/main.py`** — installs the same redaction (its `/ws/*` endpoints
  take no key, but the guard is free).
- **Clients moved off `?api_key=`**: `pwa/app.js`, `pwa/cards/
  ada-chat-card.js`, `pwa/cards/ada-webchat-card.js`, `pwa/guest/guest.js`
  offer `ada-key.<key>` as a WS subprotocol (query fallback kept for keys
  with non-token chars); `backend/line_relay.py`, `backend/tg_relay.py`,
  `scripts/scenario-live.py`, `tests/bench/ws-load.py` send `x-api-key`
  via `websockets.connect` headers (inspect shim covers the
  `extra_headers`→`additional_headers` rename on websockets≥15).
- **`docs/kb/msg-lane-multihome-routing.md`** — relay connect doc updated.
- **`docs/ssot/jobs/ada/2026-12-22-ws-api-key-log-leak.yml`** — decision trail.

## Audit result (other endpoints)

No app-level code logs URLs/keys. The remaining `?api_key=` producers are
intentional compat surfaces (cast-to-screen URLs in `tool_runner/cms.py`,
the `/redeem/` → `/?api_key=` landing redirect) — all covered by the
access-log redaction. Invite/redeem/HA-bridge bearer paths are redacted.

## Verification

- `pytest tests/ -x -q`: **2170 passed, 8 skipped** (includes 5 new
  `test_auth.py` WS-transport tests + 12 new `test_log_redact.py`).
- `python3 scripts/tool-lint.py`: clean.
- Live probe (real uvicorn 0.35 + websockets 16.1.1 client): subprotocol,
  `x-api-key` header, and legacy `?api_key=` auth all resolve `caller=tony`;
  negotiated subprotocol echoed; bad key rejected pre-accept; uvicorn.error
  output shows `api_key=<redacted>` while `device_id`/`mode` remain.
- `node --check` clean on all four edited JS files.

## Not done / follow-ups

- Key rotation (`devin-spike-20261222`) requires the fix deployed first —
  journal history still holds the leaked value. Documented in the job doc's
  `deploy_notes`; operator step after `deploy-ada.sh` on idc03.
- No deploy performed (dispatch rules); merge to `main` + normal deploy flow.

spec_coverage:
  - item: "(a) strip query string from uvicorn access log for /ws (log path only)"
    status: done
    note: "backend/log_redact.py redacts secrets in the logged target on both uvicorn.access and the uvicorn.error WS-handshake lines — stronger than path-only (keeps device_id/channel for debugging, also covers HTTP ?api_key= and invite/redeem token paths)"
  - item: "(b) move auth to a header/subprotocol for WS (extend websocket_caller to headers)"
    status: done
    note: "auth.py accepts x-api-key header + ada-key.* subprotocol + x-device-id; pwa_server echoes subprotocol; all in-repo clients migrated"
  - item: "(c) both"
    status: done
    note: "log redaction AND header/subprotocol auth both landed"
  - item: "audit whether other endpoints log secrets (invite/redeem URLs)"
    status: done
    note: "found + fixed: /i/, /redeem/, /api/invite/, /api/chaba/ha-bridge/ path tokens and ?api_key= on any HTTP request (incl. /redeem -> /?api_key= landing) all redacted; no other app-level secret logging found"
  - item: "rotate devin-spike-20261222 key after fix lands"
    status: not-done
    note: "requires merge+deploy to idc03 first (journal history still contains it); flagged in job doc deploy_notes — operator step, not code"

lessons:
  - uvicorn logs WS handshakes on `uvicorn.error` ('%s - "WebSocket %s" [accepted]') with full path?query — filtering `uvicorn.access` alone misses the actual leak; cover both loggers.
  - `websockets.connect` header kwarg renamed extra_headers→additional_headers at websockets 15 — unpinned dep means resolve the kwarg via inspect.signature.
  - Browser WebSocket can't set headers — Sec-WebSocket-Protocol `ada-key.<key>` is the header-equivalent; server must echo it in accept() or Chrome fails the handshake.
  - pwa_server sits behind a /apps/ha/<instance>/ proxy prefix — secret-path log redaction must match at segment boundaries, not `^/`.
