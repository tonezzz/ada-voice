#!/usr/bin/env python3
"""Run mddb POST /v1/eval per collection and save JSON results.

Phase-0 harness for MEM-3012 (mddb-data-consolidation-eval): measures the
recall ceiling per collection across search arms (fts/hybrid/vector by
default; pass --configs JSON to override, e.g. vectorAlgorithm variants).

Eval query sets are managed by export_eval_queries.py --push
(POST /v1/eval-queries, one EvalQuery per call).

The mddb HTTP write timeout is 30s and /v1/eval runs every config x query
serially — big collections exceed it and the response is dropped. This
runner therefore fetches the stored set (GET /v1/eval-queries), chunks the
queries (--chunk, default 3), and runs each config separately
(--per-config) so every POST stays well under the write timeout. Metrics
are merged back by query-count weighting; latency percentiles are averaged
(approximate — per-chunk detail is kept in the saved JSON).

Usage:
  python3 tests/bench/run_collection_evals.py [--collection C ...]
      [--k 10] [--configs JSON_FILE] [--chunk N] [--per-config]
      [--out DIR]

Env: same plane vars as memory_recall_bench.py.
"""
import argparse
import json
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import memory_recall_bench as m


def req(base: str, method: str, path: str, payload: dict | None = None,
        timeout: int = 300) -> dict | None:
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(f"{base}{path}", data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"  HTTP {e.code}: {e.read()[:300]}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"  ERR: {e}", file=sys.stderr)
        return None


def get_eval_set(base: str, coll: str) -> list[dict]:
    res = req(base, "GET", f"/eval-queries?collection={coll}")
    return (res or {}).get("queries") or []


def merge_results(parts: list[dict]) -> dict:
    """Merge per-chunk EvalResults for ONE config into a single result row."""
    total_q = sum(p.get("queries", 0) for p in parts)
    row = {"config": "", "queries": total_q}
    for field, jkey in (("recallAtK", "recallAtK"), ("ndcgAtK", "ndcgAtK"),
                        ("mrr", "mrr"), ("p50Ms", "p50Ms"),
                        ("p95Ms", "p95Ms"), ("p99Ms", "p99Ms")):
        num = sum((p["results"][0].get(jkey) or 0) * p.get("queries", 0)
                  for p in parts if p.get("results"))
        row[field] = round(num / total_q, 4) if total_q else 0
    row["config"] = parts[0]["results"][0].get("config", "") if parts else ""
    return row


def eval_collection(base: str, coll: str, k: int, configs: list[dict],
                   chunk: int, per_config: bool) -> dict | None:
    queries = get_eval_set(base, coll)
    if not queries:
        print(f"   no eval queries stored for {coll}", flush=True)
        return None
    chunks = [queries[i:i + chunk] for i in range(0, len(queries), chunk)]
    config_groups = [[c] for c in configs] if per_config else [configs]
    merged_rows = []
    for group in config_groups:
        parts = []
        for ch in chunks:
            payload = {"collection": coll, "k": k, "configs": group,
                       "queries": ch}
            res = req(base, "POST", "/eval", payload, timeout=300)
            if res is None:
                return None
            parts.append(res)
        # parts[i] has results[] aligned with `group`; merge per config idx
        for ci in range(len(group)):
            sub = []
            for p in parts:
                if p.get("results") and ci < len(p["results"]):
                    q2 = dict(p)
                    q2["results"] = [p["results"][ci]]
                    sub.append(q2)
            if sub:
                merged_rows.append(merge_results(sub))
    return {"collection": coll, "k": k, "queries": len(queries),
            "chunks": len(chunks), "results": merged_rows,
            "note": "latency percentiles are query-weighted means of per-chunk values"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collection", action="append", dest="collections")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--configs", help="JSON file: list of EvalConfig dicts")
    ap.add_argument("--chunk", type=int, default=3)
    ap.add_argument("--per-config", action="store_true",
                    help="run each config in its own POST (smaller wall time)")
    ap.add_argument("--out", default="tests/bench/results")
    args = ap.parse_args()

    banks = m.load_banks()
    collections = args.collections or sorted(
        {b["collection"] for b in banks.values()})
    configs = None
    if args.configs:
        configs = json.loads(Path(args.configs).read_text())
    else:
        # Mirror mddb defaultEvalConfigs() — needed because per-config
        # chunking requires an explicit list.
        configs = [
            {"name": "fts/bm25", "searchType": "fts", "algorithm": "bm25"},
            {"name": "hybrid", "searchType": "hybrid"},
            {"name": "vector", "searchType": "vector"},
        ]

    outdir = Path(args.out) / time.strftime("%Y-%m-%d")
    outdir.mkdir(parents=True, exist_ok=True)

    for coll in collections:
        base = m.plane_for(coll)
        print(f"== {coll} ({base})", flush=True)
        t0 = time.monotonic()
        res = eval_collection(base, coll, args.k, configs, args.chunk,
                              args.per_config)
        wall = round(time.monotonic() - t0, 1)
        if res is None:
            print(f"   FAILED after {wall}s", flush=True)
            continue
        safe = coll.replace("/", "_")
        (outdir / f"eval-{safe}.json").write_text(
            json.dumps(res, indent=2) + "\n")
        for r in res.get("results", []):
            print(f"   {r.get('config')}: recall@{res.get('k')}="
                  f"{r.get('recallAtK')} ndcg={r.get('ndcgAtK')} "
                  f"mrr={r.get('mrr')} p50={r.get('p50Ms')}ms "
                  f"p99={r.get('p99Ms')}ms", flush=True)
        print(f"   wall={wall}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
