"""Scrub bearer secrets out of uvicorn request-line logs.

Uvicorn writes the full path+query into two log streams:

- ``uvicorn.access`` — ``<client> - "GET /path?query HTTP/1.1" <status>``
- ``uvicorn.error``  — ``<client> - "WebSocket /path?query" [accepted]``

Both carry ``?api_key=<key>`` on /ws connects (member keys are bearer
credentials) and path-embedded invite/redeem tokens (``/i/<tok>``,
``/redeem/<tok>``, ``/api/invite/<tok>[/redeem]``,
``/api/chaba/ha-bridge/<tok>``). None of that may reach journal logs —
anyone with journal access on the host could replay the credential
(SEC-3013 / SEC-2888).

``install()`` attaches a logging.Filter to both loggers. Call it at app
import time: uvicorn configures its logging in ``Config.__init__`` before
importing the ASGI app, and ``logging.config.dictConfig`` removes
handlers but never clears ``logger.filters`` — so the filter survives
for the process lifetime. Client-side, prefer ``x-api-key`` headers
(``auth.ws_connect``) or the session cookie over query-string keys;
this filter is the safety net for every client that still sends them.
"""

from __future__ import annotations

import logging
import re
from typing import Any

REDACTED = "<redacted>"

# Query parameter names whose values are credentials. Explicit list —
# device_id/channel/chat_id/name/etc. stay visible for debugging.
_SECRET_QUERY_NAMES = frozenset({
    "api_key", "apikey", "key", "token", "secret", "password", "passwd",
    "sig", "signature", "auth", "auth_token", "access_token",
    "session", "session_token", "sessionid", "invite", "invite_token",
    "redeem", "redeem_token", "private_key", "client_secret",
})

_SECRET_QUERY_RE = re.compile(
    r"(?i)([?&](?:" + "|".join(sorted(_SECRET_QUERY_NAMES)) + r")=)[^&\s\"']*"
)

# Path prefixes whose next segment is a bearer token. The invite landing
# (/i/<tok>[/manifest.json]) and redeem/invite/ha-bridge routes all carry
# the secret in the path, which query redaction alone cannot reach.
_SECRET_PATH_RE = re.compile(
    r"(?i)(/(?:i|redeem|api/invite|api/chaba/ha-bridge)/)[^/?#\s\"']+"
)


def redact_request_target(target: Any) -> Any:
    """Return `target` with secret query values and token path segments
    replaced by <redacted>. Non-str input passes through untouched."""
    if not isinstance(target, str) or not target:
        return target
    if "?" not in target and "/" not in target:
        return target
    target = _SECRET_PATH_RE.sub(r"\1" + REDACTED, target)
    return _SECRET_QUERY_RE.sub(r"\1" + REDACTED, target)


class SecretScrubFilter(logging.Filter):
    """Rewrite LogRecord args/msg in place so formatted output carries no
    credential material. uvicorn access records unpack
    (client, method, path+query, version, status); the ws handshake lines
    on uvicorn.error unpack (client, path+query[, status]). Scrubbing
    every string arg covers both plus any future call site."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = redact_request_target(record.msg)
            args = record.args
            if isinstance(args, tuple):
                record.args = tuple(
                    redact_request_target(a) for a in args
                )
            elif isinstance(args, dict):
                record.args = {
                    k: redact_request_target(v) for k, v in args.items()
                }
            elif isinstance(args, str):
                record.args = redact_request_target(args)
        except Exception:
            pass
        return True


_INSTALLED = False


def install() -> None:
    """Attach SecretScrubFilter to uvicorn.access and uvicorn.error.
    Idempotent; safe to call even when uvicorn never runs (the named
    loggers are created on demand and simply never emit)."""
    global _INSTALLED
    if _INSTALLED:
        return
    flt = SecretScrubFilter()
    for name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, SecretScrubFilter) for f in logger.filters):
            logger.filters.append(flt)
    _INSTALLED = True
