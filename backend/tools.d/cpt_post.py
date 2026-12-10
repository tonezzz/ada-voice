"""cpt_post — absorbed into `wp` action='record'
(tools.d/wp.py, card ada-tool-consolidation-merge-overlapping-615ba9).
This module stays as the implementation seat — it is NOT manifest-
declared; the wp tool dispatches here and the cpt_post name lives on as
a tool_runner._ALIASES row. Original docstring:

save a structured record to the right boards WordPress
custom post type instead of a free-form wp_post.

LINE "save this" asks classify to a record kind (card
line-cpt-writer-router): a receipt photo -> expense, "save this contact"
-> contact, "remind us ..." -> reminder, "asset: CR-V" -> asset. LINE
photos arrive as real image turns, so the model reads the receipt in the
turn and passes the extracted fields — this tool composes the standard
title, writes the CPT post + its registered meta, and uploads the
archived photo as featured_media.

The CPTs' post_tag taxonomy is NOT registered (chaba-boards plugin), so
attribution rides the saved_by meta instead of wp_post's person tag —
and the door call must NOT pass person=/tags= (WP would 400 the
unregistered taxonomy).
contact/asset upsert by slug (re-saving the same contact updates it);
expense/reminder always create — each receipt/reminder is a new event.

The WP plumbing is backend/wp_door.py — every call goes through
board-api POST /wp; this host holds no wp-boards.env (card
nesttools-ada-voice-wp-door-rewire, SEC-2048).
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

import httpx

from backend import wp_door as wp

KINDS = ("expense", "contact", "reminder", "asset")

# Registered REST-writable meta per kind — mirrors the register_post_meta
# table in chaba-boards.php. saved_by landed in plugin v0.5.1; writes
# degrade on a meta 400 (saved_by first, then all meta) so <= v0.5.0
# deploys still record the save.
_KIND_META = {
    "expense":  {"amount", "currency", "vendor", "paid_by",
                 "receipt_date", "saved_by"},
    "contact":  {"phone", "line_id", "role", "saved_by"},
    "reminder": {"due_date", "assignee", "saved_by"},
    "asset":    {"model", "serial", "purchase_date", "warranty_until",
                 "vendor", "saved_by"},
}

# Entity kinds re-save over time — upsert by slug instead of stacking
# duplicates. expense/reminder are events: always a new record.
_UPSERT_KINDS = {"contact", "asset"}

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _title(kind: str, name: str, meta: dict[str, str]) -> str:
    """title_standard from ssot.wp-boards.yml — machine content carries a
    '<Kind> — <name>' prefix so mixed feeds stay self-describing."""
    if kind == "expense":
        vendor = meta.get("vendor") or name or "receipt"
        date = meta.get("receipt_date") or ""
        return f"Expense — {vendor} {date}".rstrip()
    label = {"contact": "Contact", "reminder": "Reminder",
             "asset": "Asset"}[kind]
    return f"{label} — {name}"


def _slug(kind: str, name: str) -> str:
    """Deterministic slug for upsert lookups. Thai-only names slugify to
    nothing (WP strips non-ascii), so fall back to a short hash — the
    same contact name must land on the same record."""
    s = _SLUG_RE.sub("-", name.lower()).strip("-")
    if not s:
        s = hashlib.md5(name.encode()).hexdigest()[:8]
    return f"{kind}-{s}"[:60].rstrip("-")


def _person(runner: Any, arg: str) -> str:
    """Save attribution: explicit person= -> the lane's own member
    (ADA_INSTANCE_ID — kk's lane saves as kk) -> the caller identity
    (person.kk / user-kk normalize to kk). Empty when nothing maps to a
    known member — the record is still valid without it."""
    if arg in wp.PEOPLE:
        return arg
    inst = getattr(runner, "instance", "") or ""
    if inst in wp.PEOPLE:
        return inst
    if inst.endswith("-dev") and inst[:-4] in wp.PEOPLE:
        return inst[:-4]
    ident = ""
    try:
        ident = str(runner._memory_identity() or "")
    except Exception:
        pass
    ident = ident.removeprefix("person.").removeprefix("user-").lower()
    return ident if ident in wp.PEOPLE else ""


def _collect_meta(kind: str, person: str,
                  args: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """Args -> registered meta for the kind; drops keys the kind doesn't
    own and reports them so the reply can say what wasn't stored."""
    meta: dict[str, str] = {}
    dropped: list[str] = []
    for k, v in args.items():
        if k in ("kind", "person", "title", "name", "content", "status",
                 "media_url", "slug", "confirmed", "confirm_token"):
            continue
        v = str(v).strip()
        if not v:
            continue
        if k in _KIND_META[kind]:
            meta[k] = v
        else:
            dropped.append(k)
    if person and "saved_by" in _KIND_META[kind] and "saved_by" not in meta:
        meta["saved_by"] = person
    return meta, dropped


async def _find_by_slug(client: httpx.AsyncClient,
                        kind: str, slug: str) -> int | None:
    res = await wp.list_posts(kind, slug=slug, status="any",
                              per_page=1, client=client)
    rows = res.get("posts") if res.get("ok") else None
    if isinstance(rows, list) and rows:
        return rows[0].get("id")
    return None


async def _create(client: httpx.AsyncClient,
                  kind: str, title: str, body: str, slug: str,
                  status: str, media_id: int | None,
                  meta: dict[str, str]) -> dict[str, Any]:
    """Create, degrading meta on a 400 rather than losing the record.

    saved_by needs chaba-boards >= 0.5.1 — on a rest_invalid_meta the
    first retry drops just saved_by (every other key is registered
    since 0.3.x); if meta STILL rejects, drop it entirely. A version-
    skewed plugin must never eat the whole save."""
    for attempt, m in enumerate((meta,
                                {k: v for k, v in meta.items()
                                 if k != "saved_by"},
                                {})):
        if attempt and not m and attempt == 1:
            continue  # meta minus saved_by is empty — jump to no-meta
        res = await wp.create(kind, title=title, content_html=body,
                              slug=slug, status=status,
                              featured_media=media_id,
                              meta=m or None, client=client)
        if res.get("ok"):
            res["meta_written"] = sorted(m)
            if attempt:
                res["meta_note"] = (
                    "saved_by skipped — live plugin <0.5.1" if attempt == 1
                    else "meta skipped — live plugin doesn't register "
                         "these keys yet")
            res["link"] = wp.https(res.get("link") or "")
            return res
        if not m or not re.search(r"meta", res.get("error") or "", re.I):
            return res
    return res


async def run(runner: Any, **args: Any) -> dict:
    kind = str(args.get("kind") or "").strip().lower()
    name = str(args.get("title") or args.get("name") or "").strip()
    content = str(args.get("content") or "").strip()
    status = str(args.get("status") or "private").strip().lower()
    media_url = str(args.get("media_url") or "").strip()
    person = _person(runner, str(args.get("person") or "").strip().lower())

    if kind not in KINDS:
        return {"ok": False,
                "error": f"kind must be one of {list(KINDS)} — free-form "
                         "posts go to wp_post"}
    if not name and kind != "expense":
        return {"ok": False, "error": f"title required for kind={kind}"}
    if status not in ("private", "publish", "draft"):
        return {"ok": False,
                "error": "status must be private|publish|draft"}
    meta, dropped = _collect_meta(kind, person, args)
    if kind == "expense" and "currency" not in meta:
        meta["currency"] = "THB"

    if not wp.configured():
        return {"ok": False,
                "error": "board-api /wp door unreachable — BOARD_API "
                         "unset and no default resolved"}

    title = _title(kind, name, meta)
    slug = str(args.get("slug") or "").strip().lower() or _slug(kind, name or title)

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

            existing = (await _find_by_slug(client, kind, slug)
                        if kind in _UPSERT_KINDS else None)
            if existing:
                fields: dict[str, Any] = {"title": title,
                                          "content_html": body,
                                          "status": status}
                if media_id:
                    fields["featured_media"] = media_id
                meta_note, written = "", meta
                res = await wp.update(kind, id=existing, client=client,
                                      meta=meta, **fields)
                # Same degrade-on-meta-400 as _create: drop saved_by
                # first (registered only in plugin >=0.5.1), then all
                # meta — omitting meta leaves the stored keys alone.
                for m in ({k: v for k, v in meta.items()
                           if k != "saved_by"}, None):
                    if res.get("ok") or not meta or \
                            "meta" not in (res.get("error") or ""):
                        break
                    written = m or {}
                    kw = dict(fields)
                    if m:
                        kw["meta"] = m
                    res = await wp.update(kind, id=existing,
                                          client=client, **kw)
                    meta_note = (
                        "saved_by skipped — live plugin <0.5.1" if m
                        else "meta skipped — live plugin doesn't "
                             "register these keys yet")
                if not res.get("ok"):
                    return {"ok": False,
                            "error": f"{kind} update failed: "
                                     f"{res.get('error')}"}
                note = " ".join(x for x in (media_note.strip(), meta_note)
                                if x)
                if dropped:
                    note = (note + " " if note else "") + \
                           f"ignored fields: {dropped}"
                return {"ok": True, "id": existing,
                        "url": wp.https(res.get("link") or ""),
                        "kind": kind, "title": title, "status": status,
                        "updated": True, "meta_written": sorted(written),
                        "media_url": media_src or None,
                        "note": note or None}

            res = await _create(client, kind, title, body, slug,
                                status, media_id, meta)
            if not res.get("ok"):
                return res
            meta_note = res.pop("meta_note", None)
            note = " ".join(x for x in (media_note.strip(), meta_note)
                            if x) or None
            if dropped:
                note = (note or "") + f" ignored fields: {dropped}"
            return {"ok": True, "id": res.get("id"),
                    "url": res.get("link"), "kind": kind, "title": title,
                    "status": status, "created": True,
                    "meta_written": res.get("meta_written") or [],
                    "media_url": media_src or None,
                    "note": note or None}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


DECLARATION = {
    "name": "cpt_post",
    "description": (
        "Save a structured record on the boards WP site — receipt/"
        "expense photo -> expense, 'save this contact' -> contact, "
        "'remind us' -> reminder, 'asset: X' -> asset. Free-form 'post "
        "this' asks stay on wp_post. Returns the record URL."),
    "parameters": {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": list(KINDS),
                "description": "Record type — expense | contact | "
                               "reminder | asset.",
            },
            "title": {
                "type": "string",
                "description": "Name/subject — contact's name, reminder "
                               "text, asset name. Optional for expense "
                               "(vendor+date compose the title).",
            },
            "content": {
                "type": "string",
                "description": "Optional extra detail for the record "
                               "body (Thai ok).",
            },
            "person": {
                "type": "string",
                "description": "Member the record belongs to "
                               "(tony|kk|nhong) — saved_by meta. "
                               "Defaults to the lane's own member.",
            },
            "media_url": {
                "type": "string",
                "description": "Optional /relay-img/arch/... URL of a "
                               "photo just sent — receipt shot for "
                               "expense, photo/manual for asset.",
            },
            "status": {
                "type": "string",
                "enum": ["private", "publish", "draft"],
                "description": "Record visibility (default 'private' — "
                               "member login required; 'publish' is "
                               "public on the site).",
            },
            # Per-kind meta — pass only what the kind uses; fields for
            # other kinds are ignored (result lists them).
            "amount": {
                "type": "string",
                "description": "expense: amount paid, e.g. '320' or "
                               "'320.50'. Read it off the receipt.",
            },
            "currency": {
                "type": "string",
                "description": "expense: ISO code (default THB).",
            },
            "vendor": {
                "type": "string",
                "description": "expense/asset: shop or supplier name "
                               "from the receipt/manual.",
            },
            "paid_by": {
                "type": "string",
                "description": "expense: who paid (tony|kk|nhong) — "
                               "defaults to nobody; set when known.",
            },
            "receipt_date": {
                "type": "string",
                "description": "expense: date on the receipt "
                               "(YYYY-MM-DD preferred).",
            },
            "phone": {
                "type": "string",
                "description": "contact: phone number.",
            },
            "line_id": {
                "type": "string",
                "description": "contact: LINE id.",
            },
            "role": {
                "type": "string",
                "description": "contact: what they do — 'plumber', "
                               "'Honda service', 'insurance'.",
            },
            "due_date": {
                "type": "string",
                "description": "reminder: when it's due "
                               "(YYYY-MM-DD preferred, time ok).",
            },
            "assignee": {
                "type": "string",
                "description": "reminder: who it's for "
                               "(tony|kk|nhong).",
            },
            "model": {
                "type": "string",
                "description": "asset: model name/number, e.g. "
                               "'CR-V 2.0 EL'.",
            },
            "serial": {
                "type": "string",
                "description": "asset: serial number.",
            },
            "purchase_date": {
                "type": "string",
                "description": "asset: purchase date (YYYY-MM-DD).",
            },
            "warranty_until": {
                "type": "string",
                "description": "asset: warranty expiry (YYYY-MM-DD).",
            },
        },
        "required": ["kind"],
    },
}
