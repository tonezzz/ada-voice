"""Redact secrets from uvicorn's request logs.

Two uvicorn loggers carry the request target (path + query string):

  - ``uvicorn.access`` — '%s - "%s %s HTTP/%s" %d' with args
    (client, method, path?query, http_version, status). Every HTTP
    request lands here, including ``/?api_key=...`` (the /redeem/
    landing redirect hands the raw key back in the page URL) and the
    bearer-token paths ``/i/<tok>``, ``/redeem/<tok>``,
    ``/api/invite/<tok>``, ``/api/chaba/ha-bridge/<tok>``.
  - ``uvicorn.error`` — '%s - "WebSocket %s" [accepted|403|%d]' with
    args (client, path?query[, status]). The /ws handshake logs
    ``?api_key=`` in plaintext (card ada-voice-ws-api-key-leaks).

``install()`` attaches logging filters that rewrite the logged target —
call once at app import so every service running this app is covered
regardless of launch flags. Filters only mutate LogRecord args; they
never touch the request itself.
"""

from __future__ import annotations

import logging
import re

# Path prefixes whose first path segment after the prefix is a bearer
# token (invite links, one-time redeems, HA auto-login bridge). The
# token is replaced; trailing segments (/manifest.json, /redeem) stay.
# Matched at any segment boundary — the app can sit behind a reverse-
# proxy mount prefix (/apps/ha/ada-tony/i/<tok>) and scope["path"] may
# carry it.
_SECRET_PATH_RE = re.compile(
    r"((?:^|/)(?:i|redeem|api/invite|api/chaba/ha-bridge)/)"
    r"[^/?#\s]+")

# Query params whose values are credentials or bearer tokens. Matched
# case-insensitively at a word boundary so `monkey=` is untouched but
# `x-api_key=` is still caught. Keep this list generous — a missed name
# leaks to the journal.
_SECRET_QUERY_RE = re.compile(
    r"(?i)\b(api_key|apikey|key|token|secret|session|password|passwd|"
    r"auth|credential|credentials|access_token|refresh_token|invite|"
    r"redeem|signature|sig|code)=([^&\s]*)")

_REDACTED = "<redacted>"


def sanitize_request_target(target: str) -> str:
    """Return path?query safe to log: secret path segments and secret
    query-param values replaced with <redacted>."""
    path, sep, query = target.partition("?")
    path = _SECRET_PATH_RE.sub(r"\1" + _REDACTED, path, count=1)
    if sep:
        query = _SECRET_QUERY_RE.sub(r"\1=" + _REDACTED, query)
        return f"{path}?{query}"
    return path


class _AccessLogFilter(logging.Filter):
    """uvicorn.access records: args = (client, method, path?query, ver, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if (isinstance(args, tuple) and len(args) >= 3
                and isinstance(args[2], str)):
            record.args = (args[0], args[1],
                           sanitize_request_target(args[2]), *args[3:])
        return True


class _WsHandshakeFilter(logging.Filter):
    """uvicorn.error WebSocket handshake records ('%s - "WebSocket %s" ...'):
    args[1] is the path?query. Other uvicorn.error records (ASGI
    exceptions, trace connection lines) have different arg shapes and
    are left alone."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.msg if isinstance(record.msg, str) else ""
        if '"WebSocket %s"' not in msg:
            return True
        args = record.args
        if (isinstance(args, tuple) and len(args) >= 2
                and isinstance(args[1], str)):
            record.args = (args[0], sanitize_request_target(args[1]),
                           *args[2:])
        return True


_installed = False


def install() -> None:
    """Attach the redaction filters to uvicorn's loggers (idempotent)."""
    global _installed
    if _installed:
        return
    _installed = True
    logging.getLogger("uvicorn.access").addFilter(_AccessLogFilter())
    logging.getLogger("uvicorn.error").addFilter(_WsHandshakeFilter())
