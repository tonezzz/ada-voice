"""Async-refine rerank for memory_search (card prod-rerank-async-wire).

memory_search returns the dense top-k immediately — the voice path never
waits on the cross-encoder. When ``ADA_RERANK_REFINE_ENABLED=1`` a
background task re-fetches a deep dense pool (``ADA_RERANK_DEPTH``,
default 30 — the bench showed shallow rerank buys ~nothing), reranks it
against the warm endpoint, and caches the refined top-k for
``ADA_RERANK_TTL_S`` seconds (default 900) keyed by normalized query +
searched bank set + memory identity + instance.

Swap mechanism: **cached-result swap** — a repeat ``memory_search`` for
the same key inside the TTL is served the refined ranking (marked
``reranked: true``). Chosen over follow-up turn injection because the
tool path is stateless per call, injection would need provider plumbing
plus unsolicited-speech risk, and the cache benefits every caller
(voice, REST, ada-ocb) with zero critical-path cost. See
``docs/kb/async-rerank-memory-search.md`` in the chaba repo.

Robustness: rerank timeout/error/deadline -> the dense result already
served stands; nothing is stored, nothing raises. In-flight jobs are
capped (``ADA_RERANK_MAX_INFLIGHT``, default 1 — the GPU is shared with
the llama pins) and queued jobs are capped (``ADA_RERANK_MAX_QUEUED``,
default 8); excess schedules are dropped, never blocked.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from typing import Any

import httpx

logger = logging.getLogger("tools")

# Per-bank fetch depth passed to memory_ops._bank_docs (which multiplies
# by 3 for the vector topK). Chosen so a single-bank search still yields
# a ~30-doc pool — the bench's depth floor (d10 only +0.04 nDCG).
_POOL_PER_BANK = 10


def _depth() -> int:
    try:
        return max(1, int(os.environ.get("ADA_RERANK_DEPTH", "30")))
    except ValueError:
        return 30


def _ttl_s() -> float:
    try:
        return max(0.0, float(os.environ.get("ADA_RERANK_TTL_S", "900")))
    except ValueError:
        return 900.0


def _timeout_s() -> float:
    try:
        return max(0.1, float(os.environ.get("ADA_RERANK_TIMEOUT_S", "35")))
    except ValueError:
        return 35.0


_MAX_BANKS = 16
_MAX_STORE = 128

_tasks: set[asyncio.Task] = set()
_inflight: set[str] = set()
_store: dict[str, dict[str, Any]] = {}
_sem: asyncio.Semaphore | None = None
_sem_loop: asyncio.AbstractEventLoop | None = None


def _enabled() -> bool:
    return (
        os.environ.get("ADA_RERANK_REFINE_ENABLED", "").strip().lower()
        in {"1", "true", "yes", "on"}
        and bool(os.environ.get("ADA_RERANK_URL", "").strip())
    )


def _max_inflight() -> int:
    try:
        return max(1, int(os.environ.get("ADA_RERANK_MAX_INFLIGHT", "1")))
    except ValueError:
        return 1


def _max_queued() -> int:
    try:
        return max(0, int(os.environ.get("ADA_RERANK_MAX_QUEUED", "8")))
    except ValueError:
        return 8


def _norm_query(query: str) -> str:
    return " ".join(str(query or "").lower().split())


def _cache_key(
    query: str,
    bank_names: list[str],
    person_entity: str | None,
    instance: str,
) -> str:
    """Identity-scoped key — a refined ranking for person.kk's banks must
    never serve person.tony's (and vice versa)."""
    raw = "\x1f".join([
        _norm_query(query),
        ",".join(sorted(bank_names)),
        str(person_entity or ""),
        str(instance or ""),
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _purge() -> None:
    now = time.monotonic()
    for key in [k for k, e in _store.items() if e["expires"] <= now]:
        _store.pop(key, None)
    while len(_store) > _MAX_STORE:
        oldest = min(_store, key=lambda k: _store[k]["expires"])
        _store.pop(oldest, None)


def lookup(
    query: str,
    bank_names: list[str],
    person_entity: str | None,
    instance: str,
    limit: int,
) -> dict[str, Any] | None:
    """Return a fresh refined entry for this exact key, else None."""
    if not _enabled() or not _norm_query(query):
        return None
    _purge()
    entry = _store.get(
        _cache_key(query, bank_names, person_entity, instance))
    if entry is None:
        return None
    hits = [dict(h) for h in entry["hits"][: int(limit)]]
    if not hits:
        return None
    return {
        "hits": hits,
        "used": entry.get("used") or [],
        "age_s": round(time.monotonic() - entry["stored_at"], 1),
    }


def schedule(
    mddb: Any,
    banks: list[Any],
    query: str,
    *,
    limit: int,
    include_inactive: bool,
    person_entity: str | None,
    instance: str,
) -> bool:
    """Queue a background refine for this search. Returns True when a job
    was scheduled; False on disabled/dedup/capacity — callers ignore the
    result either way (dense result already stands)."""
    if not _enabled() or not _norm_query(query) or not banks:
        return False
    global _sem, _sem_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    if _sem is None or _sem_loop is not loop:
        _sem = asyncio.Semaphore(_max_inflight())
        _sem_loop = loop
    bank_names = [b.name for b in banks[:_MAX_BANKS]]
    key = _cache_key(query, bank_names, person_entity, instance)
    if key in _inflight:
        return False
    _purge()
    existing = _store.get(key)
    if existing is not None and existing["expires"] > time.monotonic():
        return False
    queued = len(_tasks) + len(_inflight)
    if queued >= _max_queued():
        logger.info("rerank_refine status=dropped reason=queue_full")
        return False
    _inflight.add(key)
    task = loop.create_task(_run_safely(
        key=key, mddb=mddb, banks=list(banks[:_MAX_BANKS]),
        query=query, limit=int(limit),
        include_inactive=include_inactive, instance=instance,
    ))
    _tasks.add(task)
    task.add_done_callback(lambda t: (_tasks.discard(t), _inflight.discard(key)))
    return True


async def _run_safely(**kwargs: Any) -> None:
    try:
        await _run(**kwargs)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # refine errors must never affect memory_search
        logger.info(
            "rerank_refine status=error error_type=%s", type(exc).__name__)


async def _run(
    *,
    key: str,
    mddb: Any,
    banks: list[Any],
    query: str,
    limit: int,
    include_inactive: bool,
    instance: str,
) -> None:
    from backend import memory_ops

    started = time.perf_counter()
    # GPU is shared with the llama pins — serialize refine jobs.
    if _sem is None:
        return
    async with _sem:
        # Deep dense pool: per-bank fetch sized so the merged pool reaches
        # ~ADA_RERANK_DEPTH without a second fetch on the voice path.
        per_bank = max(3, min(_POOL_PER_BANK,
                              -(-_depth() // max(1, len(banks)))))
        eligible = [
            b for b in banks
            if not mddb.is_ops_routed(b.mddb_collection)
        ]
        if not eligible:
            logger.info("rerank_refine status=empty reason=no_vector_banks")
            return
        results = await asyncio.gather(
            *(memory_ops._bank_docs(
                mddb, b, query, per_bank, include_inactive)
              for b in eligible),
            return_exceptions=True,
        )
        pool: dict[tuple[str, str], dict[str, Any]] = {}
        for bank, res in zip(eligible, results):
            if isinstance(res, BaseException):
                continue
            docs, _degraded = res
            for doc in docs or []:
                doc_key = str(doc.get("key") or "")
                if not doc_key:
                    continue
                ident = (bank.name, doc_key)
                prev = pool.get(ident)
                if prev is None or float(doc.get("score") or 0) > float(
                        prev["doc"].get("score") or 0):
                    pool[ident] = {"bank": bank, "doc": doc}
        ranked = sorted(
            pool.values(),
            key=lambda item: (-float(item["doc"].get("score") or 0),
                              item["bank"].name,
                              str(item["doc"].get("key") or "")),
        )[:_depth()]
        if not ranked:
            logger.info("rerank_refine status=empty reason=no_pool")
            return

        survivors = []
        for item in ranked:
            bank = item["bank"]
            hit = memory_ops._doc_to_hit(
                bank, item["doc"], instance,
                include_inactive=include_inactive, with_bank=True)
            if hit is None:
                continue
            text = str(item["doc"].get("contentMd")
                       or item["doc"].get("content_md") or "")
            survivors.append({"hit": hit, "text": text,
                              "collection": bank.mddb_collection,
                              "doc": item["doc"]})
        if not survivors:
            logger.info("rerank_refine status=empty reason=no_hits")
            return

        rerank_url = os.environ["ADA_RERANK_URL"].rstrip("/")
        token = os.environ.get("ADA_RERANK_TOKEN", "").strip()
        headers = (
            {"Authorization": f"Bearer {token}"} if token else {})
        remaining = _timeout_s() - (time.perf_counter() - started)
        if remaining <= 0:
            logger.info("rerank_refine status=timeout phase=pre_rerank")
            return
        timeout = httpx.Timeout(max(0.1, remaining))
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{rerank_url}/rerank",
                json={
                    "query": query,
                    "docs": [{"id": str(i), "text": s["text"][:1200]}
                             for i, s in enumerate(survivors)],
                },
                headers=headers,
            )
            response.raise_for_status()
            scores = response.json().get("scores") or []
        if len(scores) != len(survivors):
            raise ValueError("reranker returned an unexpected score count")
        ordered = sorted(
            zip(survivors, (float(s) for s in scores)),
            key=lambda pair: pair[1],
            reverse=True,
        )

        top = ordered[: max(1, int(limit))]
        hits = []
        used: list[tuple[str, dict[str, Any]]] = []
        for _survivor, _score in top:
            hit = dict(_survivor["hit"])
            hit["rerank_score"] = round(_score, 4)
            hits.append(hit)
            doc = _survivor["doc"]
            used.append((_survivor["collection"], {
                "key": doc.get("key"),
                "meta": doc.get("meta") or {},
            }))
        now = time.monotonic()
        _store[key] = {
            "hits": hits,
            "used": used,
            "stored_at": now,
            "expires": now + _ttl_s(),
        }
        _purge()
        logger.info(
            "rerank_refine status=ok pool=%d served=%d total_ms=%d",
            len(survivors), len(hits),
            round((time.perf_counter() - started) * 1000))
