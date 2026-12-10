"""wp_door — board-api /wp client: the credential-free path to wp-boards.

Drop 25 (card nesttools-door-wp-cms-writes, chaba SEC-1901) + rewire
(card nesttools-ada-voice-wp-door-rewire, SEC-2048): every agent-facing
WordPress read/write goes through board-api's POST /wp door so ada
backends never hold wp-boards.env — the same rule /lesson set for the
lesson CPT, generalized to the member CMS surface. backend/wp_client.py
(the direct wp-boards.env REST client) is gone; this module plus the
pure helpers below are the whole WP surface.

Env:
    BOARD_API       board-api base URL (default the tailnet door —
                    https://idc03.taila0626a.ts.net:10000). Same var
                    lesson-add.py / inbox_door.py already honor.
    WP_DOOR_FROM    actor attribution sent as `from` (default "ada";
                    must be one of devin|ada|chaba|tony).

Contract notes (mirror docs/kb/board-api-write-door.md §/wp):
- post_type is the WP REST base allowlist: posts|pages|place|trip|
  render_job|expense|contact|reminder|asset (singular post/page
  accepted).
- status defaults private on create; updates keep the current status
  unless one is passed — never silently demote a published post.
- content is plain text -> <p>/<br> paragraphs server-side;
  content_html passes through verbatim.
- meta is a string map; the chaba-boards plugin's registered-meta table
  stays the semantic gate (unregistered keys 400 rest_invalid_meta).
- tags/person resolve name -> tag id server-side: ensure-create on
  writes, read-only lookup on list.
- op:"upsert" is slug-keyed and idempotent; op:"create" is not.
"""

from __future__ import annotations

import base64
import mimetypes
import os
import re
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

_API = (os.environ.get("BOARD_API")
        or os.environ.get("RUNNER_API")
        or "https://idc03.taila0626a.ts.net:10000").rstrip("/")
_FROM = os.environ.get("WP_DOOR_FROM", "ada")

POST_TYPES = ("posts", "pages", "place", "trip", "render_job",
              "expense", "contact", "reminder", "asset")

# -- helpers moved over from wp_client (no write path may import the
# deleted direct client) -------------------------------------------------

MEDIA_ROOT = os.path.expanduser("~/.local/share/ada/line-media")
PUBLIC_BASE = "https://boards.surf-thailand.com/wp"
PEOPLE = ("tony", "kk", "nhong")

_MEDIA_URL_RE = re.compile(r"^https?://[^/]+/relay-img/(?:arch/)?(.+)$")


def media_local_path(media_url: str) -> str | None:
    """/relay-img/(arch/)?<path> URL -> local archive file, or None."""
    m = _MEDIA_URL_RE.match(media_url.strip())
    if not m:
        return None
    rel = urllib.parse.unquote(m.group(1)).lstrip("/")
    if ".." in rel:
        return None
    p = os.path.join(MEDIA_ROOT, rel)
    return p if os.path.isfile(p) else None


def https(url: str) -> str:
    """Normalise a WP-returned URL for public display: force https and
    rewrite the internal siteurl host (boards.h3.gizmo-thailand.com) to
    the public surf domain — WP's siteurl used to point at the origin."""
    u = re.sub(r"^http://", "https://", url or "")
    u = re.sub(r"^https://boards\.h3\.gizmo-thailand\.com",
               "https://boards.surf-thailand.com", u)
    return u


def sniff_media(path: str) -> tuple[str, str]:
    """(mime, ext) — LINE archive saves unknown blobs as .bin, which WP
    rejects on extension; sniff magic bytes instead of trusting it."""
    with open(path, "rb") as fh:
        head = fh.read(12)
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg", ".jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", ".png"
    if head[:4] == b"GIF8":
        return "image/gif", ".gif"
    if head[:4] == b"%PDF":
        return "application/pdf", ".pdf"
    if head[4:8] == b"ftyp":
        return "video/mp4", ".mp4"
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    return mime, os.path.splitext(path)[1] or ""


def paragraphs(text: str) -> str:
    return "".join(f"<p>{ln}</p>\n"
                   for ln in text.split("\n") if ln.strip())


