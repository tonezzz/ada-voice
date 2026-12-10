"""wp_post — absorbed into `wp` action='post'
(tools.d/wp.py, card ada-tool-consolidation-merge-overlapping-615ba9).
This module stays as the implementation seat — it is NOT manifest-
declared; the wp tool dispatches here and the wp_post name lives on as
a tool_runner._ALIASES row. Original docstring:

publish a LINE chat message as a post on the boards
WordPress site and hand back the link to send in chat.

The kk lane members chat in LINE ("post to my site: ..." or a photo with
a caption) and expect a live page back — card line-wp-site-manager
(OPS-0640). This tool does the deterministic half: tag the member,
optionally upload archived LINE media, create the post, and
return the public URL. The WP plumbing is backend/wp_door.py — every
call goes through board-api POST /wp; this host holds no wp-boards.env
(card nesttools-ada-voice-wp-door-rewire, SEC-2048).
"""

from __future__ import annotations

from typing import Any

import httpx

from backend import wp_door as wp

DECLARATION = {
    "name": "wp_post",
    "description": (
        "Post a free-form entry to a member's WordPress page on the "
        "boards site (persons: tony, kk, nhong) — webboard/'ลงเว็บ' asks. "
        "Structured saves (expense/contact/reminder/asset) go to "
        "cpt_post. Returns the public URL."),
    "parameters": {
        "type": "object",
        "properties": {
            "person": {
                "type": "string",
                "description": "Member page: tony, kk, or nhong.",
            },
            "title": {"type": "string", "description": "Post title."},
            "content": {
                "type": "string",
                "description": "Post body text (Thai ok).",
            },
            "publish": {
                "type": "boolean",
                "description": "Publish immediately (default true); "
                               "false creates a preview draft.",
            },
            "media_url": {
                "type": "string",
                "description": "Optional /relay-img/arch/... URL of a "
                               "photo the user just sent — embedded at "
                               "the top of the post.",
            },
        },
        "required": ["person", "title", "content"],
    },
}


async def run(runner: Any, **args: Any) -> dict:
    person = str(args.get("person") or "").strip().lower()
    title = str(args.get("title") or "").strip()
    content = str(args.get("content") or "").strip()
    publish = bool(args.get("publish", True))
    media_url = str(args.get("media_url") or "").strip()

    if person not in wp.PEOPLE:
        return {"ok": False, "error": f"person must be one of {wp.PEOPLE}"}
    if not title or not content:
        return {"ok": False, "error": "title and content required"}

    try:
        async with httpx.AsyncClient(timeout=30,
                                     follow_redirects=True) as client:
            media_id, media_src, media_note = None, "", ""
            if media_url:
                local = wp.media_local_path(media_url)
                if not local:
                    media_note = " (photo skipped — not found in archive)"
                else:
                    up = await wp.upload_media_path(local, client=client)
                    if up.get("ok"):
                        media_id = up.get("id")
                        media_src = wp.https(up.get("source_url") or "")
                    else:
                        media_note = " (photo upload failed)"

            body = (f'<p><img src="{media_src}" alt=""/></p>\n'
                    if media_src else "") + wp.paragraphs(content)

            res = await wp.create(
                "posts", title=title, content_html=body,
                status="publish" if publish else "draft",
                featured_media=media_id, person=person,
                client=client)
            if not res.get("ok"):
                return {"ok": False,
                        "error": res.get("error") or "post create failed"}
            return {
                "ok": True,
                "id": res.get("id"),
                "url": wp.https(res.get("link") or ""),
                "status": "publish" if publish else "draft",
                "media_url": media_src or None,
                "note": media_note or None,
                "tag_archive": f"{wp.PUBLIC_BASE}/index.php/tag/{person}/",
            }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
