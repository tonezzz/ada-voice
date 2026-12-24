#!/usr/bin/env python3
"""Memory-bank digest generator — ADA-3052 arm 2 producer + arm 3 promoter.

Builds ONE ops-plane doc per instance — collection
ada-ha-recall-summary-<instance>, key 'memory-digest', kind
'memory-digest' — that session_prime_text injects as the compact
'Memory index' (ADA_MEMORY_DIGEST_PRIME) instead of the 4-listing +
3 prime-flag queries the Live API re-bills every session. The Live API
has NO prompt caching: every injected token re-bills per turn, so the
goal is signal-per-token, not bulk — the doc is generated once daily
and each session pays for one ~1KB block instead of five MDDB calls
plus whatever the listings return.

Per bank visible to the instance:
  - doc count (plane /v1/stats documentCount — one GET per plane)
  - active-doc listing for banks <= ADA_DIGEST_LIST_CAP docs; whale
    banks (devin-handoff ~246k) skip the listing entirely
  - top-10 by meta.use_count, top-5 by last_verified recency
  - key index capped at ADA_DIGEST_KEY_CAP keys/bank ('(truncated)')
  - prime:true docs folded into the standing-guidance section — when
    the digest prime flag is on, session_prime_text skips its own
    prime-flag queries (freshness lag <= one digest run)

The doc's contentMd carries a <!-- prime -->...<!-- /prime --> marked
block sized to ADA_DIGEST_PRIME_BUDGET chars — that is the ONLY part
session_prime_text injects; the detail sections below it are for
ops-plane FTS, audits and the weekly rollup.

--promote (arm 3): flips meta.prime=true on active docs with
use_count >= ADA_PRIME_PROMOTE_UC (default 10) OR last_verified within
ADA_PRIME_PROMOTE_DAYS (default 7) AND use_count >=
ADA_PRIME_PROMOTE_MIN_UC (default 3) — bounded to
ADA_PRIME_PROMOTE_MAX (default 20) promotions per bank per run.
Promoted docs get meta.prime_auto=true + prime_reason so --demote can
reverse exactly the automatic set (manual prime:true is untouched).
Dry-run by default; --apply writes. Logs 'prime promote bank= key=
reason=' lines for the journal.

Usage:
  memory_digest.py --instance tony [--instance kk ...]
  memory_digest.py --all            # every instance in the banks file
  memory_digest.py --instance tony --promote [--apply] [--demote]

Env: MDDB_BASE_URL / MDDB_OPS_URL / MDDB_CMS_URL / MDDB_LOGS_URL
(plane routing via backend.mddb_planes), ADA_MEMORY_BANKS_FILE,
ADA_INSTANCE_ID (default instance when --instance absent).
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.mddb_planes import plane_base_for  # noqa: E402
from backend.memory_banks import (  # noqa: E402
    MemoryBankRegistry, _meta_first, doc_effective_status)

DIGEST_COLLECTION_PREFIX = "ada-ha-recall-summary-"
DIGEST_KEY = "memory-digest"
DIGEST_KIND = "memory-digest"
DEFAULT_BANKS_FILE = os.path.expanduser("~/.config/ada/memory-banks.json")

LIST_CAP = int(os.environ.get("ADA_DIGEST_LIST_CAP", "2000"))
KEY_CAP = int(os.environ.get("ADA_DIGEST_KEY_CAP", "300"))
TOP_USE = int(os.environ.get("ADA_DIGEST_TOP_USE", "10"))
TOP_RECENT = int(os.environ.get("ADA_DIGEST_TOP_RECENT", "5"))
PRIME_DOCS_MAX = int(os.environ.get("ADA_DIGEST_PRIME_DOCS_MAX", "6"))
PRIME_FACT_CHARS = int(os.environ.get("ADA_DIGEST_PRIME_FACT_CHARS", "160"))
PRIME_BUDGET = int(os.environ.get("ADA_DIGEST_PRIME_BUDGET", "900"))
# Char ceiling for the standing-rules section (header + fact lines).
# Without it arm-3 auto-promote can fill every PRIME_DOCS_MAX slot with
# ~160-char facts and starve the bank index entirely — observed live
# 2026-12-24: six rules consumed the whole prime budget and the index
# collapsed to its header + a truncation note.
GUIDANCE_BUDGET = int(os.environ.get("ADA_DIGEST_GUIDANCE_BUDGET", "380"))
PROMOTE_UC = int(os.environ.get("ADA_PRIME_PROMOTE_UC", "10"))
PROMOTE_RECENT_DAYS = int(os.environ.get("ADA_PRIME_PROMOTE_DAYS", "7"))
PROMOTE_MIN_UC = int(os.environ.get("ADA_PRIME_PROMOTE_MIN_UC", "3"))
PROMOTE_MAX_PER_BANK = int(
    os.environ.get("ADA_PRIME_PROMOTE_MAX", "20"))

try:  # transcript-shape guard — same rule the prime path applies
    from backend.memory_ops import is_transcript_shaped  # noqa: E402
except Exception:  # pragma: no cover - httpx-less environments
    import re as _re
    _T_RE = _re.compile(
        r"^[ \t]*={2,}\s*(?:MESSAGE|MSG|USER|ASSISTANT|SYSTEM|HUMAN|AI|"
        r"TOOL|MODEL|AGENT)\b[^\n]*$", _re.IGNORECASE | _re.MULTILINE)

    def is_transcript_shaped(content, kind=None, key=None):
        return len(_T_RE.findall(str(content or ""))) >= 2


def _req(method: str, base: str, path: str, payload: dict | None = None,
         timeout: int = 30) -> dict | list | None:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        f"{base}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return json.loads(body) if body else {}
    except Exception as e:
        print(f"  ! {method} {base}{path}: {e}", file=sys.stderr)
        return None


def _post(base: str, path: str, payload: dict, timeout: int = 30):
    return _req("POST", base, path, payload, timeout)


def _get(base: str, path: str, timeout: int = 30):
    return _req("GET", base, path, None, timeout)


def plane_stats(base: str) -> dict[str, int]:
    """{collection: documentCount} for one plane — one GET."""
    res = _get(base, "/stats", timeout=20) or {}
    cols = res.get("collections") or []
    if isinstance(res, list):
        cols = res
    return {str(c.get("name")): int(c.get("documentCount") or 0)
            for c in cols if isinstance(c, dict) and c.get("name")}


def list_docs(base: str, collection: str, limit: int) -> list[dict]:
    res = _post(base, "/search",
                {"collection": collection, "limit": int(limit)}, timeout=60)
    if isinstance(res, list):
        return res
    return (res or {}).get("results") or (res or {}).get("documents") or []


def get_doc(base: str, collection: str, key: str) -> dict | None:
    res = _post(base, "/get",
                {"collection": collection, "key": key, "lang": "en"},
                timeout=30)
    return res if isinstance(res, dict) else None


def add_doc(base: str, collection: str, key: str, content_md: str,
            meta: dict, timeout: int = 60):
    return _post(base, "/add", {
        "collection": collection, "key": key, "lang": "en",
        "contentMd": content_md, "meta": meta}, timeout=timeout)


def _uc(meta: dict) -> int:
    try:
        return int(_meta_first(meta, "use_count") or 0)
    except (TypeError, ValueError):
        return 0


def discover_instances(banks_file: str) -> list[str]:
    """Every instance id named by the registry: `instances` values plus
    `instances_readonly` mount keys (dev lanes get digests of their
    read-only view too — harmless, and their primes can use it)."""
    try:
        data = json.loads(Path(banks_file).read_text())
    except Exception as e:
        print(f"  ! banks file {banks_file}: {e}", file=sys.stderr)
        return []
    ids: set[str] = set()
    for spec in (data.get("banks") or {}).values():
        if not isinstance(spec, dict):
            continue
        ids.update(str(i) for i in (spec.get("instances") or []))
        ro = spec.get("instances_readonly") or {}
        if isinstance(ro, dict):
            ids.update(str(k) for k in ro)
    return sorted(i for i in ids if i)


def collect_bank(banks_file: str, instance: str,
                 stats_cache: dict[str, dict[str, int]],
                 ) -> tuple[list[dict], list[str]]:
    """Resolve the instance's banks and gather per-bank stats.

    Returns (bank_entries, errors). Each entry:
      {name, collection, plane, writable, total, active_docs|None,
       whale: bool}
    """
    reg = MemoryBankRegistry(path=banks_file, instance=instance)
    if reg.errors:
        return [], list(reg.errors)
    banks = list(reg.banks().values())
    entries = []
    for b in banks:
        coll = b.mddb_collection
        plane = plane_base_for(coll)
        if plane not in stats_cache:
            stats_cache[plane] = plane_stats(plane)
            if not stats_cache[plane]:
                print(f"  ! stats unavailable for plane {plane}",
                      file=sys.stderr)
        total = stats_cache[plane].get(coll)
        entry = {
            "name": b.name, "collection": coll, "plane": plane,
            "writable": bool(b.writable), "title": b.title,
            "total": total, "active_docs": None, "whale": False,
        }
        # Whale gate: stats count over the listing cap skips the pull.
        # Unknown count (stats miss) still tries the listing — a
        # cap+1 result marks it whale retroactively.
        if total is not None and total > LIST_CAP:
            entry["whale"] = True
        else:
            docs = list_docs(plane, coll, LIST_CAP + 5)
            if len(docs) > LIST_CAP:
                entry["whale"] = True
                entry["total"] = total if total is not None else len(docs)
            else:
                entry["active_docs"] = [
                    d for d in docs if doc_effective_status(d) == "active"]
                if total is None:
                    entry["total"] = len(docs)
        entries.append(entry)
    return entries, []


def _doc_key(d: dict) -> str:
    return str(d.get("key") or "")


def bank_signals(entry: dict) -> dict:
    """Derived per-bank views over the active-doc listing."""
    docs = entry.get("active_docs") or []
    top_use = sorted(docs, key=lambda d: (_uc(d.get("meta") or {}),
                                          _doc_key(d)), reverse=True)
    top_use = [d for d in top_use if _uc(d.get("meta") or {}) > 0][
        :TOP_USE]
    recent_verified = sorted(
        docs, key=lambda d: str(_meta_first(d.get("meta") or {},
                                            "last_verified") or ""),
        reverse=True)[:TOP_RECENT]
    prime_docs = [
        d for d in docs
        if str(_meta_first(d.get("meta") or {}, "prime") or "") == "true"
        and str(d.get("contentMd") or d.get("content_md") or "").strip()
        and not is_transcript_shaped(
            d.get("contentMd") or d.get("content_md"),
            kind=_meta_first(d.get("meta") or {}, "kind"),
            key=_doc_key(d))
    ]
    # Most-used first — listings are insertion-ordered (oldest docs
    # first), which is exactly the bug the digest exists to fix; the
    # standing-guidance cap must keep the highest-signal facts.
    prime_docs.sort(
        key=lambda d: (_uc(d.get("meta") or {}),
                       str(_meta_first(d.get("meta") or {},
                                       "last_verified") or "")),
        reverse=True)
    prime_docs = prime_docs[:PRIME_DOCS_MAX]
    return {"top_use": top_use, "recent_verified": recent_verified,
            "prime_docs": prime_docs}


def _bank_hint_keys(entry: dict, cap: int = 4) -> list[str]:
    """Keys for the prime one-liner: highest use_count first, then most
    recently verified, then key order — the 'top keys hint'."""
    docs = entry.get("active_docs") or []
    if not docs:
        return []
    ranked = sorted(
        docs,
        key=lambda d: (_uc(d.get("meta") or {}),
                       str(_meta_first(d.get("meta") or {},
                                       "last_verified") or ""),
                       _doc_key(d)),
        reverse=True)
    return [_doc_key(d) for d in ranked[:cap] if _doc_key(d)]


def render_digest(instance: str, entries: list[dict],
                  sigs: dict[str, dict], generated: str) -> tuple[str, str]:
    """Returns (full_markdown, prime_block)."""
    today = generated[:10]
    # Prime block — budgeted. Standing guidance first (it must survive
    # the cap), then per-bank one-liners in priority order. Banks that
    # don't fit collapse into a trailing 'also searchable' line so the
    # model still knows they exist.
    p_lines: list[str] = []
    guidance: list[tuple[int, str]] = []
    for e in entries:
        for d in sigs[e["name"]]["prime_docs"]:
            body = str(d.get("contentMd") or d.get("content_md") or "")
            body = " ".join(body.split())[:PRIME_FACT_CHARS]
            if body:
                guidance.append((_uc(d.get("meta") or {}), body))
    guidance.sort(key=lambda t: t[0], reverse=True)
    if guidance:
        # Bound the section so the bank index below always gets room.
        # Rules past the budget stay prime:true in their banks — they
        # just don't ride the prime block (lowest use_count drops first).
        g_lines = ["Standing rules — apply directly, do not re-look-up:"]
        g_used = len(g_lines[0]) + 1
        for _uc_v, b in guidance[:PRIME_DOCS_MAX]:
            line = f"- {b}"
            if len(g_lines) > 1 and g_used + len(line) + 1 > GUIDANCE_BUDGET:
                break
            g_lines.append(line)
            g_used += len(line) + 1
        p_lines += g_lines
    p_lines.append(
        "Memory index — banks searchable via ada_memory_search "
        "(bank=<name>; keys are doc keys):")
    # Priority: writable memory banks first (they hold Ada's own
    # memories), biggest stores first — the prime budget fits only a
    # handful of one-liners, so the important banks must come first.
    # Read-only reference banks follow, then overflow collapses into a
    # rollup line.
    ordered = sorted(
        entries,
        key=lambda e: (not e["writable"], -(e.get("total") or 0),
                       e["name"]))
    # Banks sharing one collection (personal vs personal-tony on
    # instance tony) collapse to a single line — same docs, same keys.
    by_coll: dict[str, dict] = {}
    for e in ordered:
        cur = by_coll.get(e["collection"])
        if cur is None:
            by_coll[e["collection"]] = dict(e, _names=[e["name"]])
        else:
            cur["_names"].append(e["name"])
            if cur["total"] is None:
                cur["total"] = e.get("total")
            cur["whale"] = cur["whale"] or e["whale"]
            cur["writable"] = cur["writable"] or e["writable"]
            if not cur.get("active_docs") and e.get("active_docs"):
                cur["active_docs"] = e["active_docs"]
    merged = list(by_coll.values())
    merged.sort(key=lambda e: (not e["writable"], -(e.get("total") or 0),
                               e["_names"][0]))
    bank_lines: list[tuple[str, str]] = []
    for e in merged:
        label = ", ".join(e["_names"])
        n = e.get("total")
        if e["whale"]:
            n_s = f"{n:,} docs" if n is not None else "large bank"
            bank_lines.append(
                (label, f"- {label} — {n_s} (search by topic)"))
            continue
        ndocs = len(e.get("active_docs") or [])
        total_s = f"{n:,}" if n is not None else str(ndocs)
        line = f"- {label} — {total_s} docs"
        keys = _bank_hint_keys(e)
        if keys:
            line += " — " + ", ".join(keys)
        bank_lines.append((label, line))
    # Reserve room for the rollup line, then fit bank lines under the
    # budget; whatever doesn't fit is named in the rollup.
    rollup_reserve = 220
    used = sum(len(l) + 1 for l in p_lines)
    budget = max(200, PRIME_BUDGET - rollup_reserve)
    overflow: list[str] = []
    for name, line in bank_lines:
        if used + len(line) + 1 > budget:
            overflow.append(name)
            continue
        p_lines.append(line)
        used += len(line) + 1
    if overflow:
        # Recount omitted names from what actually landed (a bank line
        # that didn't fit is omitted even if a later shorter one did).
        shown = {name for name, line in bank_lines
                 if line in set(p_lines)}
        omitted = [n for n, _l in bank_lines if n not in shown]
        # Fit as many omitted names as the reserve allows before the
        # "+N more" tail — every named bank is searchable by name, so
        # naming beats counting when the reserve has room.
        fitted: list[str] = []
        for n in omitted:
            cand = ", ".join(fitted + [n])
            if len("- also searchable: " + cand) + 24 > rollup_reserve:
                break
            fitted.append(n)
        rest = len(omitted) - len(fitted)
        if fitted:
            rollup = "- also searchable: " + ", ".join(fitted)
            if rest:
                rollup += f" +{rest} more"
        else:
            rollup = f"- also searchable: +{rest} more"
        p_lines.append(rollup)
    prime_block = "\n".join(p_lines)
    if len(prime_block) > PRIME_BUDGET + 200:
        # Hard ceiling — cut at a line boundary, keep a truncation note.
        cut = prime_block.rfind("\n", 0, PRIME_BUDGET + 200)
        prime_block = prime_block[:cut] + "\n- … (index truncated)"

    # Full doc — detail sections for ops-plane FTS/audit/rollup.
    lines = [
        f"# memory-digest — {instance} — {today}",
        "",
        "<!-- prime -->",
        prime_block,
        "<!-- /prime -->",
        "",
        "## top facts by use_count",
        "",
    ]
    all_use = sorted(
        (d for e in entries for d in sigs[e["name"]]["top_use"]),
        key=lambda d: _uc(d.get("meta") or {}), reverse=True)[:TOP_USE * 2]
    bank_of = {id(d): e["name"] for e in entries
               for d in (e.get("active_docs") or [])}
    if all_use:
        for d in all_use:
            uc = _uc(d.get("meta") or {})
            subj = _meta_first(d.get("meta") or {}, "subject") or ""
            lines.append(
                f"- {bank_of.get(id(d), '?')}/{_doc_key(d)} — "
                f"use_count={uc}" + (f" — {subj}" if subj else ""))
    else:
        lines.append("_none yet — use_count accumulates via recall_")
    lines += ["", "## recent changes", ""]
    recent = []
    for e in entries:
        for d in e.get("active_docs") or []:
            try:
                ts = float(d.get("updatedAt") or 0)
            except (TypeError, ValueError):
                ts = 0.0
            recent.append((ts, e["name"], _doc_key(d)))
    recent.sort(reverse=True)
    if recent:
        for ts, bname, key in recent[:10]:
            stamp = (datetime.fromtimestamp(ts, timezone.utc).date().isoformat()
                     if ts else "?")
            lines.append(f"- {bname}/{key} — {stamp}")
    else:
        lines.append("_no listed banks_")
    lines += ["", "## bank detail", ""]
    for e in ordered:
        sig = sigs[e["name"]]
        n = e.get("total")
        head = f"### {e['name']} — " + (
            f"{n:,} docs" if n is not None else "? docs")
        if e["whale"]:
            head += " (whale — listing skipped)"
        elif not e["writable"]:
            head += " (read-only)"
        lines.append(head)
        if e["whale"]:
            lines.append("")
            continue
        docs = e.get("active_docs") or []
        keys = [_doc_key(d) for d in docs if _doc_key(d)]
        shown = keys[:KEY_CAP]
        key_line = ", ".join(shown)
        if len(keys) > KEY_CAP:
            key_line += f", … ({len(keys) - KEY_CAP} more — truncated)"
        lines.append(f"- active: {len(docs)}")
        if shown:
            lines.append(f"- keys: {key_line}")
        rv = [f"{_doc_key(d)}({_meta_first(d.get('meta') or {}, 'last_verified') or '?'})"
              for d in sig["recent_verified"][:TOP_RECENT]]
        if rv:
            lines.append("- recently verified: " + ", ".join(rv))
        lines.append("")
    full = "\n".join(lines).rstrip() + "\n"
    return full, prime_block


def promote_candidates(entry: dict) -> list[tuple[dict, str]]:
    """(doc, reason) pairs eligible for auto-prime on a writable bank."""
    if not entry.get("writable") or entry.get("whale"):
        return []
    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=PROMOTE_RECENT_DAYS)).isoformat()
    out = []
    for d in entry.get("active_docs") or []:
        meta = d.get("meta") or {}
        if str(_meta_first(meta, "prime") or "") == "true":
            continue  # already primed (manual or auto) — leave alone
        uc = _uc(meta)
        lv = str(_meta_first(meta, "last_verified") or "")
        if uc >= PROMOTE_UC:
            out.append((d, f"use_count>={PROMOTE_UC}"))
        elif lv >= cutoff and uc >= PROMOTE_MIN_UC:
            out.append((d, f"verified<={PROMOTE_RECENT_DAYS}d+use_count>={PROMOTE_MIN_UC}"))
    out.sort(key=lambda t: (_uc(t[0].get("meta") or {}), _doc_key(t[0])),
             reverse=True)
    return out[:PROMOTE_MAX_PER_BANK]


def run_promote(entries: list[dict], apply: bool,
                demote: bool) -> dict:
    """Arm 3: bounded meta.prime flips. Returns a summary dict."""
    summary = {"promoted": [], "demoted": [], "dry_run": not apply}
    for e in entries:
        if e.get("whale"):
            continue
        base = e["plane"]
        coll = e["collection"]
        if not e.get("writable"):
            continue
        if demote:
            for d in e.get("active_docs") or []:
                meta = d.get("meta") or {}
                if (str(_meta_first(meta, "prime_auto") or "") == "true"
                        and str(_meta_first(meta, "prime") or "") == "true"):
                    key = _doc_key(d)
                    if apply:
                        fresh = get_doc(base, coll, key) or d
                        m = dict(fresh.get("meta") or meta)
                        m["prime"] = ["false"]
                        m["prime_auto"] = ["false"]
                        m["prime_reason"] = ["demoted"]
                        add_doc(base, coll, key,
                                fresh.get("contentMd")
                                or fresh.get("content_md") or "",
                                m)
                    summary["demoted"].append(f"{e['name']}/{key}")
                    print(f"prime {'demote' if apply else 'would-demote'} "
                          f"bank={e['name']} key={key} reason=auto-flag")
            continue
        for d, reason in promote_candidates(e):
            key = _doc_key(d)
            summary["promoted"].append(f"{e['name']}/{key}")
            print(f"prime {'promote' if apply else 'would-promote'} "
                  f"bank={e['name']} key={key} reason={reason}")
            if not apply:
                continue
            fresh = get_doc(base, coll, key)
            if fresh is None:
                print(f"  ! promote: {coll}/{key} vanished", file=sys.stderr)
                continue
            m = dict(fresh.get("meta") or {})
            m["prime"] = ["true"]
            m["prime_auto"] = ["true"]
            m["prime_reason"] = [reason]
            m["prime_at"] = [datetime.now(timezone.utc)
                             .date().isoformat()]
            add_doc(base, coll, key,
                    fresh.get("contentMd") or fresh.get("content_md") or "",
                    m)
    return summary


def write_digest(instance: str, content_md: str, n_banks: int,
                 errors: list[str]) -> bool:
    coll = f"{DIGEST_COLLECTION_PREFIX}{instance}"
    from backend.mddb_planes import MDDB_OPS_URL
    base = plane_base_for(coll, default=MDDB_OPS_URL)
    meta = {
        "kind": [DIGEST_KIND],
        "instance": [instance],
        "status": ["active"],
        "generated_at": [datetime.now(timezone.utc).isoformat()],
        "banks": [str(n_banks)],
    }
    if errors:
        meta["errors"] = ["; ".join(errors)[:500]]
    res = add_doc(base, coll, DIGEST_KEY, content_md, meta)
    return res is not None


def process_instance(instance: str, banks_file: str,
                     stats_cache: dict[str, dict[str, int]],
                     do_promote: bool, apply: bool, demote: bool) -> bool:
    entries, errors = collect_bank(banks_file, instance, stats_cache)
    if not entries:
        print(f"[{instance}] no banks resolved"
              + (f" — errors: {'; '.join(errors)}" if errors else ""))
        return False
    sigs = {e["name"]: bank_signals(e) for e in entries}
    generated = datetime.now(timezone.utc).isoformat()
    full, prime_block = render_digest(instance, entries, sigs, generated)
    ok = write_digest(instance, full, len(entries), errors)
    n_listed = sum(1 for e in entries if not e["whale"])
    print(f"[{instance}] digest {'written' if ok else 'FAILED'} — "
          f"{len(entries)} banks ({n_listed} listed, "
          f"{len(entries) - n_listed} whale), "
          f"prime block {len(prime_block)} chars")
    if do_promote:
        summary = run_promote(entries, apply=apply, demote=demote)
        print(f"[{instance}] promote: {len(summary['promoted'])} "
              f"{'applied' if apply else 'dry-run'}, "
              f"{len(summary['demoted'])} demoted")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--instance", action="append", dest="instances",
                    help="instance id (repeatable); default ADA_INSTANCE_ID")
    ap.add_argument("--all", action="store_true",
                    help="every instance named in the banks registry")
    ap.add_argument("--banks-file", default=os.environ.get(
        "ADA_MEMORY_BANKS_FILE", DEFAULT_BANKS_FILE))
    ap.add_argument("--promote", action="store_true",
                    help="run the arm-3 auto-prime pass (dry-run unless "
                         "--apply)")
    ap.add_argument("--apply", action="store_true",
                    help="actually write prime flags (promote)")
    ap.add_argument("--demote", action="store_true",
                    help="reverse auto-promotions (prime_auto=true only)")
    ap.add_argument("--stats-cache", default="",
                    help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.all:
        instances = discover_instances(args.banks_file)
    elif args.instances:
        instances = args.instances
    else:
        inst = os.environ.get("ADA_INSTANCE_ID", "").strip()
        if not inst:
            ap.error("no --instance/--all and ADA_INSTANCE_ID unset")
        instances = [inst]
    if not instances:
        print("no instances resolved", file=sys.stderr)
        return 1

    stats_cache: dict[str, dict[str, int]] = {}
    ok_all = True
    for inst in instances:
        t0 = time.time()
        ok = process_instance(inst, args.banks_file, stats_cache,
                              do_promote=args.promote, apply=args.apply,
                              demote=args.demote)
        ok_all = ok_all and ok
        print(f"[{inst}] done in {time.time() - t0:.1f}s")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
