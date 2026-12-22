#!/usr/bin/env python3
"""Verify the PROD memory_ops.memory_search fts-first path against the
golden cases — unlike memory_recall_bench.py (a sync port), this calls
the real async code: MddbClient.fts_search -> _bank_docs_fts ->
_search_banks_fts_first -> _doc_to_hit merge.

Run from repo root:
  ADA_MEMORY_SEARCH_MODE=fts-first python3 tests/bench/verify_prod_fts_first.py

Background writers are stubbed (record_use_bg, bge shadow, rerank_refine)
so the run doesn't bump use_count on live docs or fire deep reranks.
"""
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

os.environ.setdefault(
    "MDDB_BASE_URL", "http://100.102.134.91:11023/v1")
os.environ.setdefault("ADA_INSTANCE_ID", "tony")

from backend import memory_ops  # noqa: E402
from backend.mddb_client import MddbClient  # noqa: E402
from backend.memory_banks import MemoryBankRegistry  # noqa: E402
import memory_recall_bench as bench  # noqa: E402  (matched/first_rank/summarize)

PERSON = os.environ.get("ADA_BENCH_IDENTITY", "person.tony")
LIMIT = int(os.environ.get("BENCH_LIMIT", "10"))

# Don't write use_count / spawn rerank+shadow work during verification.
memory_ops.record_use_bg = lambda *a, **k: None
memory_ops._schedule_bge_shadow = lambda *a, **k: None
memory_ops._schedule_rerank_refine = lambda *a, **k: None


async def run_case(mddb, registry, case):
    wanted = case.get("banks")
    bank_arg = ",".join(wanted) if wanted else "all"
    t0 = time.perf_counter()
    out = await memory_ops.memory_search(
        mddb, registry, bank_arg, case["q"], limit=LIMIT,
        person_entity=PERSON)
    elapsed = time.perf_counter() - t0
    hits = out.get("hits") or []
    rank = bench.first_rank(hits, case) if not case.get("expect_none") else None
    exp_bank = case.get("expect_bank")
    bank_rank = None
    if exp_bank:
        for i, h in enumerate(hits, 1):
            if h.get("bank") == exp_bank:
                bank_rank = i
                break
    fp = bool(case.get("expect_none") and hits and
              (hits[0].get("score") or 0) >= bench.THRESHOLD)
    return {
        "id": case.get("id") or case["q"][:40],
        "q": case["q"],
        "split": case.get("split", "tune"),
        "domain": case.get("domain"),
        "rank": rank,
        "bank_rank": bank_rank,
        "expect_none": bool(case.get("expect_none")),
        "false_positive": fp,
        "n_hits": len(hits),
        "degraded": out.get("degraded"),
        "search_mode": out.get("search_mode"),
        "fts_first_confident": out.get("fts_first_confident"),
        "latency_ms": round(elapsed * 1000),
        "top": [{"key": h.get("key"), "bank": h.get("bank"),
                 "score": round(h.get("score") or 0, 3)}
                for h in hits[:5]],
    }, elapsed


async def main():
    cases = yaml.safe_load(
        (Path(__file__).with_name("memory_recall_cases.yml")).read_text()
    ).get("cases") or []
    split = os.environ.get("BENCH_SPLIT", "all")
    if split != "all":
        cases = [c for c in cases if c.get("split", "tune") == split]

    registry = MemoryBankRegistry(instance="tony")
    mddb = MddbClient()  # default leader client — full plane routing
    results, lat = [], []
    for c in cases:
        try:
            rec, elapsed = await run_case(mddb, registry, c)
        except Exception as exc:
            rec = {"id": c.get("id") or c["q"][:40], "q": c["q"],
                   "split": c.get("split", "tune"),
                   "expect_none": bool(c.get("expect_none")),
                   "error": f"{type(exc).__name__}: {exc}",
                   "rank": None, "bank_rank": None, "false_positive": False,
                   "n_hits": 0, "latency_ms": 0, "top": []}
            elapsed = 0
        lat.append(elapsed)
        results.append(rec)
        mark = "HIT " if rec.get("rank") else (
            "FP  " if rec.get("false_positive") else "miss")
        conf = rec.get("fts_first_confident")
        print(f"[{mark}] {rec['q']}  rank={rec.get('rank')} "
              f"bank_rank={rec.get('bank_rank')} {rec.get('latency_ms')}ms"
              + (f" conf={conf}" if conf is not None else "")
              + (f" ERR={rec['error']}" if rec.get("error") else ""),
              flush=True)

    run = {"results": results, "latency_ms": lat}
    summary = bench.summarize(run, cases)
    print("\n=== summary ===")
    print(json.dumps(summary, indent=2))
    out_path = os.environ.get(
        "BENCH_JSON",
        f"tests/bench/results/{datetime.now(timezone.utc):%Y-%m-%d}/"
        f"verify-prod-{os.environ.get('ADA_MEMORY_SEARCH_MODE', 'vector')}.json")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps({
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config": {"path": "prod memory_ops.memory_search",
                   "mode": os.environ.get("ADA_MEMORY_SEARCH_MODE"),
                   "limit": LIMIT, "identity": PERSON,
                   "cases": len(cases)},
        "summary": summary,
        "results": results,
    }, indent=2) + "\n")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
