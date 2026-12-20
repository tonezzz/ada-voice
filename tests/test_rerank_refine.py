import asyncio
import os
import unittest
from unittest.mock import patch

from backend import rerank_refine
from backend.memory_ops import memory_search
from tests.scenario_engine import FakeMddb, build_registry


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeRerankClient:
    """Stands in for httpx.AsyncClient — returns scripted /rerank scores
    and records the doc texts it was asked to score."""

    def __init__(self, scores=None, fail=False, **_kwargs):
        self.scores = scores
        self.fail = fail
        self.payloads = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def post(self, url, json=None, **_kwargs):
        self.payloads.append((url, json))
        if self.fail:
            raise RuntimeError("synthetic rerank failure")
        n = len((json or {}).get("docs") or [])
        scores = self.scores if self.scores is not None else [
            float(n - i) for i in range(n)]
        return FakeResponse({"scores": scores})


def _env(**extra):
    env = {
        "ADA_RERANK_REFINE_ENABLED": "1",
        "ADA_RERANK_URL": "http://reranker:11555",
        "ADA_RERANK_TOKEN": "tok",
        "ADA_RERANK_TTL_S": "900",
        "ADA_RERANK_TIMEOUT_S": "5",
    }
    env.update(extra)
    return patch.dict(os.environ, env)


class RerankRefineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rerank_refine._tasks.clear()
        rerank_refine._inflight.clear()
        rerank_refine._store.clear()
        rerank_refine._sem = None
        rerank_refine._sem_loop = None

    def tearDown(self):
        rerank_refine._tasks.clear()
        rerank_refine._inflight.clear()
        rerank_refine._store.clear()
        rerank_refine._sem = None
        rerank_refine._sem_loop = None

    def _mddb_with_docs(self):
        mddb = FakeMddb()
        registry = build_registry("tony")
        bank = registry.bank("general")
        return mddb, registry, bank

    async def _seed(self, mddb, bank):
        for i, text in enumerate(
                ["alpha memory fact", "beta memory fact",
                 "gamma memory fact"]):
            await mddb.add_document(
                bank.mddb_collection, f"general/doc{i}", "en", text,
                {"status": ["active"], "kind": ["fact"]})

    async def test_disabled_by_default(self):
        mddb, registry, bank = self._mddb_with_docs()
        await self._seed(mddb, bank)
        with patch.dict(os.environ, {"ADA_RERANK_REFINE_ENABLED": "0"}):
            result = await memory_search(
                mddb, registry, "general", "memory fact", limit=5)
            await asyncio.sleep(0)
        self.assertFalse(result.get("reranked"))
        self.assertEqual(rerank_refine.lookup(
            "memory fact", [bank.name], None, "tony", 5), None)

    async def test_refined_result_served_on_repeat_query(self):
        mddb, registry, bank = self._mddb_with_docs()
        await self._seed(mddb, bank)
        client = FakeRerankClient(scores=[0.1, 0.9, 0.5])

        def client_factory(**kwargs):
            return client

        with _env(), patch(
            "backend.rerank_refine.httpx.AsyncClient",
            side_effect=client_factory,
        ):
            first = await memory_search(
                mddb, registry, "general", "memory fact", limit=2)
            self.assertFalse(first.get("reranked"))
            # Let the background refine finish.
            for _ in range(50):
                await asyncio.sleep(0.01)
                if rerank_refine._store:
                    break
            self.assertTrue(rerank_refine._store)

            second = await memory_search(
                mddb, registry, "general", "  MEMORY   fact ", limit=2)
        self.assertTrue(second.get("reranked"))
        self.assertIn("refined_age_s", second)
        # Rerank promoted doc1 (score 0.9) to the top.
        self.assertEqual(second["hits"][0]["key"], "general/doc1")
        self.assertEqual(second["hits"][0]["rerank_score"], 0.9)
        # The rerank request carried the deep pool, not just top-k.
        _url, payload = client.payloads[0]
        self.assertEqual(_url, "http://reranker:11555/rerank")
        self.assertGreaterEqual(len(payload["docs"]), 3)

    async def test_rerank_failure_leaves_dense_path_untouched(self):
        mddb, registry, bank = self._mddb_with_docs()
        await self._seed(mddb, bank)

        def client_factory(**kwargs):
            return FakeRerankClient(fail=True)

        with _env(), patch(
            "backend.rerank_refine.httpx.AsyncClient",
            side_effect=client_factory,
        ):
            first = await memory_search(
                mddb, registry, "general", "memory fact", limit=2)
            for _ in range(50):
                await asyncio.sleep(0.01)
                if not rerank_refine._inflight:
                    break
            second = await memory_search(
                mddb, registry, "general", "memory fact", limit=2)
        self.assertFalse(first.get("reranked"))
        self.assertFalse(second.get("reranked"))
        self.assertEqual(second["count"], first["count"])
        self.assertFalse(rerank_refine._store)

    async def test_cache_key_isolates_person_scope(self):
        mddb, registry, bank = self._mddb_with_docs()
        await self._seed(mddb, bank)
        client = FakeRerankClient(scores=[0.9, 0.1, 0.5])

        def client_factory(**kwargs):
            return client

        with _env(), patch(
            "backend.rerank_refine.httpx.AsyncClient",
            side_effect=client_factory,
        ):
            await memory_search(
                mddb, registry, "general", "memory fact", limit=2,
                person_entity="person.kk")
            for _ in range(50):
                await asyncio.sleep(0.01)
                if rerank_refine._store:
                    break
            # Same query+bank but a different speaker must NOT see it.
            other = await memory_search(
                mddb, registry, "general", "memory fact", limit=2,
                person_entity="person.tony")
        self.assertFalse(other.get("reranked"))

    async def test_expired_entry_falls_back_to_dense(self):
        mddb, registry, bank = self._mddb_with_docs()
        await self._seed(mddb, bank)
        client = FakeRerankClient()

        def client_factory(**kwargs):
            return client

        with _env(ADA_RERANK_TTL_S="0.05"), patch(
            "backend.rerank_refine.httpx.AsyncClient",
            side_effect=client_factory,
        ):
            await memory_search(
                mddb, registry, "general", "memory fact", limit=2)
            for _ in range(50):
                await asyncio.sleep(0.01)
                if rerank_refine._store:
                    break
            await asyncio.sleep(0.08)
            again = await memory_search(
                mddb, registry, "general", "memory fact", limit=2)
        self.assertFalse(again.get("reranked"))


if __name__ == "__main__":
    unittest.main()
