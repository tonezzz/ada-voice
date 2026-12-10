"""wp_read — read-only browse of the boards WordPress site: list
posts/pages/CPT entries and fetch one entry (incl. drafts) for preview.

Member-side half of card line-wp-site-manager P2: before this tool the
lanes could only WRITE (wp_post/cpt_post) — "is it up?", "what did we
post?", "read me the draft" had no answer path. action=list returns a
compact index (id/title/status/link); action=get returns the full
title + rendered body text for Ada to read back in chat — the draft
preview, since a WP draft link only renders for logged-in wp-admin
sessions (members don't have those).

Read-only by construction: every call is a GET-shaped op through
backend/wp_door (board-api POST /wp get|list|tags — the door holds the
wp-boards creds; this host has none, SEC-2048). Reads see private +
draft records the anonymous edge can't.

post_type is the door allowlist: posts, pages, place, trip, render_job,
expense, contact, reminder, asset — the dedicated-door CPTs (lesson,
news, nest_job, report, activity) are refused; read those through their
own surfaces.
"""

from __future__ import annotations

import re
from typing import Any

from backend import wp_door as wp

DECLARATION = {
    "name": "wp_read",
    "description": (
        "Read-only browse of the boards WordPress site — action=list "
        "posts/pages/CPT rows (status/person/search filters), action="
        "get one entry's title + body text (the draft preview; members "
        "have no wp-admin login)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "description": "list | get",
            },
            "post_type": {
                "type": "string",
                "description": "posts (default), pages, or a CPT kind "
                               "like expense/contact/reminder/asset/"
                               "place/trip/render_job.",
            },
            "status": {
                "type": "string",
                "description": "publish (default), draft, private, "
                               "trash, or any.",
            },
            "person": {
                "type": "string",
                "description": "Filter posts by member tag: tony, kk, "
                               "nhong (list, posts only).",
            },
            "search": {
                "type": "string",
                "description": "WP search terms (list only).",
            },
            "id": {
                "type": "integer",
                "description": "Post/page id for action=get.",
            },
            "slug": {
                "type": "string",
                "description": "Slug for action=get when the id is not "
                               "known.",
            },
            "limit": {
                "type": "integer",
                "description": "Max list rows, 1-20 (default 10).",
            },
            "full": {
                "type": "boolean",
                "description": "action=get: return the complete body "
                               "instead of the ~1200-char preview.",
            },
        },
        "required": ["action"],
    },
}

# post_type rides the REST route — keep it to the wp/v2 collection-name
# charset so a weird arg can't escape the collection shape. The door
# allowlist (wp_door.POST_TYPES) is the real gate.
_TYPE_RE = re.compile(r"^[a-z0-9_]+$")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
PREVIEW_CHARS = 1200
LIST_MAX = 20
_LIST_FIELDS = "id,title,status,date,modified,link"
_GET_FIELDS = "id,type,title,status,date,modified,link,content"


def _text(rendered: str) -> str:
    """rendered HTML -> speakable plain text."""
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", rendered or "")).strip()


def _row(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p.get("id"),
        "title": _text((p.get("title") or {}).get("rendered") or ""),
        "status": p.get("status"),
        "date": (p.get("date") or "")[:10],
        "modified": (p.get("modified") or "")[:10],
        "link": wp.https(p.get("link") or ""),
    }


async def _list(args: dict[str, Any]) -> dict[str, Any]:
    post_type = str(args.get("post_type") or "posts").strip().lower()
    status = str(args.get("status") or "publish").strip().lower()
    search = str(args.get("search") or "").strip()
    person = str(args.get("person") or "").strip().lower()
    try:
        limit = min(max(int(args.get("limit") or 10), 1), LIST_MAX)
    except (TypeError, ValueError):
        limit = 10

    if not _TYPE_RE.match(post_type):
        return {"ok": False,
                "error": f"bad post_type {post_type!r} — posts, pages, "
                         "or a CPT kind (letters/digits/_)"}
    if status not in ("publish", "draft", "private", "trash",
                      "pending", "any"):
        return {"ok": False, "error": f"bad status {status!r}"}
    if person and person not in wp.PEOPLE:
        return {"ok": False,
                "error": f"person must be one of {wp.PEOPLE}"}
    if person and post_type != "posts":
        return {"ok": False,
                "error": "person= filters posts by member tag — "
                         "CPT kinds attribute via saved_by meta "
                         "instead; drop person= and filter in chat"}

    res = await wp.list_posts(
        post_type, search=search, status=status, person=person,
        per_page=limit, fields=_LIST_FIELDS)
    if not res.get("ok"):
        return {"ok": False,
                "error": res.get("error") or "list failed"}
    rows = res.get("posts")
    if not isinstance(rows, list):
        return {"ok": False,
                "error": f"unexpected list shape for {post_type}"}
    return {"ok": True, "post_type": post_type, "status": status,
            "count": len(rows), "items": [_row(p) for p in rows]}


async def _get(args: dict[str, Any]) -> dict[str, Any]:
    post_type = str(args.get("post_type") or "posts").strip().lower()
    pid = args.get("id")
    slug = str(args.get("slug") or "").strip()
    full = bool(args.get("full"))

    if not _TYPE_RE.match(post_type):
        return {"ok": False, "error": f"bad post_type {post_type!r}"}
    if not pid and not slug:
        return {"ok": False, "error": "action=get needs id= or slug="}

    if pid:
        res = await wp.get(post_type, id=int(pid), fields=_GET_FIELDS)
    else:
        res = await wp.get(post_type, slug=slug, fields=_GET_FIELDS)
    if not res.get("ok"):
        err = res.get("error") or "get failed"
        if "404" in err or "no " in err.lower():
            return {"ok": False,
                    "error": f"no {post_type} entry for "
                             f"{'id ' + str(pid) if pid else 'slug ' + slug!r}"}
        return {"ok": False, "error": err}
    data = res.get("post")
    if not isinstance(data, dict):
        return {"ok": False,
                "error": f"unexpected get shape for {post_type}"}

    body = _text((data.get("content") or {}).get("rendered") or "")
    truncated = len(body) > PREVIEW_CHARS and not full
    if truncated:
        body = body[:PREVIEW_CHARS].rstrip() + " …"
    status = data.get("status")
    return {
        "ok": True,
        "id": data.get("id"),
        "post_type": data.get("type") or post_type,
        "title": _text((data.get("title") or {}).get("rendered") or ""),
        "status": status,
        "date": (data.get("date") or "")[:10],
        "modified": (data.get("modified") or "")[:10],
        "link": wp.https(data.get("link") or ""),
        "content": body,
        "truncated": truncated,
        # A draft's permalink only renders inside a wp-admin session —
        # members have no login, so 'content' above IS the preview.
        "note": (f"status is {status} — not publicly visible; read "
                 "the content back in chat as the preview, then "
                 "wp_update status=publish after the member says yes")
                if status != "publish" else None,
    }


async def run(runner: Any, **args: Any) -> dict:
    action = str(args.get("action") or "").strip().lower()
    if not wp.configured():
        return {"ok": False,
                "error": "board-api /wp door unreachable — BOARD_API "
                         "unset and no default resolved"}
    try:
        if action == "list":
            return await _list(args)
        if action == "get":
            return await _get(args)
        return {"ok": False,
                "error": "action must be list or get"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
