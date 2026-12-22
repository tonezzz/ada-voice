#!/usr/bin/env python3
"""Export memory_recall_cases.yml -> per-collection /v1/eval query sets.

Cases with a single-bank `banks:` restriction and an exact `expect.key`
map cleanly onto mddb's eval-set format ({query, keys, grades?}). Cases
with text/subject/any matchers or multi-bank fan-out are skipped — they
belong to the end-to-end bench, not per-collection eval.

Usage:
  python3 tests/bench/export_eval_queries.py            # print JSON map
  python3 tests/bench/export_eval_queries.py --emit DIR # write <collection>.json
  python3 tests/bench/export_eval_queries.py --push     # POST /v1/eval-queries per collection

Env: same plane vars as memory_recall_bench.py.
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import memory_recall_bench as m


def collect(cases_path: Path) -> dict[str, list[dict]]:
    cases = yaml.safe_load(cases_path.read_text()).get("cases") or []
    banks = m.load_banks()
    out: dict[str, list[dict]] = {}
    skipped = []
    for c in cases:
        if c.get("expect_none"):
            continue  # skip-class cases have no positive label
        banks_wanted = c.get("banks") or []
        exp = c.get("expect") or {}
        if len(banks_wanted) != 1 or not exp.get("key"):
            skipped.append(c.get("id"))
            continue
        b = banks.get(banks_wanted[0])
        if not b:
            skipped.append(c.get("id"))
            continue
        out.setdefault(b["collection"], []).append({
            "id": c.get("id") or c["q"][:40],
            "query": c["q"],
            "keys": [exp["key"]],
            "grades": [3],
        })
    if skipped:
        print(f"skipped {len(skipped)} cases (multi-bank/ fuzzy matchers/ "
              f"holdout): {', '.join(skipped)}", file=sys.stderr)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(m.CASES_FILE))
    ap.add_argument("--emit", metavar="DIR")
    ap.add_argument("--push", action="store_true",
                    help="POST each set to /v1/eval-queries on its plane")
    args = ap.parse_args()

    sets = collect(Path(args.cases))
    for coll, queries in sorted(sets.items()):
        print(f"{coll}: {len(queries)} queries")
    if args.emit:
        d = Path(args.emit)
        d.mkdir(parents=True, exist_ok=True)
        for coll, queries in sets.items():
            (d / f"{coll}.json").write_text(json.dumps(
                {"collection": coll, "queries": queries}, indent=2) + "\n")
        print(f"wrote {len(sets)} files to {d}")
    if args.push:
        # POST /v1/eval-queries takes ONE EvalQuery per call:
        # {collection, id, query, expectedKeys, grades?{key:grade}}.
        for coll, queries in sets.items():
            base = m.plane_for(coll)
            ok_n = fail_n = 0
            for q in queries:
                grades = None
                if q.get("grades") and q.get("keys"):
                    grades = {k: g for k, g in zip(q["keys"], q["grades"])}
                payload = {"collection": coll, "id": q["id"],
                           "query": q["query"], "expectedKeys": q["keys"]}
                if grades:
                    payload["grades"] = grades
                resp = m.post(base, "/eval-queries", payload)
                if resp is not None and "error" not in str(resp)[:200]:
                    ok_n += 1
                else:
                    fail_n += 1
                    print(coll, q["id"], "->", str(resp)[:120])
            print(coll, f"-> {ok_n} ok, {fail_n} failed")
    if not (args.emit or args.push):
        print(json.dumps(sets, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
