"""Client for the doc-archive service (stacks/idc01/doc-archive) + MDDB
`documents` index — the Ada side of the unified document memory.

Search hits MDDB directly (same collection Devin reads via the mddb MCP
server). get/archive/print go through the service's REST API so the
dedup + Drive-write logic stays in one place.

Env:
  DOC_ARCHIVE_URL    default http://idc03.taila0626a.ts.net:11025
  DOC_ARCHIVE_API_KEY required for get/archive/print (X-API-Key)
  MDDB_BASE          default http://idc03.taila0626a.ts.net:11023
  DOC_PRINT_SSH      default tony-dell  (host with the CUPS queue)
  DOC_PRINT_QUEUE    default HP_DeskJet_2700
"""
import asyncio
import base64
import http.client
import io
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Optional

logger = logging.getLogger(__name__)

DOC_ARCHIVE_URL = os.environ.get(
    "DOC_ARCHIVE_URL", "http://idc03.taila0626a.ts.net:11025").rstrip("/")
DOC_ARCHIVE_API_KEY = os.environ.get("DOC_ARCHIVE_API_KEY", "")
MDDB_BASE = os.environ.get("MDDB_BASE", "http://idc03.taila0626a.ts.net:11023").rstrip("/")
MDDB_COLLECTION = os.environ.get("MDDB_DOC_COLLECTION", "documents")
DOC_PRINT_SSH = os.environ.get("DOC_PRINT_SSH", "tony-dell")
DOC_PRINT_QUEUE = os.environ.get("DOC_PRINT_QUEUE", "HP_DeskJet_2700")


# ---------------------------------------------------------------- REST helpers

# Transient-failure retry (card fix-data-size-and-connection-errors): a
# single refused/reset/timed-out connection to the doc-archive service or
# an upstream Drive 502/503/504 used to fail the whole tool call and trip
# the session storm breaker — the model then narrated an outage that a
# sub-second retry would have absorbed. Retried: transport-level errors
# (the request provably never completed — URLError/TimeoutError/socket/
# http.client errors; HTTPError is a URLError subclass and is excluded)
# plus 502/503/504, which the service emits when its own upstream Drive
# call failed. HTTPError 4xx/other 5xx and semantic errors raise
# immediately — they fail identically on retry.
_RETRY_ATTEMPTS = int(os.environ.get("DOC_ARCHIVE_RETRY_ATTEMPTS", "3"))
_RETRY_BACKOFF_S = (0.4, 1.2)
_RETRYABLE_STATUS = frozenset({502, 503, 504})


def _transient_http(exc: urllib.error.HTTPError) -> bool:
    return exc.code in _RETRYABLE_STATUS


def urlopen_retry(req: urllib.request.Request,
                   timeout: float) -> Any:
    """urlopen with bounded retry on transient transport/5xx failures."""
    last: Exception | None = None
    for attempt in range(max(1, _RETRY_ATTEMPTS)):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            last = exc
            if not _transient_http(exc) or attempt + 1 >= _RETRY_ATTEMPTS:
                raise
        except (urllib.error.URLError, TimeoutError, socket.timeout,
                ConnectionError, http.client.HTTPException, OSError) as exc:
            last = exc
            if attempt + 1 >= _RETRY_ATTEMPTS:
                raise
        if attempt + 1 < _RETRY_ATTEMPTS:
            time.sleep(_RETRY_BACKOFF_S[
                min(attempt, len(_RETRY_BACKOFF_S) - 1)])
    raise last if last is not None else RuntimeError("unreachable")


def _post(url: str, payload: dict, timeout: float = 20.0,
          headers: dict | None = None) -> Any:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST")
    return json.loads(urlopen_retry(req, timeout).read())


def _get(url: str, timeout: float = 30.0,
         headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers=headers or {})
    return urlopen_retry(req, timeout).read()


def _api_headers() -> dict:
    return {"X-API-Key": DOC_ARCHIVE_API_KEY}


# ---------------------------------------------------------------- search (MDDB)

