#!/usr/bin/env python3
"""Memory recall benchmark — end-to-end bank='all' retrieval eval.

Faithful sync port of backend/memory_ops.memory_search (bank='all',
person_entity=person.tony) for offline benchmarking: per-bank
/v1/vector-search fan-out, status/draft/empty-content filtering, archive
demote + writable tie-break merge. No rerank_refine/BGE shadow — those
are serving-path concerns; this measures the dense retrieval core that
every arm (quantization, dedup, embed-skip, threshold) flows through.

Metrics per case: rank of first expected hit -> recall@1/3/5/10, MRR,
routing accuracy (expected_bank present in top-k), expect_none
false-positive rate, per-bank latency.

Usage:
  python3 tests/bench/memory_recall_bench.py                 # all cases
  python3 tests/bench/memory_recall_bench.py --split holdout # held-out only
  python3 tests/bench/memory_recall_bench.py --json out.json --md report.md
  python3 tests/bench/memory_recall_bench.py --threshold 0.5 --limit 10
  python3 tests/bench/memory_recall_bench.py --vector-params '{"algorithm":"quantized"}'

Env: ADA_MEMORY_BANKS_FILE, ADA_MEMORY_MDDB_URL (leader), MDDB_OPS_URL,
MDDB_CMS_URL, MDDB_LOGS_URL, ADA_BANK_SEARCH_THRESHOLD.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

# ---- plane map (mirrors backend/mddb_planes.py) ----
MDDB = os.environ.get(
    "ADA_MEMORY_MDDB_URL", "http://100.102.134.91:11023/v1").rstrip("/")
MDDB_OPS = os.environ.get(
    "MDDB_OPS_URL", "http://100.123.163.11:11025/v1").rstrip("/")
MDDB_CMS = os.environ.get(
    "MDDB_CMS_URL", "http://100.102.134.91:11027/v1").rstrip("/")
MDDB_LOGS = os.environ.get(
    "MDDB_LOGS_URL", "http://100.102.134.91:11026/v1").rstrip("/")

OPS_PREFIXES = ("host-logs", "ada-ha-events-", "ada-ha-actions-",
                "ada-ha-snapshots-", "ada-ha-recall-summary-",
                "ada-ha-scenario-reports", "yomi-digest")
CMS_PREFIXES = ("ada-cms-", "chaba-", "kb-")
CMS_EXACT = {"documents", "infrastructure-ssot", "devin-kb", "ssot",
             "ada-tools", "ada-scenario", "ada-session-audit",
             "ada-tool-profile"}
LOGS_PREFIXES = ("host-logs", "device-telemetry")
LOGS_EXACT = {"ada-nest-heartbeats", "health-probe", "chaba-watchdog"}

INSTANCE = os.environ.get("ADA_INSTANCE_ID", "tony")
BENCH_IDENTITY = os.environ.get("ADA_BENCH_IDENTITY", "person.tony")
THRESHOLD = float(os.environ.get("ADA_BANK_SEARCH_THRESHOLD", "0.45"))
DRAFT_VISIBLE_BANKS = {
    s.strip() for s in os.environ.get(
        "ADA_DRAFT_VISIBLE_BANKS", "personal,general").split(",") if s.strip()}
DRAFT_MIN_SCORE = float(os.environ.get("ADA_DRAFT_MIN_SCORE", "0.55"))
DRAFT_MAX_AGE_DAYS = int(os.environ.get("ADA_DRAFT_MAX_AGE_DAYS", "7"))
DEGRADED_KB_MIN_SCORE = float(os.environ.get("ADA_DEGRADED_KB_MIN_SCORE", "0.5"))
OPS_LISTING_MIN_SCORE = float(os.environ.get("ADA_OPS_LISTING_MIN_SCORE", "0.15"))
DEMOTE_PREFIXES = tuple(
    p.strip() for p in os.environ.get(
        "ADA_MEMORY_DEMOTE_PREFIXES", "devin/").split(",") if p.strip())

BANKS_FILE = Path(os.environ.get(
    "ADA_MEMORY_BANKS_FILE", "~/.config/ada/memory-banks.json")).expanduser()
CASES_FILE = Path(__file__).with_name("memory_recall_cases.yml")

_KW_STOP = {
    "the", "a", "an", "is", "are", "was", "were", "do", "does", "did",
    "who", "what", "where", "when", "how", "why", "which", "tell", "me",
    "about", "in", "on", "at", "to", "of", "for", "and", "or", "this",
    "that", "you", "your", "we", "my", "it", "its", "be", "been", "know",
    "can", "could", "would", "should", "refer", "now", "any",
}

ERRORS: list[str] = []


def plane_for(coll: str) -> str:
    if coll in LOGS_EXACT or coll.startswith(LOGS_PREFIXES):
        return MDDB_LOGS
    if coll in CMS_EXACT or coll.startswith(CMS_PREFIXES):
        return MDDB_CMS
    if coll.startswith(OPS_PREFIXES):
        return MDDB_OPS
    return MDDB


def is_ops(coll: str) -> bool:
    return coll.startswith(OPS_PREFIXES)


def post(base: str, path: str, payload: dict, timeout: int = 30) -> dict | None:
    req = urllib.request.Request(
        f"{base}{path}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception as e:
        ERRORS.append(f"{base}{path} {payload.get('collection')}: {e}")
        return None


def meta_first(meta: dict, key: str):
    v = (meta or {}).get(key)
    if isinstance(v, list):
        return v[0] if v else None
    return v


def effective_status(doc: dict) -> str:
    meta = doc.get("meta") or {}
    status = meta_first(meta, "status") or "active"
    if status == "active":
        vu = meta_first(meta, "valid_until")
        if vu and vu < datetime.now(timezone.utc).date().isoformat():
            return "expired"
    return status


def draft_bank_allowed(bank: dict) -> bool:
    if bank["name"] in DRAFT_VISIBLE_BANKS:
        return True
    return bank.get("scope") == "person" and "personal" in DRAFT_VISIBLE_BANKS


def draft_visible(bank: dict, doc: dict) -> bool:
    if not draft_bank_allowed(bank):
        return False
    meta = doc.get("meta") or {}
    if meta_first(meta, "scope") != INSTANCE:
        return False
    score = doc.get("score")
    if score is not None and float(score) < DRAFT_MIN_SCORE:
        return False
    try:
        created = datetime.fromisoformat(str(meta_first(meta, "valid_from") or ""))
    except ValueError:
        return False
    age = datetime.now(timezone.utc).date() - created.date()
    return 0 <= age.days <= DRAFT_MAX_AGE_DAYS


def doc_to_hit(bank: dict, doc: dict, with_bank: bool = True) -> dict | None:
    """Mirror of memory_ops._doc_to_hit for the recall path."""
    status = effective_status(doc)
    is_draft = False
    if bank.get("status_outcome"):
        pass
    elif status != "active":
        if status == "draft" and draft_visible(bank, doc):
            is_draft = True
        else:
            return None
    meta = doc.get("meta") or {}
    content = doc.get("contentMd") or doc.get("content_md") or ""
    if not str(content).strip():
        return None
    hit = {
        "key": doc.get("key"),
        "status": status,
        "score": doc.get("score"),
        "content": content,
        "kind": meta_first(meta, "kind"),
        "subject": meta_first(meta, "subject"),
        "attribute": meta_first(meta, "attribute"),
        "last_verified": meta_first(meta, "last_verified"),
        "valid_until": meta_first(meta, "valid_until"),
    }
    abstract = meta_first(meta, "abstract")
    if abstract:
        hit["abstract"] = str(abstract)
    if str(hit.get("kind") or "") == "digest" or str(
            doc.get("key") or "").startswith("digest-"):
        hit["digest"] = True
        hit["digest_of"] = meta_first(meta, "digest_of") or bank["name"]
    if with_bank:
        hit["bank"] = bank["name"]
    if is_draft:
        hit["draft"] = True
        hit["unverified"] = True
    else:
        try:
            conf = float(meta_first(meta, "confidence"))
        except (TypeError, ValueError):
            conf = None
        if conf is not None:
            hit["confidence"] = conf
            if conf < 0.4:
                hit["unverified"] = True
    return hit


def keyword_rank(docs: list[dict], q: str) -> list[dict]:
    tokens = [t for t in re.split(r"[^\wก-๙]+", q.lower())
              if len(t) >= 2 and t not in _KW_STOP]
    if not tokens:
        return docs
    for doc in docs:
        meta = doc.get("meta") or {}
        hay = " ".join(filter(None, [
            str(doc.get("key") or ""),
            str(doc.get("contentMd") or doc.get("content_md") or ""),
            str(meta_first(meta, "subject") or ""),
            str(meta_first(meta, "attribute") or ""),
        ])).lower()
        hits = sum(1 for t in tokens if t in hay)
        doc["score"] = hits / len(tokens) if hits else 0.0
    docs.sort(key=lambda d: d.get("score") or 0.0, reverse=True)
    return [d for d in docs if (d.get("score") or 0.0) > 0]


def bank_docs(bank: dict, q: str, limit: int,
              vector_params: dict | None = None) -> tuple[list[dict], bool]:
    """Mirror of memory_ops._bank_docs for a real query."""
    coll = bank["collection"]
    base = plane_for(coll)
    filter_meta = None
    if bank["writable"]:
        statuses = ["active", "draft"] if draft_bank_allowed(bank) else ["active"]
        filter_meta = {"status": statuses}
    if not is_ops(coll):
        payload = {"collection": coll, "query": q,
                   "topK": int(limit) * 3, "includeContent": True,
                   "threshold": THRESHOLD}
        if filter_meta:
            payload["filterMeta"] = filter_meta
        if vector_params:
            payload.update(vector_params)
        resp = post(base, "/vector-search", payload)
        if resp is not None:
            results = resp.get("results") or []
            return [{**(it.get("document") or {}),
                     "score": it.get("score")} for it in results], False
        # vector path failed -> degraded listing (mirror _bank_docs)
    # ops-routed or vector failure: meta listing + keyword rank
    days = [(datetime.now(timezone.utc).date() - timedelta(days=i)).isoformat()
            for i in range(7)]
    listing_filter = dict(filter_meta or {})
    if is_ops(coll):
        listing_filter["last_verified"] = days
    resp = post(base, "/search",
                {"collection": coll, "limit": max(int(limit) * 10, 50),
                 "filterMeta": listing_filter or None})
    listed = resp if isinstance(resp, list) else []
    ranked = keyword_rank(listed, q)
    if not bank["writable"]:
        min_score = OPS_LISTING_MIN_SCORE if is_ops(coll) else DEGRADED_KB_MIN_SCORE
        ranked = [d for d in ranked if (d.get("score") or 0.0) >= min_score]
    return ranked[: int(limit) * 3], True


def load_banks() -> dict[str, dict]:
    """Banks visible to the bench identity (person.tony -> full policy)."""
    data = json.loads(BANKS_FILE.read_text())
    banks_spec = data.get("banks") or data
    policies = data.get("person_policies") or {}
    policy = policies.get(BENCH_IDENTITY) or {}
    allow = set(policy.get("allow") or [])
    deny = set(policy.get("deny") or [])
    full = bool(policy.get("full"))
    out = {}
    for name, spec in banks_spec.items():
        instances = spec.get("instances") or []
        if INSTANCE not in instances:
            continue
        if not full:
            if allow and name not in allow:
                continue
            if name in deny:
                continue
        coll = str(spec.get("mddb_collection") or "").replace(
            "{instance}", INSTANCE)
        out[name] = {
            "name": name,
            "collection": coll,
            "writable": bool(spec.get("writable")),
            "scope": spec.get("scope") or "shared",
            "status_outcome": bool(spec.get("status_outcome")),
        }
    return out


_RRF_K = 60


def bank_docs_fts(bank: dict, q: str, limit: int) -> tuple[list[dict], bool]:
    """FTS leg mirror: /v1/fts bm25f with meta-field weights, same
    status filterMeta as the vector path. Ops collections have no FTS
    guarantee on the ops plane — they keep the degraded listing path."""
    coll = bank["collection"]
    base = plane_for(coll)
    filter_meta = None
    if bank["writable"]:
        statuses = ["active", "draft"] if draft_bank_allowed(bank) else ["active"]
        filter_meta = {"status": statuses}
    if is_ops(coll):
        return bank_docs(bank, q, limit)[0], True
    payload = {"collection": coll, "query": q,
               "limit": int(limit) * 3, "algorithm": "bm25f",
               "fieldWeights": {"content": 1.0, "meta.subject": 3.0,
                                "meta.title": 3.0, "meta.kind": 1.5},
               "highlight": False}
    if filter_meta:
        payload["filterMeta"] = filter_meta
    resp = post(base, "/fts", payload)
    if resp is None:
        return [], True
    results = resp.get("results") or []
    return [{**(it.get("document") or {}), "score": it.get("score")}
            for it in results], False


def _rrf_merge(lists: list[list[dict]]) -> list[dict]:
    """Reciprocal-rank fusion over ranked doc lists; mutates doc['score']."""
    fused: dict[str, dict] = {}
    for docs in lists:
        for rank, doc in enumerate(docs, 1):
            key = str(doc.get("key") or id(doc))
            cur = fused.get(key)
            if cur is None:
                cur = dict(doc)
                cur["_rrf"] = 0.0
                fused[key] = cur
            cur["_rrf"] += 1.0 / (_RRF_K + rank)
    out = list(fused.values())
    for d in out:
        d["score"] = d.pop("_rrf")
    out.sort(key=lambda d: d["score"], reverse=True)
    return out


def search_all(banks: dict[str, dict], q: str, limit: int,
               vector_params: dict | None = None,
               arm: str = "vector") -> tuple[list[dict], dict, bool]:
    """bank='all' fan-out + merge. Returns (hits, per_bank_ms, degraded).

    Banks are queried concurrently (mirrors asyncio.gather in
    memory_search); per-bank wall times still recorded individually."""
    items = list(banks.items())

    def fetch(kv):
        name, b = kv
        t0 = time.perf_counter()
        if arm == "fts":
            docs, deg = bank_docs_fts(b, q, limit)
            if not is_ops(b["collection"]):
                docs = _rrf_merge([docs])
        elif arm == "hybrid":
            vdocs, vdeg = bank_docs(b, q, limit, vector_params)
            fdocs, fdeg = bank_docs_fts(b, q, limit)
            deg = vdeg or fdeg
            if is_ops(b["collection"]):
                docs = vdocs
            else:
                docs = _rrf_merge([vdocs, fdocs])
        else:
            docs, deg = bank_docs(b, q, limit, vector_params)
        return name, b, docs, deg, round((time.perf_counter() - t0) * 1000)

    def fetch_fts(kv):
        name, b = kv
        t0 = time.perf_counter()
        docs, deg = bank_docs_fts(b, q, limit)
        return name, b, docs, deg, round((time.perf_counter() - t0) * 1000)

    def fetch_vec(kv):
        name, b = kv
        t0 = time.perf_counter()
        docs, deg = bank_docs(b, q, limit, vector_params)
        return name, b, docs, deg, round((time.perf_counter() - t0) * 1000)

    hits, degraded, per_bank_ms = [], False, {}

    if arm == "fts-first":
        # Phase 1: FTS fan-out only. If the best raw bm25f score clears
        # FTS_FIRST_THR the vector leg is skipped entirely (the latency
        # win); otherwise phase 2 runs vector and RRF-fuses like hybrid.
        thr = float(os.environ.get("ADA_FTS_FIRST_THR", "5.0"))
        with ThreadPoolExecutor(max_workers=12) as ex:
            phase1 = list(ex.map(fetch_fts, items))
        max_raw = max(
            (float(d.get("score") or 0)
             for _n, _b, docs, _d, _m in phase1 for d in docs),
            default=0.0)
        confident = max_raw >= thr
        per_bank = {n: (b, docs, deg, ms)
                    for n, b, docs, deg, ms in phase1}
        if not confident:
            with ThreadPoolExecutor(max_workers=12) as ex:
                phase2 = list(ex.map(fetch_vec, items))
            vmap = {n: (docs, deg, ms) for n, _b, docs, deg, ms in phase2}
            for n, (b, fdocs, fdeg, fms) in per_bank.items():
                vdocs, vdeg, vms = vmap[n]
                deg = fdeg or vdeg
                ms = fms + vms
                docs = vdocs if is_ops(b["collection"]) else _rrf_merge(
                    [vdocs, fdocs])
                per_bank[n] = (b, docs, deg, ms)
        else:
            for n, (b, fdocs, fdeg, fms) in per_bank.items():
                docs = (fdocs if is_ops(b["collection"])
                        else _rrf_merge([fdocs]))
                per_bank[n] = (b, docs, fdeg, fms)
        for name, (b, docs, deg, ms) in per_bank.items():
            per_bank_ms[name] = ms
            degraded = degraded or deg
            for doc in docs:
                if not b["writable"]:
                    st = effective_status(doc)
                    if st != "active":
                        continue
                hit = doc_to_hit(b, doc)
                if hit is not None:
                    hits.append(hit)
        # skip the generic path below
        return _finish(hits, banks, per_bank_ms, degraded, limit,
                       {"fts_first_confident": confident,
                        "fts_first_max_raw": round(max_raw, 3)})

    with ThreadPoolExecutor(max_workers=12) as ex:
        fetched = list(ex.map(fetch, items))
    for name, b, docs, deg, ms in fetched:
        per_bank_ms[name] = ms
        degraded = degraded or deg
        for doc in docs:
            # readonly banks: post-filter lifecycle status
            if not b["writable"]:
                st = effective_status(doc)
                if st != "active":
                    continue
            hit = doc_to_hit(b, doc)
            if hit is not None:
                hits.append(hit)
    return _finish(hits, banks, per_bank_ms, degraded, limit, {})


def _finish(hits, banks, per_bank_ms, degraded, limit, extra):
    writable_banks = {n for n, b in banks.items() if b["writable"]}
    for h in hits:
        key = str(h.get("key") or "")
        h["archive"] = any(key.startswith(p) for p in DEMOTE_PREFIXES)
    # Mirror of memory_ops/tool_runner digest-tier ordering boost
    # (MEM-3002): ordering only, raw score untouched.
    boost = float(os.environ.get("ADA_MEMORY_DIGEST_BOOST", "1.2"))
    hits.sort(key=lambda h: (not h.get("archive"),
                             float(h.get("score") or 0)
                             * (boost if h.get("digest") else 1.0),
                             h.get("bank") in writable_banks),
              reverse=True)
    return hits[: int(limit)], per_bank_ms, degraded, extra


def matched(hit: dict, case: dict) -> bool:
    exp = case.get("expect") or {}
    if exp.get("key") and hit.get("key") == exp["key"]:
        return True
    if exp.get("subject") and hit.get("subject") == exp["subject"]:
        return True
    if exp.get("text") and str(exp["text"]).lower() in str(
            hit.get("content") or "").lower():
        return True
    if exp.get("any"):
        return True
    return False


def first_rank(hits: list[dict], case: dict) -> int | None:
    for i, h in enumerate(hits, 1):
        if matched(h, case):
            return i
    return None


def run_cases(cases: list[dict], banks: dict[str, dict], limit: int,
              vector_params: dict | None, arm: str = "vector") -> dict:
    results = []
    lat = []
    for c in cases:
        q = c["q"]
        case_banks = banks
        if c.get("banks"):
            case_banks = {n: banks[n] for n in c["banks"] if n in banks}
        t0 = time.perf_counter()
        hits, per_bank_ms, degraded, extra = search_all(
            case_banks, q, limit, vector_params, arm)
        elapsed = time.perf_counter() - t0
        lat.append(elapsed)
        rank = first_rank(hits, c) if not c.get("expect_none") else None
        exp_bank = c.get("expect_bank")
        bank_rank = None
        if exp_bank:
            for i, h in enumerate(hits, 1):
                if h.get("bank") == exp_bank:
                    bank_rank = i
                    break
        fp = bool(c.get("expect_none") and hits and
                  (hits[0].get("score") or 0) >= THRESHOLD)
        results.append({
            "id": c.get("id") or q[:40],
            "q": q,
            "split": c.get("split", "tune"),
            "domain": c.get("domain"),
            "rank": rank,
            "bank_rank": bank_rank,
            "expect_none": bool(c.get("expect_none")),
            "false_positive": fp,
            "n_hits": len(hits),
            "degraded": degraded,
            **extra,
            "latency_ms": round(elapsed * 1000),
            "top": [{"key": h.get("key"), "bank": h.get("bank"),
                     "score": round(h.get("score") or 0, 3)}
                    for h in hits[:5]],
        })
        mark = "HIT " if rank else ("FP  " if fp else "miss")
        print(f"[{mark}] {q}  rank={rank} bank_rank={bank_rank} "
              f"{elapsed * 1000:.0f}ms", flush=True)
    return {"results": results, "latency_ms": lat}


def summarize(run: dict, cases: list[dict]) -> dict:
    res = run["results"]
    pos = [r for r in res if not r["expect_none"]]
    none_cases = [r for r in res if r["expect_none"]]
    out = {"n": len(res), "n_pos": len(pos), "n_none": len(none_cases)}
    for k in (1, 3, 5, 10):
        out[f"recall@{k}"] = round(
            sum(1 for r in pos if r["rank"] and r["rank"] <= k)
            / max(1, len(pos)), 3)
    out["mrr"] = round(
        sum(1.0 / r["rank"] for r in pos if r["rank"]) / max(1, len(pos)), 3)
    routed = [r for r in pos if r["bank_rank"] is not None or
              any(c.get("expect_bank") for c in cases
                  if (c.get("id") or c["q"][:40]) == r["id"])]
    # routing accuracy over cases that declare expect_bank
    rb = [r for r, c in zip(res, cases) if c.get("expect_bank")]
    out["routing_acc@5"] = round(
        sum(1 for r in rb if r["bank_rank"] and r["bank_rank"] <= 5)
        / max(1, len(rb)), 3) if rb else None
    out["false_positive_rate"] = round(
        sum(r["false_positive"] for r in none_cases)
        / max(1, len(none_cases)), 3) if none_cases else None
    lat = sorted(m * 1000 for m in run["latency_ms"])  # stored seconds
    if lat:
        out["latency_p50_ms"] = round(lat[len(lat) // 2])
        out["latency_p95_ms"] = round(lat[int(len(lat) * 0.95)])
    by_split = {}
    for s in ("tune", "holdout"):
        sub = [r for r in res if r["split"] == s and not r["expect_none"]]
        if sub:
            by_split[s] = {
                "n": len(sub),
                "recall@5": round(
                    sum(1 for r in sub if r["rank"] and r["rank"] <= 5)
                    / len(sub), 3),
                "mrr": round(
                    sum(1.0 / r["rank"] for r in sub if r["rank"]) / len(sub),
                    3)}
    out["by_split"] = by_split
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(CASES_FILE))
    ap.add_argument("--split", choices=["tune", "holdout", "all"],
                    default="all")
    ap.add_argument("--limit", type=int, default=10,
                    help="merged top-N evaluated (per-bank fetch = limit*3)")
    ap.add_argument("--threshold", type=float, default=None,
                    help="override ADA_BANK_SEARCH_THRESHOLD")
    ap.add_argument("--arm", choices=["vector", "fts", "hybrid", "fts-first"],
                    default="vector",
                    help="retrieval arm: vector=prod path, fts=bm25f only, "
                         "hybrid=per-bank RRF of both")
    ap.add_argument("--vector-params", default=None,
                    help="JSON merged into every /v1/vector-search payload "
                         "(e.g. '{\"algorithm\":\"quantized\"}')")
    ap.add_argument("--banks", default=None,
                    help="comma subset of bank names (default: all visible)")
    ap.add_argument("--json", metavar="PATH")
    ap.add_argument("--md", metavar="PATH")
    args = ap.parse_args()

    global THRESHOLD
    if args.threshold is not None:
        THRESHOLD = args.threshold
    vector_params = json.loads(args.vector_params) if args.vector_params else None

    cases = yaml.safe_load(Path(args.cases).read_text()).get("cases") or []
    if args.split != "all":
        cases = [c for c in cases if c.get("split", "tune") == args.split]

    banks = load_banks()
    if args.banks:
        wanted = {b.strip() for b in args.banks.split(",")}
        banks = {n: b for n, b in banks.items() if n in wanted}
    print(f"banks={len(banks)} cases={len(cases)} limit={args.limit} "
          f"threshold={THRESHOLD} arm={args.arm} vector_params={vector_params}",
          file=sys.stderr)

    run = run_cases(cases, banks, args.limit, vector_params, args.arm)
    summary = summarize(run, cases)
    report = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config": {"limit": args.limit, "threshold": THRESHOLD,
                   "arm": args.arm, "vector_params": vector_params,
                   "identity": BENCH_IDENTITY, "instance": INSTANCE,
                   "banks": len(banks), "split": args.split,
                   "cases_file": args.cases},
        "summary": summary,
        "results": run["results"],
        "errors": ERRORS[:50],
    }
    print("\n=== summary ===")
    print(json.dumps(summary, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2) + "\n")
    if args.md:
        lines = [f"# memory-recall-bench {report['at']}", "",
                 f"config: {json.dumps(report['config'])}", "",
                 "| metric | value |", "|---|---|"]
        for k, v in summary.items():
            if k != "by_split":
                lines.append(f"| {k} | {v} |")
        lines += ["", "## misses", ""]
        for r in run["results"]:
            if not r["expect_none"] and not (r["rank"] and r["rank"] <= 5):
                lines.append(f"- `{r['id']}` {r['q']} — rank={r['rank']} "
                             f"top={r['top'][:2]}")
        Path(args.md).write_text("\n".join(lines) + "\n")
    if ERRORS:
        print(f"({len(ERRORS)} request error(s); first: {ERRORS[0]})",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
