# Dispatch outcome — ws credential hygiene hardening (SEC-3081)

**Card:** `ada-voice-ws-log-hygiene-hardening-20261222`
**Branch:** `dispatch/20261222-224307-finish-ws-credential-hygiene-i` @ `8275bb8`
**Result:** both code items implemented, tested (2174 passed), and
verified end-to-end against real uvicorn + websockets. Prod deploy is
the post-merge step (see spec_coverage).

## What changed

1. **`backend/log_redact.py` — device_id hashing.** `redact_request_target`
   gained a third pass: `device_id=<v>` → `device_id=dev-<sha256(v)[:12]>`.
   Deterministic (same device correlates across log lines), unkeyed
   sha256 (values are random ids). The AUTH path is untouched —
   `ws.query_params`/`enforce_device` still see the raw value; only
   rendered log output is transformed. Module docstring +
   `docs/kb/ada-secrets-hygiene.md` §4 updated (the "device_id stays
   visible" note is now "hashed").

2. **WS subprotocol auth — `ada-webchat-card` off `?api_key=`.**
   - `backend/auth.py`: `WS_SUBPROTOCOL="ada-auth"`,
     `WS_KEY_PREFIX="ada-key."`, `_ws_subprotocol_key()` parses the
     `ada-key.<key>` token out of `Sec-WebSocket-Protocol`;
     `websocket_caller` precedence is now x-api-key header →
     ada-key.* subprotocol → `?api_key=` query → session cookie.
     New `ws_accept_subprotocol()` returns `"ada-auth"` when offered.
   - `pwa_server.py` `/ws`: `await ws.accept(subprotocol=...)` echoes
     `ada-auth` when the client offered it (auth check unchanged, still
     before accept).
   - `pwa/cards/ada-webchat-card.js`: offers
     `["ada-auth", "ada-key.<key>"]` with **no** api_key in the URL.
     If the handshake is refused before `open` (lane predates
     subprotocol auth), it retries once with `?api_key=` and marks
     `_queryKey`; a successful query connect clears the mark so the
     next connect re-probes subprotocol (self-heals on lane upgrade).
     Keys that aren't RFC-7230 tokens use query from the start.
   - Server-side query/header/cookie fallbacks all remain for
     non-browser clients.

3. **Tests:** `tests/test_log_redact.py` (hash determinism/distinct/
   repeated params, filter args) and `tests/test_auth.py` (subprotocol
   auth, precedence vs header/query, parse edges, accept helper).

## Verification

- `pytest tests/` — **2174 passed, 8 skipped** (worktree venv,
  python3.12). `scripts/tool-lint.py` — clean.
- `node --check pwa/cards/ada-webchat-card.js` — clean.
- **Live uvicorn smoke** (scratch FastAPI app on the real
  `backend.auth` + `backend.log_redact`, websockets 16.1.1 client,
  `ADA_API_KEY=smoke-key`):
  - subprotocol connect → `OPEN subprotocol='ada-auth'`; server log
    `"WebSocket /ws?channel=web&chat_id=web-smoke&mode=text&device_id=dev-1daee6109cbe" [accepted]` — **no key in the URL at all**
  - `?api_key=` connect → `api_key=<redacted>` + same `dev-` hash
  - `x-api-key` header connect → accepted, no key in URL
  - bad key via subprotocol AND via query → HTTP 403 both
  - raw `dev-raw-device-123` and `smoke-key`: **0 occurrences** in the
    server log; `dev-1daee6109cbe` == `sha256("dev-raw-device-123")[:12]`
- **idc03 baseline** (pre-deploy, `journalctl --user -u ada-ha-tony`):
  OPS-3080 redaction is live — `api_key=<redacted>` — but
  `device_id=chaba-phone` / `device_id=dispatch-verify-redact` still
  sit **raw**. This delta is what hashes them.

## Deploy + verify status

Not run — it is explicitly "after merge". idc02 has no push creds for
ada-voice (push guard on the card's runner-defer log) and dispatch
rules bar push; merge-sweep lands `8275bb8`, then
`~/.local/bin/deploy-ada.sh` on idc03 carries only this delta (idc03
already runs `a12ce31` with redaction live). Post-deploy check:
`journalctl --user -u ada-ha-tony` must show `device_id=dev-<hash>`
(never raw) and no `api_key=` on new connects, plus a webchat card
session reaching `channel=web` ready. The expected log shape is proven
by the smoke test above.

Job trail: `docs/ssot/jobs/ada/2026-12-22-ws-credential-hygiene-hardening.yml`.

spec_coverage:
  - item: "1. Hash device_id in logs — log_redact.py hash pass device_id=<v> → dev-<sha256[:12]>, deterministic, auth path keeps raw value; update tests/test_log_redact.py + docs/kb/ada-secrets-hygiene.md"
    status: done
    note: "8275bb8 — _DEVICE_ID_RE/_hash_device_id in redact_request_target; 10 log_redact tests pass; kb §4 rewritten; live uvicorn log shows device_id=dev-1daee6109cbe, raw id 0 occurrences"
  - item: "2. ada-webchat-card off ?api_key= — subprotocol 'ada-auth, ada-key.<key>', auth parses token (x-api-key slot), /ws accepts subprotocol='ada-auth', card migrates with ?api_key= fallback for old lanes, server fallbacks kept, tests for auth parse + redact"
    status: done
    note: "8275bb8 — auth._ws_subprotocol_key + ws_accept_subprotocol, precedence header→subprotocol→query→cookie; pwa_server accept(subprotocol=); card offers protocols keyless-URL with one-shot query fallback + re-probe; 3 new auth tests; smoke: negotiated 'ada-auth', query/header still auth, bad keys 403"
  - item: "3. Deploy + verify on idc03 — deploy-ada.sh after merge, journalctl shows device_id=dev-<hash> never raw, no api_key= on new connects, webchat card session connects (channel=web ready)"
    status: partial
    note: "Prod deploy not run — requires merge to origin/main first; idc02 cannot push ada-voice (push guard) and dispatch rules bar push. Local live-uvicorn verification of the exact expected journal output is done; idc03 baseline confirms the gap (raw device_id live now). Post-merge step: deploy-ada.sh on idc03 + journalctl check — merge-sweep should card the remainder."

lessons:
  - Starlette/uvicorn refuse a pre-accept ws.close() as HTTP 403 — browsers see onclose 1006, never the app's 4401; client-side "was it an old lane?" detection must use onopen-fired, not close codes.
  - websockets.connect() kwarg for headers is `additional_headers` on v16 (auth.ws_connect already sniffs <14 vs >=14); `subprotocols=[...]` is the offer list and `ws.subprotocol` reports the negotiated pick.
  - `Sec-WebSocket-Protocol` is the only credential channel browsers get cross-origin without cookies — handshake headers never reach uvicorn's request-line log, which is why ada-key.* works where ?api_key= couldn't.
  - The main-checkout .venv (/home/tony/CascadeProjects/ada-voice/.venv) runs this worktree's tests fine — no per-worktree venv needed.