def configured() -> bool:
    """Parity with wp_client.configured(): the door needs no per-host
    secret file — BOARD_API always resolves. Kept so rewired callers
    keep their env-check shape during migration."""
    return bool(_API)


def env() -> dict:
    """Parity shim: wp_client.env() used to return the wp-boards.env
    dict. Post-migration there is nothing to return — callers that
    branched on env contents should branch on configured() instead."""
    return {}


async def _call(op: str, client: httpx.AsyncClient | None = None,
                **fields: Any) -> dict[str, Any]:
    """One POST /wp call -> the door's response dict (ok/message/...)
    or {ok: False, error} on transport/HTTP failure — tool-run
    convention, never raises for upstream errors."""
    body = {"op": op, "from": _FROM, **fields}
    own = client is None
    if own:
        client = httpx.AsyncClient(timeout=90, follow_redirects=True)
    try:
        r = await client.post(f"{_API}/wp", json=body)
        try:
            data = r.json()
        except Exception:
            data = {"ok": False,
                    "error": f"board-api /wp non-JSON {r.status_code}"}
        if not isinstance(data, dict):
            data = {"ok": False, "error": "board-api /wp bad shape"}
        if r.status_code != 200:
            data = dict(data)
            data.setdefault("ok", False)
            data.setdefault(
                "error", f"board-api /wp {op} -> {r.status_code}")
        return data
    except Exception as exc:
        return {"ok": False,
                "error": f"board-api /wp {op} unreachable: "
                         f"{type(exc).__name__}: {exc}"}
    finally:
        if own:
            await client.aclose()


async def get(post_type: str, *, id: int | None = None,
              slug: str = "", fields: str = "",
              client: httpx.AsyncClient | None = None) -> dict:
    """op=get — one post/page/CPT record by id or slug."""
    f: dict[str, Any] = {"post_type": post_type}
    if id:
        f["id"] = id
    if slug:
        f["slug"] = slug
    if fields:
        f["fields"] = fields
    return await _call("get", client, **f)


async def list_posts(post_type: str, *, slug: str = "", search: str = "",
                     status: str = "", person: str = "",
                     tags: list | str = "", parent: int | None = None,
                     per_page: int = 20, page: int | None = None,
                     orderby: str = "", order: str = "",
                     fields: str = "",
                     client: httpx.AsyncClient | None = None) -> dict:
    """op=list — collection query; status defaults 'any' door-side."""
    f: dict[str, Any] = {"post_type": post_type, "per_page": per_page}
    for k, v in (("slug", slug), ("search", search), ("status", status),
                 ("person", person), ("parent", parent),
                 ("orderby", orderby), ("order", order),
                 ("fields", fields), ("page", page)):
        if v not in (None, ""):
            f[k] = v
    if tags:
        f["tags"] = tags
    return await _call("list", client, **f)


async def tags(slug: str = "", name: str = "", search: str = "",
               per_page: int = 20,
               client: httpx.AsyncClient | None = None) -> dict:
    """op=tags — read-only tag lookup (never creates)."""
    f: dict[str, Any] = {"per_page": per_page}
    for k, v in (("slug", slug), ("name", name), ("search", search)):
        if v:
            f[k] = v
    return await _call("tags", client, **f)


async def create(post_type: str, *, title: str = "", slug: str = "",
                 content: str = "", content_html: str = "",
                 status: str = "", meta: dict | None = None,
                 parent: int | None = None,
                 featured_media: int | None = None,
                 tags: list | str = "", person: str = "",
                 client: httpx.AsyncClient | None = None) -> dict:
    """op=create — always a new post (not idempotent; retry-safe
    callers should use upsert)."""
    f: dict[str, Any] = {"post_type": post_type}
    for k, v in (("title", title), ("slug", slug), ("content", content),
                 ("content_html", content_html), ("status", status),
                 ("parent", parent), ("featured_media", featured_media),
                 ("person", person)):
        if v not in (None, ""):
            f[k] = v
    if meta:
        f["meta"] = meta
    if tags:
        f["tags"] = tags
    return await _call("create", client, **f)