async def doc_search(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Semantic-ish search over the documents collection. Returns compact
    [{slug, doc_type, drive_path, summary, page_names}] for the model."""
    def _run() -> list[dict[str, Any]]:
        docs = _post(f"{MDDB_BASE}/v1/search", {
            "collection": MDDB_COLLECTION, "query": query,
            "limit": max(1, min(int(limit), 20)), "offset": 0})
        out = []
        for d in docs or []:
            meta = d.get("meta") or {}

            def first(name: str) -> str:
                v = meta.get(name) or []
                return str(v[0]) if v else ""
            content = str(d.get("contentMd") or "")
            summary = " ".join(
                ln for ln in content.splitlines()
                if ln.startswith("- identifiers") or ln.startswith("- type")
            ) or content.splitlines()[0] if content else ""
            out.append({
                "slug": d.get("key"),
                "doc_type": first("doc_type"),
                "drive_path": first("drive_path"),
                "archived_at": first("archived_at"),
                "page_names": meta.get("page_names") or [],
                "summary": summary[:400],
            })
        return out
    return await asyncio.to_thread(_run)


# ---------------------------------------------------------------- service REST

async def doc_get(slug: str) -> dict[str, Any]:
    """Manifest + index doc for one archived set (404 -> RuntimeError)."""
    def _run() -> dict[str, Any]:
        try:
            raw = _get(f"{DOC_ARCHIVE_URL}/v1/archive/{slug}",
                       headers=_api_headers())
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise RuntimeError(f"no archive named '{slug}'") from exc
            raise
        return json.loads(raw)
    return await asyncio.to_thread(_run)


async def doc_page_bytes(slug: str, page: int) -> bytes:
    def _run() -> bytes:
        return _get(f"{DOC_ARCHIVE_URL}/v1/archive/{slug}/page/{page}",
                    timeout=60.0, headers=_api_headers())
    return await asyncio.to_thread(_run)


async def doc_archive(slug: str, doc_type: str,
                      pages: list[tuple[str, bytes]]) -> dict[str, Any]:
    """POST /v1/archive — pages as [(filename, bytes)]. Dedup is the
    service's job; 409 slug collision raises RuntimeError."""
    payload = {
        "slug": slug,
        "doc_type": doc_type or "document",
        "files": [{"name": n, "data_b64": base64.b64encode(b).decode()}
                  for n, b in pages],
    }
    def _run() -> dict[str, Any]:
        try:
            return _post(f"{DOC_ARCHIVE_URL}/v1/archive", payload,
                         timeout=120.0, headers=_api_headers())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:300]
            if exc.code == 409:
                raise RuntimeError(
                    f"archive '{slug}' already exists (pick a new slug)") from exc
            raise RuntimeError(f"archive service error {exc.code}: {body}") from exc
    return await asyncio.to_thread(_run)


# ---------------------------------------------------------------- print

def _pagespec(manifest_pages: int, spec: str | None) -> list[int]:
    """'all'|None -> every page; '1-3'; '2,4' -> 1-based indices."""
    if not spec or spec == "all":
        return list(range(1, manifest_pages + 1))
    out: list[int] = []
    for part in str(spec).split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return [p for p in out if 1 <= p <= manifest_pages]


