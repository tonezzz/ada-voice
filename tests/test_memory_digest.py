"""Unit tests for scripts/ada/memory_digest.py (ADA-3052 arms 2+3).

No network: plane_stats/list_docs/get_doc/add_doc are patched; render,
promote-candidate, discovery and collect_bank logic run on synthetic
fixtures shaped like real bank listings.
"""
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

MOD = (Path(__file__).resolve().parents[1]
       / "scripts" / "ada" / "memory_digest.py")


def _load():
    spec = importlib.util.spec_from_file_location("ada_memory_digest", MOD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


md = _load()


def _doc(key, uc=0, prime=None, lv=None, body="fact body", status="active"):
    meta = {"status": [status]}
    if uc:
        meta["use_count"] = [str(uc)]
    if prime is not None:
        meta["prime"] = [str(prime).lower()]
    if lv:
        meta["last_verified"] = [lv]
    return {"key": key, "contentMd": body, "meta": meta}


def _entry(name, coll, docs, writable=True, total=None, whale=False):
    return {"name": name, "collection": coll, "plane": "http://x/v1",
            "writable": writable, "title": name, "total": total,
            "active_docs": docs, "whale": whale}


class RenderTests(unittest.TestCase):
    def test_shared_collection_merges_to_one_line(self):
        # personal + personal-tony share ada-ha-bank-personal-tony on
        # instance tony — the prime index must not list the same docs
        # twice under two names.
        docs = [_doc("personal/foo", uc=9, body="foo fact")]
        e1 = _entry("personal", "ada-ha-bank-personal-tony", docs)
        e2 = _entry("personal-tony", "ada-ha-bank-personal-tony", docs)
        sigs = {e["name"]: md.bank_signals(e) for e in (e1, e2)}
        _full, prime = md.render_digest(
            "tony", [e1, e2], sigs, "2026-12-24T00:00:00+00:00")
        self.assertIn("personal, personal-tony", prime)
        self.assertEqual(prime.count("ada-ha-bank-personal-tony"), 0)

    def test_whale_bank_renders_search_by_topic(self):
        e = _entry("devin-handoff", "ada-ha-bank-devin-handoff", None,
                   writable=False, total=245993, whale=True)
        sigs = {e["name"]: md.bank_signals(e)}
        _full, prime = md.render_digest(
            "tony", [e], sigs, "2026-12-24T00:00:00+00:00")
        self.assertIn("245,993 docs (search by topic)", prime)

    def test_prime_block_has_markers_and_budget(self):
        entries = []
        for i in range(30):
            docs = [_doc(f"b{i}/k{j}", uc=j) for j in range(5)]
            entries.append(_entry(f"bank{i:02d}", f"ada-ha-bank-b{i}", docs))
        sigs = {e["name"]: md.bank_signals(e) for e in entries}
        full, prime = md.render_digest(
            "tony", entries, sigs, "2026-12-24T00:00:00+00:00")
        self.assertIn("<!-- prime -->", full)
        self.assertIn("<!-- /prime -->", full)
        self.assertLessEqual(len(prime), md.PRIME_BUDGET + 200)
        # Overflow must collapse into the rollup line, not silently drop.
        self.assertIn("also searchable:", prime)

    def test_standing_rules_sorted_by_use_count(self):
        prime_docs = [
            _doc("a/low", uc=1, prime="true", body="low signal rule"),
            _doc("a/high", uc=99, prime="true", body="high signal rule"),
        ]
        e = _entry("general", "ada-ha-bank-general", prime_docs)
        sigs = {e["name"]: md.bank_signals(e)}
        _full, prime = md.render_digest(
            "tony", [e], sigs, "2026-12-24T00:00:00+00:00")
        self.assertIn("Standing rules", prime)
        self.assertLess(prime.index("high signal rule"),
                        prime.index("low signal rule"))

    def test_guidance_budget_preserves_bank_index(self):
        # Regression 2026-12-24: six ~160-char prime facts consumed the
        # whole prime budget and the bank index collapsed to its header
        # + a truncation note. The guidance section is now bounded so
        # bank one-liners always get room.
        long_body = "x" * 400
        prime_docs = [
            _doc(f"g/r{i}", uc=100 - i, prime="true", body=long_body)
            for i in range(md.PRIME_DOCS_MAX)
        ]
        bank_docs = [_doc("personal/k1", uc=5, body="a fact")]
        e1 = _entry("general", "ada-ha-bank-general", prime_docs)
        e2 = _entry("personal", "ada-ha-bank-personal", bank_docs)
        sigs = {e["name"]: md.bank_signals(e) for e in (e1, e2)}
        _full, prime = md.render_digest(
            "tony", [e1, e2], sigs, "2026-12-24T00:00:00+00:00")
        idx = prime.index("Memory index")
        # At least one bank one-liner must land after the index header —
        # not just the header itself or the truncation marker.
        after = prime[idx:]
        self.assertIn("personal", after)
        self.assertIn("docs", after)
        self.assertLessEqual(len(prime), md.PRIME_BUDGET + 200)


class PromoteTests(unittest.TestCase):
    def test_thresholds_and_caps(self):
        today = datetime.now(timezone.utc).date().isoformat()
        old = (datetime.now(timezone.utc).date()
               - timedelta(days=30)).isoformat()
        docs = [
            _doc("b/uc10", uc=10),                                  # promote
            _doc("b/recent", uc=3, lv=today),                      # promote
            _doc("b/oldlow", uc=3, lv=old),                        # no
            _doc("b/primed", uc=50, prime="true"),                 # skip
            _doc("b/uc2", uc=2),                                   # no
        ]
        e = _entry("general", "ada-ha-bank-general", docs)
        cands = md.promote_candidates(e)
        keys = {md._doc_key(d) for d, _r in cands}
        self.assertEqual(keys, {"b/uc10", "b/recent"})
        reasons = {md._doc_key(d): r for d, r in cands}
        self.assertIn("use_count>=10", reasons["b/uc10"])
        self.assertIn("verified<=7d", reasons["b/recent"])

    def test_non_writable_and_whale_skipped(self):
        docs = [_doc("x/k", uc=99)]
        self.assertEqual(md.promote_candidates(
            _entry("ro", "c1", docs, writable=False)), [])
        self.assertEqual(md.promote_candidates(
            _entry("whale", "c2", docs, whale=True)), [])

    def test_per_bank_cap(self):
        docs = [_doc(f"b/k{i}", uc=100 - i) for i in range(50)]
        e = _entry("general", "ada-ha-bank-general", docs)
        self.assertEqual(len(md.promote_candidates(e)),
                         md.PROMOTE_MAX_PER_BANK)


class DiscoverTests(unittest.TestCase):
    def test_discovers_instances_and_readonly(self):
        spec = {"banks": {
            "a": {"instances": ["tony", "michael"]},
            "b": {"instances": ["tony"],
                  "instances_readonly": {"dev": "ada-ha-bank-x"}},
        }}
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False) as f:
            json.dump(spec, f)
            path = f.name
        try:
            self.assertEqual(
                md.discover_instances(path), ["dev", "michael", "tony"])
        finally:
            Path(path).unlink()


