#!/usr/bin/env python3
"""Tool: hotmail_mail — Tony's Hotmail/Outlook.com Microsoft-365 account.

Thin wrapper over chaba's scripts/hotmail-graph.py (Graph OAuth2 client;
refresh token lives in ~/.config/secrets/hotmail-graph.env — a
rotating_vars slot, SEC-1801 safe). One consent covers mail, calendar,
To Do tasks, contacts and OneDrive files on the chaba-hotmail app
registration.

Voice flow: action=unread or search returns message ids — pass one back
as message_id with action=read. Answers should cite sender/subject/date
and never invent content the tool didn't return.

Env:
    CHABA_REPO        chaba checkout holding scripts/hotmail-graph.py
                      (default ~/CascadeProjects/chaba)
    HOTMAIL_GRAPH_PY  explicit script path override
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DECLARATION = {
    "name": "hotmail_mail",
    "description": (
        "Tony's Hotmail Microsoft-365 account — unread mail, search, "
        "read a message, calendar events, To Do tasks, contacts, "
        "OneDrive files. Use for 'check my hotmail', 'Microsoft "
        "calendar', 'Outlook mail/tasks/contacts/files'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["unread", "search", "read", "mark_read",
                         "calendar", "tasks", "contacts", "files",
                         "whoami"],
                "description": "what to fetch",
            },
            "query": {
                "type": "string",
                "description": "search text (action=search) or name "
                               "filter (action=contacts)",
            },
            "message_id": {
                "type": "string",
                "description": "Graph message id returned by "
                               "unread/search (action=read or mark_read)",
            },
            "full": {
                "type": "string",
                "description": "'yes' returns full body text on "
                               "action=read (default is the preview)",
            },
            "days": {
                "type": "integer",
                "description": "calendar horizon in days (default 14)",
            },
            "limit": {
                "type": "integer",
                "description": "max items returned (default 10, cap 25)",
            },
            "folder": {
                "type": "string",
                "description": "mail folder for action=unread "
                               "(default inbox)",
            },
            "path": {
                "type": "string",
                "description": "OneDrive folder path for action=files "
                               "(default /)",
            },
        },
        "required": ["action"],
    },
}

_REPO = Path(os.environ.get("CHABA_REPO", "~/CascadeProjects/chaba")).expanduser()
_SCRIPT = Path(os.environ.get(
    "HOTMAIL_GRAPH_PY", _REPO / "scripts" / "hotmail-graph.py")).expanduser()
_TIMEOUT = 90
_MAX_LIMIT = 25
_HTML_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")

_ACTION_ARGV = {
    "unread": ["mail-list", "--unread"],
    "search": ["mail-search"],
    "read": ["mail-read"],
    "mark_read": ["mail-mark-read"],
    "calendar": ["calendar"],
    "tasks": ["tasks"],
    "contacts": ["contacts"],
    "files": ["files"],
    "whoami": ["whoami"],
}


def _script() -> Path:
    return _SCRIPT if _SCRIPT.is_absolute() else _REPO / _SCRIPT


def _limit(args: dict[str, Any]) -> int:
    try:
        n = int(args.get("limit") or 10)
    except (TypeError, ValueError):
        n = 10
    return max(1, min(n, _MAX_LIMIT))


def _build_argv(action: str, args: dict[str, Any]) -> list[str] | None:
    argv = [*_ACTION_ARGV[action]]
    n = _limit(args)
    if action == "unread":
        argv += ["-n", str(n)]
        folder = str(args.get("folder") or "").strip()
        if folder:
            argv += ["--folder", folder]
    elif action == "search":
        q = str(args.get("query") or "").strip()
        if not q:
            return None
        argv += [q, "-n", str(n)]
    elif action in ("read", "mark_read"):
        mid = str(args.get("message_id") or "").strip()
        if not mid:
            return None
        argv.append(mid)
        if action == "read" and str(args.get("full") or "").strip().lower() in ("yes", "true", "1"):
            argv += ["--full", "--chars", "6000"]
    elif action == "calendar":
        argv += ["-n", str(n)]
        try:
            argv += ["--days", str(max(1, min(int(args.get("days") or 14), 90)))]
        except (TypeError, ValueError):
            pass
    elif action == "contacts":
        argv += ["-n", str(n)]
        q = str(args.get("query") or "").strip()
        if q:
            argv.append(q)
    elif action == "files":
        argv += ["-n", str(n)]
        path = str(args.get("path") or "").strip() or "/"
        argv += ["--path", path]
    if action != "whoami":
        argv.append("--json")
    return argv


def _sender(msg: dict) -> str:
    ea = ((msg.get("from") or {}).get("emailAddress") or {})
    name, addr = ea.get("name") or "", ea.get("address") or ""
    return f"{name} <{addr}>" if name else addr or "?"


def _trim_message(m: dict) -> dict:
    return {
        "id": m.get("id"),
        "from": _sender(m),
        "subject": m.get("subject") or "(no subject)",
        "date": m.get("receivedDateTime"),
        "unread": m.get("isRead") is False,
    }


def _shape(action: str, data: Any, args: dict[str, Any]) -> dict[str, Any]:
    if action in ("unread", "search"):
        msgs = data if isinstance(data, list) else []
        return {"ok": True, "action": action, "count": len(msgs),
                "messages": [_trim_message(m) for m in msgs]}
    if action == "read":
        if not isinstance(data, dict):
            return {"ok": False, "error": "unexpected read payload"}
        out = _trim_message(data)
        preview = data.get("bodyPreview") or ""
        if str(args.get("full") or "").strip().lower() in ("yes", "true", "1"):
            body = (data.get("body") or {}).get("content", "")
            text = _WS.sub(" ", _HTML_TAG.sub(" ", body)).strip()
            out["body"] = text[:6000]
        else:
            out["preview"] = preview[:500]
        return {"ok": True, "action": action, "message": out}
    if action == "calendar":
        evs = data if isinstance(data, list) else []
        return {"ok": True, "action": action, "count": len(evs),
                "events": [{
                    "subject": e.get("subject") or "(no subject)",
                    "start": (e.get("start") or {}).get("dateTime"),
                    "end": (e.get("end") or {}).get("dateTime"),
                    "all_day": bool(e.get("isAllDay")),
                    "location": ((e.get("location") or {}).get("displayName")),
                } for e in evs]}
    if action == "tasks":
        lists = data if isinstance(data, list) else []
        out_lists = []
        for tl in lists:
            open_t = [t for t in (tl.get("tasks") or [])
                      if t.get("status") != "completed"]
            out_lists.append({
                "list": tl.get("list"),
                "open": len(open_t),
                "tasks": [{
                    "title": t.get("title"),
                    "status": t.get("status"),
                    "due": (t.get("dueDateTime") or {}).get("dateTime"),
                } for t in open_t[:15]],
            })
        return {"ok": True, "action": action, "lists": out_lists}
    if action == "contacts":
        cs = data if isinstance(data, list) else []
        return {"ok": True, "action": action, "count": len(cs),
                "contacts": [{
                    "name": c.get("displayName"),
                    "emails": [e.get("address") for e in
                               (c.get("emailAddresses") or [])],
                    "phones": [p for p in (
                        c.get("mobilePhone"),
                        *(c.get("homePhones") or []),
                        *(c.get("businessPhones") or [])) if p],
                } for c in cs]}
    if action == "files":
        items = data if isinstance(data, list) else []
        return {"ok": True, "action": action, "count": len(items),
                "items": [{
                    "name": i.get("name"),
                    "kind": "dir" if "folder" in i else "file",
                    "size": i.get("size"),
                    "modified": i.get("lastModifiedDateTime"),
                } for i in items]}
    if action == "mark_read":
        marked = (data.get("marked_read") or data.get("marked_unread")
                  or []) if isinstance(data, dict) else []
        return {"ok": True, "action": action, "marked": marked}
    if action == "whoami":
        if not isinstance(data, dict):
            return {"ok": False, "error": "unexpected whoami payload"}
        return {"ok": True, "action": action,
                "account": {k: data.get(k) for k in
                            ("displayName", "mail", "userPrincipalName")}}
    return {"ok": False, "error": f"unhandled action {action!r}"}


async def run(runner: Any, **args: Any) -> dict[str, Any]:
    action = str(args.get("action") or "").strip().lower()
    if action not in _ACTION_ARGV:
        return {"ok": False,
                "error": f"unknown action {action!r} — one of "
                         f"{sorted(_ACTION_ARGV)}"}
    argv = _build_argv(action, args)
    if argv is None:
        return {"ok": False,
                "error": "missing required arg: action=search needs "
                         "'query', action=read needs 'message_id'"}
    script = _script()
    if not script.is_file():
        return {"ok": False,
                "error": f"hotmail-graph.py not found at {script} — "
                         "set CHABA_REPO or HOTMAIL_GRAPH_PY"}
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(script), *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(),
                                          timeout=_TIMEOUT)
    except asyncio.TimeoutError:
        return {"ok": False, "error": f"hotmail-graph timed out ({_TIMEOUT}s)"}
    stdout = out.decode(errors="replace").strip()
    if proc.returncode != 0:
        return {"ok": False,
                "error": f"hotmail-graph failed (rc={proc.returncode}): "
                         f"{(err.decode(errors='replace') or stdout)[-300:]}"}
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return {"ok": False,
                "error": f"hotmail-graph returned non-JSON: {stdout[-300:]}"}
    return _shape(action, data, args)
