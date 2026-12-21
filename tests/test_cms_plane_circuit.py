"""CMS-plane (:11027 mddb-cms) read resilience — card
ada-memory-search-cms-plane-circuit-breaker.

A wedged CMS listener used to stall bank='all' memory_search because the
asyncio.gather fan-out blocked on CMS timeouts while primary :11023 was
healthy. These tests pin: the tighter per-plane timeout, the circuit
breaker (open after N consecutive failures, single half-open probe), and
the memory_search fast-skip that returns primary hits immediately.
"""

import json
import time
import unittest
from unittest.mock import patch

import httpx

import backend.mddb_client as mc
from backend.mddb_client import MddbClient
from backend.memory_ops import memory_search
from tests.scenario_engine import build_registry

CMS_COLLECTION = "infrastructure-ssot"  # CMS_COLLECTION_EXACT member
PRIMARY_COLLECTION = "ada-ha-bank-general"


def _ok_vector(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    coll = str(body.get("collection") or "")
    return httpx.Response(200, json={"results": [{
        "document": {
            "key": f"{coll}/hit1",
            "contentMd": f"fact about {coll}",
            "meta": {"status": ["active"], "kind": ["fact"]},
        },
        "score": 0.9,
    }]})


def _ok_search(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    coll = str(body.get("collection") or "")
    return httpx.Response(200, json=[{
        "key": f"{coll}/hit1",
        "contentMd": f"fact about {coll}",
        "meta": {"status": ["active"], "kind": ["fact"]},
    }])


def _client(handler) -> MddbClient:
    """Default-constructed client (CMS routing enabled) with a mocked
    transport — the real _read_post/_cms_claim path still runs."""
    client = MddbClient()
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler))
    return client


def _is_cms_request(request: httpx.Request) -> bool:
    try:
        coll = str(json.loads(request.content).get("collection") or "")
    except Exception:
        return False
    return mc.is_cms_collection(coll)


def _client_with_post_spy(handler=None):
    """Client whose httpx post is recorded — MockTransport does not
    enforce per-request timeouts, so the tight CMS timeout is verified
    by the kwarg _read_post passes, not by wall-clock."""
    client = MddbClient()
    seen = []

    async def fake_post(url, json=None, **kwargs):
        seen.append({"url": url, "json": json, "kwargs": kwargs})
        coll = str((json or {}).get("collection") or "")
        return httpx.Response(200, json=[{
            "key": f"{coll}/hit1",
            "contentMd": f"fact about {coll}",
            "meta": {"status": ["active"], "kind": ["fact"]},
        }], request=httpx.Request("POST", url))

    client._client.post = fake_post
    client.post_calls = seen
    return client


class CmsPlaneTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_cms_reads_use_tighter_timeout(self):
        with patch.object(mc, "ADA_CMS_PLANE_TIMEOUT_S", 0.05):
            client = _client_with_post_spy()
            docs = await client.search_documents(CMS_COLLECTION, limit=1)
        self.assertEqual(len(docs), 1)
        self.assertEqual(
            client.post_calls[0]["kwargs"].get("timeout"), 0.05)

    async def test_primary_plane_keeps_default_timeout(self):
        with patch.object(mc, "ADA_CMS_PLANE_TIMEOUT_S", 0.05):
            client = _client_with_post_spy()
            docs = await client.search_documents(PRIMARY_COLLECTION, limit=1)
        self.assertEqual(len(docs), 1)
        self.assertNotIn("timeout", client.post_calls[0]["kwargs"])