class CollectBankTests(unittest.TestCase):
    def _banks_file(self):
        spec = {"banks": {
            "general": {
                "title": "General", "scope": "shared",
                "instances": ["tony"], "mddb_collection": "ada-ha-bank-general",
                "kinds": ["fact"], "writable": True,
                "write_policy": "confirmed", "allowed_tools": [],
                "status": "active",
            },
            "home": {
                "title": "Home", "scope": "shared",
                "instances": ["tony"], "mddb_collection": "ada-ha-bank-home",
                "kinds": ["fact"], "writable": False,
                "write_policy": "confirmed", "allowed_tools": [],
                "status": "active",
            },
        }}
        f = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False)
        json.dump(spec, f)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def test_collect_marks_whale_and_filters_inactive(self):
        path = self._banks_file()
        docs_general = [_doc("general/k1"), _doc("general/k2",
                                              status="draft")]
        with mock.patch.object(md, "plane_stats",
                               return_value={"ada-ha-bank-general": 2,
                                             "ada-ha-bank-home": 1}), \
             mock.patch.object(md, "list_docs",
                               side_effect=lambda base, coll, limit:
                               docs_general if "general" in coll
                               else [_doc("home/h1")]):
            entries, errors = md.collect_bank(path, "tony", {})
        self.assertEqual(errors, [])
        by_name = {e["name"]: e for e in entries}
        # draft doc filtered out of active_docs
        self.assertEqual([md._doc_key(d) for d in
                          by_name["general"]["active_docs"]],
                         ["general/k1"])
        self.assertTrue(by_name["general"]["writable"])
        self.assertFalse(by_name["home"]["writable"])

    def test_collect_whale_gate_skips_listing(self):
        path = self._banks_file()
        with mock.patch.object(md, "plane_stats",
                               return_value={"ada-ha-bank-general": 99999,
                                             "ada-ha-bank-home": 1}), \
             mock.patch.object(md, "list_docs") as ld:
            entries, _errors = md.collect_bank(path, "tony", {})
        by_name = {e["name"]: e for e in entries}
        self.assertTrue(by_name["general"]["whale"])
        self.assertIsNone(by_name["general"]["active_docs"])
        # whale banks never reach list_docs
        self.assertFalse(any("general" in str(c) for c in
                             [call.args[1] for call in ld.call_args_list]))


if __name__ == "__main__":
    unittest.main()
