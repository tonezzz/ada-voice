"""MEM-3128 — bank=all embeds the query once and fans the vector out.

The vector leg used to send N concurrent /v1/vector-search calls and
every plane embedded the query server-side — N embed-pool hits per
voice query (the shape that turned the 2026-12-22 pool outage into a
30min memory blackout). memory_ops now embeds once via embed-pool-shim
(_SharedQueryVector) and passes queryVector to every bank; mddb skips
its own embed when the vector is present. These tests pin: exactly one
embed call per search, the same vector on every bank, graceful
fallback on embed failure, lazy embed (never paid when the vector leg
isn't reached), and the hermetic gate that keeps test doubles on the
old per-call path."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from backend import memory_ops
from backend.mddb_client import MddbClient
from backend.memory_banks import MemoryBankRegistry


def _registry(instance="test", collections=("mem-bank-0", "mem-bank-1",
                                           "mem-bank-2")):
    banks = {
        f"bank{i}": {
            "scope": "shared",
            "instances": [instance],
            "mddb_collection": c,
            "writable": True,
            "status": "active",
        }
        for i, c in enumerate(collections)
    }
    spec = {"banks": banks}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(spec, f)
        path = f.name
    reg = MemoryBankRegistry(path=path, instance=instance)
    Path(path).unlink()
    return reg


def _doc(key, score=0.7):
    return {"key": key, "contentMd": "memory content",
            "meta": {"status": ["active"], "kind": ["note"]},
            "score": score}


class _Harness:
    """Common stubs: background hooks never fire, embed counter."""

    def __init__(self, test):
        self.test = test
        self.embed_calls = 0
        self.embed_result = [0.1, 0.2, 0.3]
        self._saved = {}

    def __enter__(self):
        for name in ("record_use_bg", "_schedule_bge_shadow",
                     "_schedule_rerank_refine", "_rerank_refined_hits"):
            self._saved[name] = getattr(memory_ops, name)
            if name == "_rerank_refined_hits":
                setattr(memory_ops, name, lambda *a, **k: None)
            else:
                setattr(memory_ops, name, lambda *a, **k: None)

        async def _fake_embed(q):
            self.embed_calls += 1
            return self.embed_result
        self._saved["_embed_query_pool"] = memory_ops._embed_query_pool
        memory_ops._embed_query_pool = _fake_embed
        return self

    def __exit__(self, *exc):
        for name, val in self._saved.items():
            setattr(memory_ops, name, val)
        return False


def _real_client():
    """A real MddbClient (passes the _single_embed_client gate) with
    its wire methods mocked — no HTTP leaves the process. Explicit
    base_url pins the client off the plane map."""
    mddb = MddbClient(base_url="http://127.0.0.1:9/v1")
    mddb.is_ops_routed = lambda c: False
    mddb.vector_search = AsyncMock(
        side_effect=lambda **kw: [_doc("v-" + kw["collection"])])
    mddb.search_documents = AsyncMock(return_value=[])
    mddb.update_document = AsyncMock(return_value={})
    return mddb


class SingleEmbedFanoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_bank_all_embeds_once_and_fans_vector(self):
        with _Harness(self) as h:
            mddb = _real_client()
            out = await memory_ops.memory_search(
                mddb, _registry(), "all", "where is the gate remote",
                limit=5)
        self.assertEqual(h.embed_calls, 1)
        self.assertEqual(mddb.vector_search.await_count, 3)
        vectors = {
            tuple(kw["query_vector"])
            for kw in (c.kwargs for c in mddb.vector_search.await_args_list)
        }
        self.assertEqual(vectors, {tuple(h.embed_result)})
        # query text still goes up — mddb needs it for pending-doc
        # matching and passage terms even with a supplied vector.
        for c in mddb.vector_search.await_args_list:
            self.assertEqual(c.kwargs["query"], "where is the gate remote")
        self.assertEqual(out["bank"], "all")
        self.assertFalse(out["degraded"])

    async def test_embed_failure_falls_back_to_server_side(self):
        with _Harness(self) as h:
            h.embed_result = None
            mddb = _real_client()
            out = await memory_ops.memory_search(
                mddb, _registry(), "all", "obscure query", limit=5)
        self.assertEqual(h.embed_calls, 1)
        for c in mddb.vector_search.await_args_list:
            self.assertNotIn("query_vector", c.kwargs)
        self.assertFalse(out["degraded"])

    async def test_listing_query_never_embeds(self):
        with _Harness(self) as h:
            mddb = _real_client()
            await memory_ops.memory_search(
                mddb, _registry(), "all", "*", limit=5)
        self.assertEqual(h.embed_calls, 0)
        mddb.vector_search.assert_not_called()

    async def test_single_bank_keeps_server_side_embed(self):
        # One bank = one embed either way — no client-side hop added.
        with _Harness(self) as h:
            mddb = _real_client()
            await memory_ops.memory_search(
                mddb, _registry(), "bank0", "single bank query", limit=5)
        self.assertEqual(h.embed_calls, 0)
        self.assertEqual(mddb.vector_search.await_count, 1)
        self.assertNotIn(
            "query_vector", mddb.vector_search.await_args.kwargs)

    async def test_duck_typed_client_stays_hermetic(self):
        # AsyncMock doubles never trigger the live embed pool — they
        # keep the per-call server-side path (and old call shape).
        with _Harness(self) as h:
            mddb = AsyncMock()
            mddb.is_ops_routed = lambda c: False
            mddb.vector_search = AsyncMock(return_value=[_doc("v")])
            mddb.search_documents = AsyncMock(return_value=[])
            mddb.update_document = AsyncMock(return_value={})
            await memory_ops.memory_search(
                mddb, _registry(), "all", "hermetic query", limit=5)
        self.assertEqual(h.embed_calls, 0)
        for c in mddb.vector_search.await_args_list:
            self.assertNotIn("query_vector", c.kwargs)

    async def test_ops_bank_never_sees_the_vector(self):
        # Ops-routed collections have no embedding provider — they take
        # the degraded listing path and must not await the shared embed.
        with _Harness(self) as h:
            mddb = MddbClient()  # default client: real plane routing
            mddb.is_ops_routed = MddbClient.is_ops_routed.__get__(mddb)
            mddb.vector_search = AsyncMock(return_value=[_doc("v")])
            mddb.search_documents = AsyncMock(return_value=[])
            mddb.update_document = AsyncMock(return_value={})
            reg = _registry(collections=(
                "ada-ha-bank-generic", "ada-ha-events-tony"))
            await memory_ops.memory_search(
                mddb, reg, "all", "ops mixed query", limit=5)
        self.assertEqual(h.embed_calls, 1)
        # Only the leader-plane bank vector-searched; the ops bank went
        # listing-only.
        searched = {c.kwargs["collection"]
                    for c in mddb.vector_search.await_args_list}
        self.assertEqual(searched, {"ada-ha-bank-generic"})

    async def test_fts_first_confident_never_pays_embed(self):
        # fts-first confident hits skip the vector leg entirely — the
        # lazy shared embed must not fire either.
        old_mode = memory_ops.ADA_MEMORY_SEARCH_MODE
        memory_ops.ADA_MEMORY_SEARCH_MODE = "fts-first"
        try:
            with _Harness(self) as h:
                mddb = AsyncMock()
                mddb.is_ops_routed = lambda c: False
                mddb.fts_search = AsyncMock(
                    side_effect=lambda **kw: [_doc("f", 12.0)])
                mddb.vector_search = AsyncMock(return_value=[_doc("v")])
                mddb.search_documents = AsyncMock(return_value=[])
                mddb.update_document = AsyncMock(return_value={})
                out = await memory_ops.memory_search(
                    mddb, _registry(), "all", "gate remote", limit=5)
        finally:
            memory_ops.ADA_MEMORY_SEARCH_MODE = old_mode
        self.assertTrue(out["fts_first_confident"])
        self.assertEqual(h.embed_calls, 0)


class SharedQueryVectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_flight_shares_one_task(self):
        calls = 0

        async def _fake(q):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            return [1.0, 2.0]

        old = memory_ops._embed_query_pool
        memory_ops._embed_query_pool = _fake
        try:
            qv = memory_ops._SharedQueryVector("q")
            results = await asyncio.gather(qv.get(), qv.get(), qv.get())
        finally:
            memory_ops._embed_query_pool = old
        self.assertEqual(calls, 1)
        self.assertEqual(results, [[1.0, 2.0]] * 3)

    async def test_embed_error_resolves_none(self):
        async def _boom(q):
            raise RuntimeError("pool down")

        old = memory_ops._embed_query_pool
        memory_ops._embed_query_pool = _boom
        try:
            qv = memory_ops._SharedQueryVector("q")
            # _embed_query_pool itself swallows errors; a raising stub
            # surfaces here only if the wrapper stops guarding — the
            # real contract is "never raises".
            self.assertIsNone(await qv.get())
        finally:
            memory_ops._embed_query_pool = old


if __name__ == "__main__":
    unittest.main()