class CmsCircuitBreakerTests(unittest.IsolatedAsyncioTestCase):
    def _failing_client(self, calls, state=None):
        state = state if state is not None else {"cms": "refused"}

        def handler(request):
            calls.append(request)
            if _is_cms_request(request):
                if state["cms"] == "refused":
                    raise httpx.ConnectError("refused")
                if state["cms"] == "hang":
                    raise httpx.ReadTimeout("boom", request=request)
            return _ok_search(request)

        return _client(handler), state

    async def test_circuit_opens_after_two_failures_and_skips_fast(self):
        calls = []
        client, _state = self._failing_client(calls)

        await client.search_documents(CMS_COLLECTION)  # failure 1
        self.assertFalse(client.cms_plane_open(CMS_COLLECTION))
        await client.search_documents(CMS_COLLECTION)  # failure 2 -> open
        self.assertTrue(client.cms_plane_open(CMS_COLLECTION))

        n = len(calls)
        t0 = time.perf_counter()
        docs = await client.search_documents(CMS_COLLECTION)
        elapsed = time.perf_counter() - t0
        self.assertEqual(docs, [])
        self.assertEqual(len(calls), n)  # no HTTP attempted while open
        self.assertLess(elapsed, 0.05)

        # Primary-plane reads are unaffected by the open CMS circuit.
        docs = await client.search_documents(PRIMARY_COLLECTION)
        self.assertEqual(len(docs), 1)
        self.assertFalse(client.cms_plane_open(PRIMARY_COLLECTION))

    async def test_half_open_probe_recovers_on_success(self):
        calls = []
        client, state = self._failing_client(calls)
        await client.search_documents(CMS_COLLECTION)
        await client.search_documents(CMS_COLLECTION)
        self.assertTrue(client.cms_plane_open(CMS_COLLECTION))

        # Cooldown elapsed -> single probe admitted; plane healthy again.
        client._cms_open_until = time.monotonic() - 1
        state["cms"] = "ok"
        docs = await client.search_documents(CMS_COLLECTION)
        self.assertEqual(len(docs), 1)
        self.assertFalse(client.cms_plane_open(CMS_COLLECTION))
        self.assertEqual(client._cms_failures, 0)

    async def test_failed_probe_reopens_circuit(self):
        calls = []
        client, _state = self._failing_client(calls)
        await client.search_documents(CMS_COLLECTION)
        await client.search_documents(CMS_COLLECTION)
        self.assertTrue(client.cms_plane_open(CMS_COLLECTION))

        client._cms_open_until = time.monotonic() - 1
        await client.search_documents(CMS_COLLECTION)  # probe fails
        self.assertTrue(client.cms_plane_open(CMS_COLLECTION))

        n = len(calls)
        await client.search_documents(CMS_COLLECTION)
        self.assertEqual(len(calls), n)

    async def test_pinned_client_never_trips(self):
        # Explicit base_url pins the client to one store — no CMS routing.
        def handler(request):
            raise httpx.ConnectError("refused")

        client = _client(handler)
        client._cms_url = ""
        for _ in range(4):
            await client.search_documents(CMS_COLLECTION)
        self.assertFalse(client.cms_plane_open(CMS_COLLECTION))


class MemorySearchCmsSkipTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.registry = build_registry("tony")

    def _mddb(self, state):
        """state['cms']: 'ok' | 'hang' | 'refused'. Records (path, coll)."""
        calls = []

        def handler(request):
            body = json.loads(request.content)
            coll = str(body.get("collection") or "")
            path = request.url.path
            calls.append((path, coll))
            if mc.is_cms_collection(coll):
                mode = state.get("cms", "ok")
                if mode == "refused":
                    raise httpx.ConnectError("refused")
                if mode == "hang":
                    raise httpx.ReadTimeout("boom", request=request)
            if path.endswith("/vector-search"):
                return _ok_vector(request)
            if path.endswith("/search"):
                return _ok_search(request)
            return httpx.Response(200, json={})

        client = _client(handler)
        client.calls = calls
        return client

    async def test_fanout_unchanged_when_cms_healthy(self):
        mddb = self._mddb({"cms": "ok"})
        result = await memory_search(
            mddb, self.registry, "all", "fact", limit=10)
        banks = {h.get("bank") for h in result["hits"]}
        self.assertIn("general", banks)
        self.assertIn("infrastructure-ssot", banks)
        self.assertFalse(result["degraded"])
        self.assertNotIn("cms_plane_skipped", result)

    async def test_wedged_cms_returns_primary_hits_fast(self):
        state = {"cms": "hang"}
        mddb = self._mddb(state)
        with patch.object(mc, "ADA_CMS_PLANE_TIMEOUT_S", 0.05), \
                patch("backend.mddb_client.asyncio.sleep"):
            t0 = time.perf_counter()
            result = await memory_search(
                mddb, self.registry, "all", "fact", limit=10)
            elapsed = time.perf_counter() - t0
        banks = {h.get("bank") for h in result["hits"]}
        self.assertIn("general", banks)
        self.assertNotIn("infrastructure-ssot", banks)
        self.assertLess(elapsed, 2.5)
        # The wedge opened the circuit during this search.
        self.assertTrue(mddb.cms_plane_open(CMS_COLLECTION))

    async def test_open_circuit_skips_cms_banks_instantly(self):
        state = {"cms": "hang"}
        mddb = self._mddb(state)
        with patch.object(mc, "ADA_CMS_PLANE_TIMEOUT_S", 0.05), \
                patch("backend.mddb_client.asyncio.sleep"):
            await memory_search(mddb, self.registry, "all", "fact", limit=10)
            self.assertTrue(mddb.cms_plane_open(CMS_COLLECTION))

            calls_before = len(mddb.calls)
            t0 = time.perf_counter()
            result = await memory_search(
                mddb, self.registry, "all", "fact", limit=10)
            elapsed = time.perf_counter() - t0
        self.assertTrue(result["degraded"])
        self.assertTrue(result["cms_plane_skipped"])
        self.assertIn("infrastructure-ssot", result["cms_plane_skipped_banks"])
        banks = {h.get("bank") for h in result["hits"]}
        self.assertIn("general", banks)
        self.assertNotIn("infrastructure-ssot", banks)
        self.assertLess(elapsed, 0.5)
        # No request reached the wedged plane while the circuit was open.
        self.assertFalse(any(
            mc.is_cms_collection(c) for _p, c in mddb.calls[calls_before:]))

    async def test_circuit_recovers_after_cooldown(self):
        state = {"cms": "hang"}
        mddb = self._mddb(state)
        with patch.object(mc, "ADA_CMS_PLANE_TIMEOUT_S", 0.05), \
                patch("backend.mddb_client.asyncio.sleep"):
            await memory_search(mddb, self.registry, "all", "fact", limit=10)
            self.assertTrue(mddb.cms_plane_open(CMS_COLLECTION))
            # Cooldown elapsed -> half-open probe; plane healthy again.
            mddb._cms_open_until = time.monotonic() - 1
            state["cms"] = "ok"
            result = await memory_search(
                mddb, self.registry, "all", "fact", limit=10)
        banks = {h.get("bank") for h in result["hits"]}
        self.assertIn("infrastructure-ssot", banks)
        self.assertNotIn("cms_plane_skipped", result)
        self.assertFalse(mddb.cms_plane_open(CMS_COLLECTION))

    async def test_single_cms_bank_fast_fails_while_open(self):
        state = {"cms": "hang"}
        mddb = self._mddb(state)
        with patch.object(mc, "ADA_CMS_PLANE_TIMEOUT_S", 0.05), \
                patch("backend.mddb_client.asyncio.sleep"):
            await memory_search(mddb, self.registry, "all", "fact", limit=10)
            calls_before = len(mddb.calls)
            t0 = time.perf_counter()
            result = await memory_search(
                mddb, self.registry, "infrastructure-ssot", "fact", limit=5)
            elapsed = time.perf_counter() - t0
        self.assertTrue(result["degraded"])
        self.assertTrue(result["cms_plane_skipped"])
        self.assertEqual(result["hits"], [])
        self.assertLess(elapsed, 0.5)
        self.assertEqual(len(mddb.calls), calls_before)


if __name__ == "__main__":
    unittest.main()
