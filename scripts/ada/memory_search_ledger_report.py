#!/usr/bin/env python3
"""Memory-search ledger rollup — ADA-3052 arm 6 (first slice).

Reads the ops-plane search ledger (ada-ha-memory-search-<instance>,
written by memory_ops.log_search_ledger_bg — JSONL batches flushed every
60s/20 records) and reports:

  - searches / zero-hit rate / degraded rate per instance
  - retrieval-mode mix (vector vs fts-first confident vs fallback)
  - per-bank hit volume + latency p50/p95
  - ZERO-HIT queries — the gold: candidate missing memories ->
    ada_remember writes or new memory_recall_cases.yml bench cases

Publishes CMS page `report/memory-search-ledger` (kind=report) and
writes <out>/<date>.json. Stdlib-only; safe to run ad-hoc or on a timer.

Usage:
  memory_search_ledger_report.py [--days 7] [--instance tony ...]
      [--dry-run] [--out DIR] [--mddb URL]

Env: MDDB_OPS_URL (default http://100.123.163.11:11025/v1),
     ADA_CMS_PUBLISH=0 to skip the CMS write.
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.mddb_planes import MDDB_OPS_URL, MDDB_CMS_URL  # noqa: E402

LEDGER_PREFIX = "ada-ha-memory-search-"
PAGE_PATH = "report/memory-search-ledger"


def post(base: str, path: str, payload: dict, timeout: int = 30) -> dict | None:
    req = urllib.request.Request(
        f"{base}{path}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"  ! {base}{path}: {e}", file=sys.stderr)
        return None


def list_docs(base: str, collection: str, limit: int = 1000) -> list[dict]:
    res = post(base, "/search",
               {"collection": collection, "limit": limit})
    if isinstance(res, list):
        return res
    return (res or {}).get("results") or (res or {}).get("documents") or []


def get_doc(base: str, collection: str, key: str) -> dict | None:
    # /v1/search returns docs without contentMd on some planes; fetch the
    # full doc when the listing omits it.
    res = post(base, "/get", {"collection": collection, "key": key})
    return res


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[min(len(s) - 1, int(q * len(s)))]


def discover_ledger_collections(ops_base: str) -> list[str]:
    """/v1/stats (GET) lists collections — filter to the ledger prefix so
    new instances appear without a code change."""
    try:
        with urllib.request.urlopen(f"{ops_base}/stats", timeout=15) as r:
            res = json.loads(r.read())
    except Exception as e:
        print(f"  ! stats: {e}", file=sys.stderr)
        return []
    cols = (res or {}).get("collections") or []
    names = [c.get("name") for c in cols if isinstance(c, dict)]
    if not names and isinstance(res, list):
        names = [c.get("name") for c in res if isinstance(c, dict)]
    return sorted(n for n in names
                  if n and n.startswith(LEDGER_PREFIX))


def collect_records(ops_base: str, instances: list[str] | None,
                    days: int) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    records = []
    if instances:
        colls = [f"{LEDGER_PREFIX}{i}" for i in instances]
    else:
        colls = discover_ledger_collections(ops_base)
        if not colls:  # stats endpoint unavailable — probe known names
            colls = [f"{LEDGER_PREFIX}{i}" for i in
                     ("tony", "kk", "michael", "chaba", "ada", "dev",
                      "tony-dev", "kk-dev", "ada-dev", "unknown")]
    for coll in colls:
        inst = coll[len(LEDGER_PREFIX):]
        docs = list_docs(ops_base, coll)
        for d in docs:
            body = d.get("contentMd") or ""
            if not body:
                full = get_doc(ops_base, coll, d.get("key", ""))
                body = ((full or {}).get("contentMd")
                        or (full or {}).get("document", {}).get("contentMd")
                        or "")
            for line in body.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                try:
                    ts = datetime.fromisoformat(str(rec.get("ts", "")))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                    if ts < cutoff:
                        continue
                except (ValueError, TypeError):
                    pass
                rec["_instance"] = inst
                records.append(rec)
    return records


def analyze(records: list[dict]) -> dict:
    by_inst = defaultdict(list)
    for r in records:
        by_inst[r.get("_instance") or r.get("instance") or "?"].append(r)
    inst_stats = {}
    zero_hits = []
    mode_mix = Counter()
    bank_stats = defaultdict(lambda: {"n": 0, "lat": []})
    for inst, recs in sorted(by_inst.items()):
        n = len(recs)
        zero = [r for r in recs if not r.get("count")]
        deg = [r for r in recs if r.get("degraded")]
        lats = [float(r.get("total_ms") or 0) for r in recs]
        for r in recs:
            mode = r.get("search_mode") or "vector"
            if mode == "fts-first":
                mode = ("fts-first:confident" if r.get("fts_first_confident")
                        else "fts-first:fallback")
            mode_mix[mode] += 1
            b = r.get("bank") or "?"
            bank_stats[b]["n"] += 1
            bank_stats[b]["lat"].append(float(r.get("banks_ms") or 0))
        for r in zero:
            zero_hits.append({
                "instance": inst, "ts": r.get("ts"),
                "query": r.get("query"), "scope": r.get("scope"),
                "bank": r.get("bank"), "degraded": r.get("degraded"),
                "search_mode": r.get("search_mode"),
            })
        inst_stats[inst] = {
            "searches": n,
            "zero_hit": len(zero),
            "zero_hit_rate": round(len(zero) / n, 3) if n else 0,
            "degraded": len(deg),
            "p50_ms": round(pct(lats, 0.5), 1),
            "p95_ms": round(pct(lats, 0.95), 1),
        }
    banks = {b: {"searches": v["n"],
                 "p50_banks_ms": round(pct(v["lat"], 0.5), 1)}
             for b, v in sorted(bank_stats.items(),
                                key=lambda kv: -kv[1]["n"])}
    return {"instances": inst_stats, "mode_mix": dict(mode_mix),
            "banks": banks, "zero_hits": zero_hits,
            "total_searches": len(records)}


def render_md(stats: dict, days: int) -> str:
    lines = [
        "# Memory-search ledger rollup",
        "",
        f"Window: last {days}d · generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
        "",
        "## Per instance",
        "",
        "| instance | searches | zero-hit | degraded | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|",
    ]
    for inst, s in stats["instances"].items():
        lines.append(
            f"| {inst} | {s['searches']} | {s['zero_hit']} "
            f"({s['zero_hit_rate']:.0%}) | {s['degraded']} "
            f"| {s['p50_ms']} | {s['p95_ms']} |")
    lines += ["", "## Retrieval-mode mix", ""]
    for mode, n in sorted(stats["mode_mix"].items(), key=lambda kv: -kv[1]):
        lines.append(f"- `{mode}`: {n}")
    lines += ["", "## Top banks by search volume", "",
              "| bank | searches | p50 banks_ms |", "|---|---|---|"]
    for b, s in list(stats["banks"].items())[:15]:
        lines.append(f"| {b} | {s['searches']} | {s['p50_banks_ms']} |")
    zh = stats["zero_hits"]
    lines += ["", f"## Zero-hit queries ({len(zh)}) — missing-memory candidates", ""]
    if not zh:
        lines.append("_none in window_")
    for z in zh[:50]:
        lines.append(
            f"- `{z['instance']}` {str(z.get('ts'))[:16]} "
            f"bank={z.get('bank')} mode={z.get('search_mode')}: "
            f"**{z.get('query')}**")
    return "\n".join(lines) + "\n"


def publish_cms(base: str, md: str) -> bool:
    if os.environ.get("ADA_CMS_PUBLISH", "1") == "0":
        return False
    # ada-cms-pages lives on the CMS plane; publish via the same
    # /v1/add + meta contract cms_publish_page uses.
    now = datetime.now(timezone.utc)
    key = f"memory-search-ledger-{now.strftime('%Y%m%d')}"
    res = post(base, "/add", {
        "collection": "ada-cms-pages",
        "key": key,
        "lang": "en",
        "contentMd": md,
        "meta": {
            "kind": ["report"],
            "path": [PAGE_PATH],
            "title": ["Memory-search ledger rollup"],
            "updated": [now.date().isoformat()],
        },
    })
    return res is not None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--instance", action="append", dest="instances")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", default="/tmp/memory-search-ledger")
    ap.add_argument("--mddb", default=MDDB_OPS_URL)
    ap.add_argument("--cms", default=MDDB_CMS_URL)
    args = ap.parse_args()

    records = collect_records(args.mddb, args.instances,
                              args.days)
    stats = analyze(records)
    md = render_md(stats, args.days)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    (out / f"{stamp}.json").write_text(json.dumps(
        {"stats": stats, "records": records}, indent=2, default=str) + "\n")
    (out / f"{stamp}.md").write_text(md)
    print(md)
    if args.dry_run:
        print("(dry-run — CMS publish skipped)")
        return 0
    ok = publish_cms(args.cms, md)
    print(f"CMS publish {'ok' if ok else 'FAILED/skipped'} -> {PAGE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