async def doc_print_pdf(slug: str, pages: str | None = None,
                        true_size_mm: Optional[tuple[float, float]] = None,
                        binarize: bool | None = None) -> dict[str, Any]:
    """Fetch archived pages -> enhance_for_print -> A4 PDF -> lp via ssh.
    Returns {pages, queue, job_note} — the print is fire-and-forget; CUPS
    errors surface only in the ssh stderr."""
    from PIL import Image
    from backend.document_check import (
        trim_border, enhance_for_print, render_a4, DPI)

    info = await doc_get(slug)
    names = ((info.get("mddb") or {}).get("meta") or {}).get("page_names") or []
    n_pages = len(names) or len(info.get("manifest", {}).get("pages") or [])
    if not n_pages:
        raise RuntimeError(f"archive '{slug}' has no pages")
    wanted = _pagespec(n_pages, pages)
    if not wanted:
        raise RuntimeError(f"no pages match '{pages}'")

    sheets = []
    for n in wanted:
        blob = await doc_page_bytes(slug, n)
        im = Image.open(io.BytesIO(blob))
        enh = enhance_for_print(trim_border(im), binarize=binarize)
        canvas, _ = render_a4(enh, true_size_mm)
        sheets.append(canvas)

    buf = io.BytesIO()
    sheets[0].save(buf, "PDF", resolution=DPI, save_all=True,
                   append_images=sheets[1:])
    pdf = buf.getvalue()

    lp_args = ["lp", "-d", DOC_PRINT_QUEUE, "-o", "media=a4"]
    if not true_size_mm:
        lp_args += ["-o", "fit-to-page"]
    proc = await asyncio.create_subprocess_exec(
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
        DOC_PRINT_SSH, " ".join(lp_args),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(pdf), timeout=90)
    if proc.returncode != 0:
        raise RuntimeError(
            f"print submit failed (rc={proc.returncode}): "
            f"{err.decode(errors='replace')[:300]}")
    return {"pages": wanted, "queue": DOC_PRINT_QUEUE,
            "lp": out.decode(errors="replace").strip()[:200]}


def configured() -> bool:
    return bool(DOC_ARCHIVE_API_KEY)


# ---------------------------------------------------------------- Google Drive
# Browse/read/edit any file on the operator's Drive (not just the
# ada-documents archive tree) via the doc-archive service's /v1/drive/*
# endpoints — same X-API-Key auth.

async def drive_search(query: str, mime: str | None = None,
                       limit: int = 10) -> list[dict[str, Any]]:
    """files.list — name/fullText match + optional mime filter."""
    import urllib.parse
    qs = urllib.parse.urlencode(
        {"q": query, "limit": max(1, min(int(limit), 25)),
         **({"mime": mime} if mime else {})})
    def _run() -> list[dict[str, Any]]:
        return json.loads(_get(f"{DOC_ARCHIVE_URL}/v1/drive/search?{qs}",
                               headers=_api_headers())).get("files", [])
    return await asyncio.to_thread(_run)


def _window_text(out: dict[str, Any], offset: int,
                 max_chars: int) -> dict[str, Any]:
    """Slice out['text'] to [offset, offset+max_chars) and stamp paging
    markers. max_chars<=0 returns the whole text with markers still set
    so the caller knows the true size. Non-text payloads pass through."""
    text = out.get("text")
    if not isinstance(text, str):
        return out
    total = len(text)
    start = max(0, int(offset or 0))
    end = (min(total, start + int(max_chars))
           if max_chars and int(max_chars) > 0 else total)
    window = text[start:end]
    out["text"] = window
    out["text_total_chars"] = total
    out["text_offset"] = start
    out["text_returned_chars"] = len(window)
    out["text_truncated"] = end < total or start > 0
    return out


async def drive_get(file_id: str, offset: int = 0,
                    max_chars: int = 0) -> dict[str, Any]:
    """File metadata + inline text (text/google-docs) or media_url
    (binary) — see the service's /v1/drive/file/{id}.

    offset/max_chars window the inline `text` so an oversized file pages
    instead of dead-ending on the result cap. Files the service marks
    too_large (text over its byte cap, no inline text) are fetched whole
    through the minted media endpoint and windowed here — same
    established endpoints, no new paths."""
    def _run() -> dict[str, Any]:
        try:
            return json.loads(_get(
                f"{DOC_ARCHIVE_URL}/v1/drive/file/{file_id}",
                headers=_api_headers()))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"drive get failed: HTTP {exc.code} "
                f"{exc.read().decode(errors='replace')[:200]}") from exc
    out = await asyncio.to_thread(_run)
    if isinstance(out.get("text"), str):
        return _window_text(out, offset, max_chars)
    if out.get("too_large") and (offset or max_chars):
        blob = await _drive_media_bytes(file_id)
        text = blob.decode("utf-8", errors="replace")
        out = dict(out)
        out.pop("too_large", None)
        out["text"] = text
        out["exported_as"] = out.get("exported_as") or "media-bytes"
        return _window_text(out, offset, max_chars)
    return out