async def upsert(post_type: str, *, slug: str,
                 client: httpx.AsyncClient | None = None,
                 **kw: Any) -> dict:
    """op=upsert — update-or-create keyed on slug (idempotent).
    Accepts the same fields as create()."""
    f: dict[str, Any] = {"post_type": post_type, "slug": slug}
    for k in ("title", "content", "content_html", "status", "meta",
              "parent", "featured_media", "tags", "person"):
        if k in kw and kw[k] not in (None, ""):
            f[k] = kw[k]
    return await _call("upsert", client, **f)


async def update(post_type: str, *, id: int,
                 client: httpx.AsyncClient | None = None,
                 **kw: Any) -> dict:
    """op=update — edit an existing record by id."""
    f: dict[str, Any] = {"post_type": post_type, "id": id}
    for k in ("title", "slug", "content", "content_html", "status",
              "meta", "parent", "featured_media", "tags", "person"):
        if k in kw and kw[k] not in (None, ""):
            f[k] = kw[k]
    return await _call("update", client, **f)


async def upload_media(filename: str, data: bytes, *,
                       mime: str = "", alt: str = "",
                       client: httpx.AsyncClient | None = None) -> dict:
    """op=upload_media — binary goes up as base64 inside the JSON door
    call (door caps at BOARD_API_WP_MEDIA_MAX_BYTES, default 15 MiB)."""
    f: dict[str, Any] = {
        "filename": filename,
        "content_b64": base64.b64encode(data).decode(),
    }
    if mime:
        f["mime"] = mime
    if alt:
        f["alt"] = alt
    return await _call("upload_media", client, **f)


async def upload_media_path(path, *, mime: str = "", alt: str = "",
                            client: httpx.AsyncClient | None = None
                            ) -> dict:
    """Local archive file -> upload_media. Sniffs magic bytes like
    wp_client did (LINE saves unknown blobs as .bin, which WP rejects
    on extension) and fixes the filename ext to match."""
    p = Path(path)
    sniffed, ext = sniff_media(str(p))
    mime = mime or sniffed
    name = p.name
    if ext and not name.lower().endswith(ext):
        name = os.path.splitext(name)[0] + ext
    return await upload_media(name, p.read_bytes(), mime=mime,
                              alt=alt, client=client)


# -- Pages (the /chat/ tree — webchat widget hosting) ----------------------


async def find_page(slug: str, parent: int | None = None,
                    client: httpx.AsyncClient | None = None
                    ) -> dict[str, Any] | None:
    """First page matching slug (+ optional parent) at any status —
    the wp_client.find_page contract over op=list."""
    res = await list_posts("pages", slug=slug, status="any",
                           parent=parent, per_page=5, client=client)
    if not res.get("ok"):
        return None
    rows = res.get("posts") or []
    if parent:
        rows = [r for r in rows
                if int(r.get("parent") or 0) == int(parent)]
    return rows[0] if rows else None


async def ensure_page(slug: str, title: str, content_html: str, *,
                      parent: int = 0, status: str = "private",
                      client: httpx.AsyncClient | None = None
                      ) -> dict[str, Any]:
    """Create a WP page or update the existing one with the same slug.

    Pages (not posts) carry the /chat/ hierarchy — the webchat widget
    embeds live on private pages per member (card webchat-lane-boards).
    Same {ok,id,link,created} contract wp_client.ensure_page returned.
    """
    existing = await find_page(slug, parent or None, client=client)
    fields: dict[str, Any] = {
        "title": title, "content_html": content_html,
        "status": status, "slug": slug}
    if parent:
        fields["parent"] = parent
    if existing:
        res = await update("pages", id=int(existing["id"]),
                           client=client, **fields)
        created = False
    else:
        res = await create("pages", client=client, **fields)
        created = True
    if not res.get("ok"):
        return {"ok": False,
                "error": f"page {'update' if existing else 'create'} "
                         f"failed: {res.get('error')}"}
    return {"ok": True, "id": res.get("id"),
            "link": https(res.get("link") or ""),
            "created": created and res.get("action") == "created"}
