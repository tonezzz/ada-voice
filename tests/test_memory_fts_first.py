"""FTS-first memory_search mode (MEM-3016) — unit tests for the bm25f
leg, score normalization, RRF fallback merge, and the env-gated mode
switch. Bench evidence: tests/bench/memory_recall_bench.py --arm
fts-first (recall@5 0.885, p50 ~60ms vs vector 0.673 / ~2.7s)."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from backend import memory_ops
from backend.memory_banks import MemoryBankRegistry


def _registry(instance="test"):
    spec = {
        "banks": {
            "general": {
                "scope": "shared",
                "instances": [instance],
                "mddb_collection": "bank-general",
                "writable": True,
                "status": "active",
            },
            "home": {
                "scope": "shared",
                "instances": [instance],
                "mddb_collection": "bank-home",
                "writable": True,
                "status": "active",
            },
        }
    }
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(spec, f)
        path = f.name
    reg = MemoryBankRegistry(path=path, instance=instance)
    Path(path).unlink()
    return reg


def _doc(key, score=None, content="some memory content"):
    d = {"key": key, "contentMd": content,
         "meta": {"status": ["active"], "kind": ["note"]}}
    if score is not None:
        d["score"] = score
    return d


class FtsNormTests(unittest.TestCase):
    def test_threshold_maps_to_recall_gate(self):
        # _fts_norm(ADA_FTS_FIRST_THR) == 0.6 — the confident gate and the
        # session-recall gate stay aligned on the 0-1 scale.
        self.assertAlmostEqual(
            memory_ops._fts_norm(memory_ops.ADA_FTS_FIRST_THR), 0.6, places=5)

    def test_monotonic_and_bounded(self):
        self.assertEqual(memory_ops._fts_norm(0), 0.0)
        self.assertEqual(memory_ops._fts_norm(None), 0.0)
        lo = memory_ops._fts_norm(1.0)
        hi = memory_ops._fts_norm(30.0)
        self.assertLess(lo, hi)
        self.assertLess(hi, 1.0)


class RrfMergeTests(unittest.TestCase):
    def test_fuses_and_keeps_best_absolute_score(self):
        vec = [_doc("a", 0.9), _doc("b", 0.5)]
        fts = [_doc("b", 0.8), _doc("c", 0.7)]
        merged = memory_ops._rrf_merge([vec, fts])
        by_key = {d["key"]: d for d in merged}
        # 'b' appears in both lists -> highest fused rank
        self.assertEqual(merged[0]["key"], "b")
        self.assertAlmostEqual(by_key["b"]["_rrf"],
                               1 / 61 + 1 / 62, places=5)
        # score = best absolute leg score (0.8 fts_norm > 0.5 vec)
        self.assertEqual(by_key["b"]["score"], 0.8)
        self.assertEqual(by_key["a"]["score"], 0.9)
        self.assertEqual(by_key["c"]["score"], 0.7)


class BankDocsFtsTests(unittest.IsolatedAsyncioTestCase):
    async def test_normalizes_scores_and_keeps_raw(self):
        mddb = AsyncMock()
        mddb.is_ops_routed = lambda c: False
        mddb.fts_search = AsyncMock(return_value=[
            _doc("k1", 10.0), _doc("k2", 2.0)])
        reg = _registry()
        bank = reg.bank("general")
        docs, deg = await memory_ops._bank_docs_fts(
            mddb, bank, "q", 5, False)
        self.assertFalse(deg)
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[0]["_fts_raw"], 10.0)
        self.assertAlmostEqual(docs[0]["score"],
                               memory_ops._fts_norm(10.0))
        mddb.vector_search.assert_not_called()

    async def test_ops_routed_uses_degraded_listing(self):
        mddb = AsyncMock()
        mddb.is_ops_routed = lambda c: True
        mddb.search_documents = AsyncMock(return_value=[])
        reg = _registry()
        bank = reg.bank("general")
        await memory_ops._bank_docs_fts(mddb, bank, "q", 5, False)
        mddb.fts_search.assert_not_called()

    async def test_fts_failure_falls_back_to_vector_path(self):
        mddb = AsyncMock()
        mddb.is_ops_routed = lambda c: False
        mddb.fts_search = AsyncMock(return_value=None)
        mddb.vector_search = AsyncMock(return_value=[_doc("v", 0.7)])
        reg = _registry()
        bank = reg.bank("general")
        docs, deg = await memory_ops._bank_docs_fts(
            mddb, bank, "q", 5, False)
        self.assertFalse(deg)
        self.assertEqual(docs[0]["key"], "v")

    async def test_duck_typed_client_without_fts_falls_back(self):
        class OldClient:
            def __init__(self):
                self.is_ops_routed = lambda c: False
                self.vector_search = AsyncMock(return_value=[_doc("v", 0.6)])
                self.search_documents = AsyncMock(return_value=[])
        mddb = OldClient()
        reg = _registry()
        bank = reg.bank("general")
        docs, _deg = await memory_ops._bank_docs_fts(
            mddb, bank, "q", 5, False)
        self.assertEqual(docs[0]["key"], "v")


class FtsFirstModeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._old_mode = memory_ops.ADA_MEMORY_SEARCH_MODE
        self._old_thr = memory_ops.ADA_FTS_FIRST_THR
        self._old_budget = memory_ops.ADA_FTS_FIRST_VECTOR_BUDGET_S
        memory_ops.ADA_MEMORY_SEARCH_MODE = "fts-first"
        memory_ops.ADA_FTS_FIRST_THR = 5.0
        memory_ops.ADA_FTS_FIRST_VECTOR_BUDGET_S = 5.0

    def tearDown(self):
        memory_ops.ADA_MEMORY_SEARCH_MODE = self._old_mode
        memory_ops.ADA_FTS_FIRST_THR = self._old_thr
        memory_ops.ADA_FTS_FIRST_VECTOR_BUDGET_S = self._old_budget

    def _mddb(self, fts_docs, vec_docs):
        mddb = AsyncMock()
        mddb.is_ops_routed = lambda c: False
        # side_effect: each collection gets fresh dicts — a shared
        # return_value would let bank 2 re-normalize bank 1's scores
        mddb.fts_search = AsyncMock(
            side_effect=lambda **kw: [dict(d) for d in (fts_docs or [])])
        mddb.vector_search = AsyncMock(
            side_effect=lambda **kw: [dict(d) for d in (vec_docs or [])])
        mddb.search_documents = AsyncMock(return_value=[])
        mddb.update_document = AsyncMock(return_value={})
        return mddb

    async def test_confident_skips_vector_leg(self):
        # raw bm25f 12 -> norm ~0.78 >= thr gate -> no vector call at all
        mddb = self._mddb([_doc("k1", 12.0)], [_doc("v", 0.9)])
        out = await memory_ops.memory_search(
            mddb, _registry(), "all", "gate remote", limit=5)
        self.assertTrue(out["fts_first_confident"])
        self.assertEqual(out["search_mode"], "fts-first")
        self.assertEqual(out["hits"][0]["key"], "k1")
        # score is normalized to the 0-1 gate band, not raw bm25f
        self.assertAlmostEqual(out["hits"][0]["score"],
                               memory_ops._fts_norm(12.0))
        mddb.vector_search.assert_not_called()

    async def test_weak_fts_falls_back_to_vector_and_fuses(self):
        # raw 1.0 < thr 5.0 -> phase 2 vector + RRF merge
        mddb = self._mddb([_doc("f", 1.0)], [_doc("v", 0.8)])
        out = await memory_ops.memory_search(
            mddb, _registry(), "all", "obscure thing", limit=5)
        self.assertFalse(out["fts_first_confident"])
        mddb.vector_search.assert_called()
        keys = {h["key"] for h in out["hits"]}
        self.assertEqual(keys, {"f", "v"})

    async def test_single_bank_confident_path(self):
        mddb = self._mddb([_doc("only", 9.0)], [])
        out = await memory_ops.memory_search(
            mddb, _registry(), "general", "espresso", limit=5)
        self.assertTrue(out["fts_first_confident"])
        self.assertEqual(out["hits"][0]["key"], "only")
        mddb.vector_search.assert_not_called()

    async def test_vector_timeout_serves_fts_hits_degraded(self):
        # Embed path wedged: phase-2 vector exceeds the budget -> the
        # phase-1 FTS hits still return (degraded) instead of the outer
        # 8s tool timeout emptying the whole search.
        memory_ops.ADA_FTS_FIRST_VECTOR_BUDGET_S = 0.05
        mddb = AsyncMock()
        mddb.is_ops_routed = lambda c: False
        mddb.fts_search = AsyncMock(
            side_effect=lambda **kw: [_doc("f1", 1.0)])

        async def _slow_vector(**kw):
            await asyncio.sleep(30)
            return []
        mddb.vector_search = AsyncMock(side_effect=_slow_vector)
        mddb.search_documents = AsyncMock(return_value=[])
        mddb.update_document = AsyncMock(return_value={})
        out = await memory_ops.memory_search(
            mddb, _registry(), "all", "weak fts query", limit=5)
        self.assertEqual(out["vector_leg"], "timeout")
        self.assertFalse(out["fts_first_confident"])
        self.assertTrue(out["degraded"])
        self.assertTrue(any(h["key"] == "f1" for h in out["hits"]))

    async def test_vector_mode_never_calls_fts(self):
        memory_ops.ADA_MEMORY_SEARCH_MODE = "vector"
        mddb = self._mddb([], [_doc("v", 0.7)])
        out = await memory_ops.memory_search(
            mddb, _registry(), "general", "x", limit=5)
        self.assertNotIn("search_mode", out)
        mddb.fts_search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