async def _drive_media_bytes(file_id: str) -> bytes:
    """Full file bytes via the minted media URL (token auth, no headers)."""
    def _run() -> bytes:
        tok = _post(f"{DOC_ARCHIVE_URL}/v1/drive/media-token",
                    {"file_id": file_id}, headers=_api_headers())
        return _get(DOC_ARCHIVE_URL + tok["url"], timeout=120.0)
    return await asyncio.to_thread(_run)


async def drive_update(file_id: str, content: str,
                       mime: str = "text/plain") -> dict[str, Any]:
    """Replace a regular file's content (media PATCH)."""
    def _run() -> dict[str, Any]:
        try:
            return _put(f"{DOC_ARCHIVE_URL}/v1/drive/file/{file_id}",
                        {"content": content, "mime": mime},
                        timeout=60.0, headers=_api_headers())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"drive update failed: HTTP {exc.code} "
                f"{exc.read().decode(errors='replace')[:200]}") from exc
    return await asyncio.to_thread(_run)


def _put(url: str, payload: dict, timeout: float = 30.0,
         headers: dict | None = None) -> Any:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="PUT")
    return json.loads(urlopen_retry(req, timeout).read())


async def drive_media_url(file_id: str) -> str:
    """Minted fetch URL (15 min TTL) a vcast display can load without
    headers — returns the absolute http://.../v1/drive/media/...?t= URL."""
    def _run() -> str:
        out = _post(f"{DOC_ARCHIVE_URL}/v1/drive/media-token",
                    {"file_id": file_id}, headers=_api_headers())
        return DOC_ARCHIVE_URL + out["url"]
    return await asyncio.to_thread(_run)


# ---------------------------------------------------------------- Photos Picker

class PhotosNotConfiguredError(RuntimeError):
    """The doc-archive service answered 501 — Google Photos auth
    (GPHOTO_REFRESH_TOKEN) is missing there."""


def _photos_unconfigured() -> "PhotosNotConfiguredError":
    return PhotosNotConfiguredError(
        "photo sending is not configured — Google Photos auth is "
        "missing on the doc-archive service (run gphoto-auth.py there "
        "and set GPHOTO_REFRESH_TOKEN)")


async def photos_picker_create() -> dict[str, Any]:
    """Create a Picker session → {session_id, picker_uri, expire_time}.
    501 from the service → not configured (run gphoto-auth.py)."""
    def _run() -> dict[str, Any]:
        try:
            return _post(f"{DOC_ARCHIVE_URL}/v1/photos/picker", {},
                         headers=_api_headers())
        except urllib.error.HTTPError as exc:
            if exc.code == 501:
                raise _photos_unconfigured() from exc
            raise RuntimeError(
                f"photos picker failed: HTTP {exc.code} "
                f"{exc.read().decode(errors='replace')[:200]}") from exc
    return await asyncio.to_thread(_run)


async def photos_picker_poll(session_id: str) -> dict[str, Any]:
    """Poll → {picked, items[{id,type,baseUrl,mimeType,filename}]}."""
    def _run() -> dict[str, Any]:
        try:
            return json.loads(_get(
                f"{DOC_ARCHIVE_URL}/v1/photos/picker/{session_id}",
                headers=_api_headers()))
        except urllib.error.HTTPError as exc:
            if exc.code == 501:
                raise _photos_unconfigured() from exc
            if exc.code == 404:
                raise RuntimeError(
                    f"unknown or expired photos picker session "
                    f"'{session_id}' — start a new picker") from exc
            raise RuntimeError(
                f"photos poll failed: HTTP {exc.code} "
                f"{exc.read().decode(errors='replace')[:200]}") from exc
    return await asyncio.to_thread(_run)
