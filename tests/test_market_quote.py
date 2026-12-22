"""Unit tests for backend/tools.d/ada_market_quote.py.

httpx is faked — no network. Covers each kind's quoting path, the
as_of/stale honesty contract, error honesty (never the literal 'None'
— card audit-fail-ada-market-quote / ADA-2907), and manifest wiring.

Sources post-OPS-2197: Frankfurter FX fixings, api.chnwt.dev Thai
gold-bar, Yahoo chart API for GC=F/DX-Y.NYB/CL=F/BZ=F/SI=F/HG=F/NG=F.
"""

from __future__ import annotations

import importlib.util
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

TOOL_PATH = (Path(__file__).resolve().parent.parent
             / "backend" / "tools.d" / "ada_market_quote.py")


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "tools_d.ada_market_quote_test", TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


market = _load_module()

try:
    from backend import tools_loader
except Exception:  # staged copy outside the ada-voice repo
    tools_loader = None


def _d(days_ago):
    return (date.today() - timedelta(days=days_ago)).isoformat()


class FakeResp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("empty body")
        return self._payload


class FakeClient:
    """httpx.AsyncClient stand-in; routes keyed by url substring."""

    def __init__(self, routes=None, fail=None, *a, **kw):
        self.routes = routes or {}
        self.fail = fail
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, **kw):
        self.calls.append((url, kw))
        if self.fail is not None:
            raise self.fail
        for key, resp in self.routes.items():
            if key in url:
                return resp
        return FakeResp(404)  # empty body — the OPS-2197 edge 404 shape


def _runner():
    r = MagicMock()
    r.policy_identity.return_value = "person.tony"
    r.banks.policy_for.return_value = {"full": True}
    return r


def _client(routes=None, fail=None):
    def factory(*a, **kw):
        return FakeClient(routes=routes, fail=fail)
    return factory


def _yahoo(closes, days_step=1):
    """Minimal Yahoo v8 chart payload: daily closes, newest last."""
    now = int(time.time())
    ts = [now - (len(closes) - 1 - i) * 86400 * days_step
          for i in range(len(closes))]
    return {"chart": {"result": [{
        "timestamp": ts,
        "indicators": {"quote": [{"close": closes}]}}]}}


FRANKFURTER_THB = {"amount": 1.0, "base": "USD",
                   "start_date": _d(20), "end_date": _d(1),
                   "rates": {_d(6): {"THB": 33.5},
                             _d(1): {"THB": 33.9}}}

THAI_GOLD_OK = {"status": "success",
                "response": {"update_date": "21/12/2569",
                             "price": {"gold_bar": {
                                 "buy": "59,150.00",
                                 "sell": "59,350.00"}}}}

GOLD_SPOT = _yahoo([4100.0, 4120.5])
DXY = _yahoo([100.5, 101.2])
OIL = {"CL=F": _yahoo([90.0, 95.0]), "BZ=F": _yahoo([99.0, 101.0])}


class FxTest(unittest.IsolatedAsyncioTestCase):

    async def test_fx_thb_latest_and_change(self):
        client = FakeClient({"frankfurter": FakeResp(200, FRANKFURTER_THB)})
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(_runner(), kind="fx", currency="thb")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["quotes"]), 1)
        q = out["quotes"][0]
        self.assertEqual(q["label"], "USD/THB")
        self.assertEqual(q["value"], 33.9)
        self.assertEqual(q["prev_value"], 33.5)
        self.assertAlmostEqual(q["change_pct"], 1.19, places=2)
        self.assertEqual(q["symbol"], "THB")
        self.assertNotIn("stale", q)
        url, kw = client.calls[0]
        self.assertIn("frankfurter", url)
        self.assertEqual(kw["params"]["symbols"], "THB")

    async def test_fx_defaults_to_thb(self):
        client = FakeClient({"frankfurter": FakeResp(200, FRANKFURTER_THB)})
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(_runner(), kind="fx")
        self.assertTrue(out["ok"])
        self.assertIn("symbols", client.calls[0][1]["params"])

    async def test_fx_bad_currency_rejected_without_http(self):
        with patch.object(market.httpx, "AsyncClient",
                          side_effect=AssertionError("no http expected")):
            out = await market.run(_runner(), kind="fx", currency="dollar")
        self.assertFalse(out["ok"])

    async def test_fx_unsupported_currency_is_honest_error(self):
        # Frankfurter 404 {'message': 'not found'} for unknown symbols —
        # surfaced as a real string, never 'None'.
        client = FakeClient()  # all routes -> bare 404
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(_runner(), kind="fx", currency="XTS")
        self.assertFalse(out["ok"])
        self.assertIsInstance(out["error"], str)
        self.assertNotEqual(out["error"], "None")
        self.assertTrue(out["error"])


class _FixtureToday(date):
    """Freeze date.today() at the THAI_GOLD_OK fixture date (21/12/2569 BE)
    so age_days/stale stay deterministic regardless of run date."""

    @classmethod
    def today(cls):
        return cls(2026, 12, 21)


class GoldTest(unittest.IsolatedAsyncioTestCase):

    async def test_gold_returns_thai_and_spot(self):
        """kind='gold' success — the audited failure signature."""
        client = FakeClient({
            "thai-gold-api": FakeResp(200, THAI_GOLD_OK),
            "GC=F": FakeResp(200, GOLD_SPOT)})
        with patch.object(market.httpx, "AsyncClient", return_value=client), \
                patch.object(market, "date", _FixtureToday):
            out = await market.run(_runner(), kind="gold")
        self.assertTrue(out["ok"])
        labels = {q["label"]: q for q in out["quotes"]}
        self.assertIn("thai_gold_bar", labels)
        self.assertIn("gold_spot", labels)
        bar = labels["thai_gold_bar"]
        self.assertEqual(bar["value"], 59350.0)
        self.assertEqual(bar["unit"], "THB per baht-weight")
        self.assertEqual(bar["as_of"], "2026-12-21")  # BE->CE parse
        self.assertEqual(bar["age_days"], 0)
        self.assertNotIn("prev_value", bar)  # single fixing, honest
        spot = labels["gold_spot"]
        self.assertEqual(spot["value"], 4120.5)
        self.assertEqual(spot["prev_value"], 4100.0)
        self.assertIn("note", out)

    async def test_gold_partial_outage_keeps_spot(self):
        """chnwt down but GC=F up -> ok:true, honest note, ops event."""
        client = FakeClient({"GC=F": FakeResp(200, GOLD_SPOT)})
        runner = _runner()
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            # thai-gold route falls through to bare 404 (app-level)
            out = await market.run(runner, kind="gold")
        self.assertTrue(out["ok"])
        labels = {q["label"] for q in out["quotes"]}
        self.assertEqual(labels, {"gold_spot"})
        self.assertIn("thai_gold_bar", out["note"])

    async def test_gold_transport_outage_emits_ops_event(self):
        client = FakeClient(fail=httpx.ConnectError("refused"))
        runner = _runner()
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(runner, kind="gold")
        self.assertFalse(out["ok"])
        emit = runner.context.emit_ops_event
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0], "market_quote_api_down")
        self.assertEqual(emit.call_args.kwargs["tool"],
                         "ada_market_quote")


class DxyOilTest(unittest.IsolatedAsyncioTestCase):

    async def test_dxy(self):
        client = FakeClient({"DX-Y.NYB": FakeResp(200, DXY)})
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(_runner(), kind="dxy")
        self.assertTrue(out["ok"])
        q = out["quotes"][0]
        self.assertEqual(q["value"], 101.2)
        self.assertEqual(q["prev_value"], 100.5)

    async def test_oil_wti_and_brent(self):
        client = FakeClient({
            "CL=F": FakeResp(200, OIL["CL=F"]),
            "BZ=F": FakeResp(200, OIL["BZ=F"])})
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(_runner(), kind="oil")
        self.assertTrue(out["ok"])
        labels = {q["label"]: q for q in out["quotes"]}
        self.assertEqual(set(labels), {"wti_crude", "brent_crude"})
        self.assertEqual(labels["wti_crude"]["value"], 95.0)
        self.assertEqual(labels["brent_crude"]["value"], 101.0)


class HonestyTest(unittest.IsolatedAsyncioTestCase):
    """The audit signature: upstream failure must never surface as
    error='None' (the old str(None) bug on a missing 'error' field)."""

    async def test_unknown_kind(self):
        with patch.object(market.httpx, "AsyncClient",
                          side_effect=AssertionError("no http expected")):
            out = await market.run(_runner(), kind="stock")
        self.assertFalse(out["ok"])
        self.assertIn("unknown kind", out["error"])

    async def test_edge_404_empty_body_is_real_error(self):
        """OPS-2197 shape: Caddy 404 with empty body -> 'HTTP 404',
        never 'None'."""
        client = FakeClient()  # every route -> FakeResp(404), no body
        runner = _runner()
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(runner, kind="dxy")
        self.assertFalse(out["ok"])
        self.assertNotEqual(out["error"], "None")
        self.assertIn("HTTP 404", out["error"])
        # app-level 404, not transport — no ops event
        runner.context.emit_ops_event.assert_not_called()

    async def test_fastapi_detail_body_is_real_error(self):
        """FastAPI {'detail': ...} bodies carry no 'error' key — the
        old code stringified the missing field to 'None'."""
        client = FakeClient({"DX-Y.NYB": FakeResp(
            500, {"detail": "upstream db gone"})})
        runner = _runner()
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(runner, kind="dxy")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"].split(" — ", 1)[0],
                         "the market data sources failed")
        self.assertIn("upstream db gone", out["error"])
        self.assertNotEqual(out["error"], "None")
        runner.context.emit_ops_event.assert_not_called()

    async def test_unreachable_is_honest(self):
        client = FakeClient(fail=httpx.ConnectError("refused"))
        runner = _runner()
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(runner, kind="dxy")
        self.assertFalse(out["ok"])
        self.assertIn("couldn't reach", out["error"])
        self.assertNotEqual(out["error"], "None")
        emit = runner.context.emit_ops_event
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0], "market_quote_api_down")

    async def test_stale_flag_and_note(self):
        old = int(time.time()) - 30 * 86400
        recent = int(time.time()) - 10 * 86400
        payload = {"chart": {"result": [{
            "timestamp": [old, recent],
            "indicators": {"quote": [{"close": [99.0, 100.0]}]}}]}}
        client = FakeClient({"DX-Y.NYB": FakeResp(200, payload)})
        with patch.object(market.httpx, "AsyncClient", return_value=client):
            out = await market.run(_runner(), kind="dxy")
        self.assertTrue(out["ok"])
        self.assertTrue(out["quotes"][0]["stale"])
        self.assertIn("as_of", out["note"])


@unittest.skipIf(tools_loader is None, "needs ada-voice repo layout")
class ManifestTest(unittest.TestCase):

    def test_manifest_registers_tool(self):
        reg = tools_loader.load()
        self.assertIn("ada_market_quote", reg.tools,
                      msg=f"load errors: {reg.errors}")
        spec = reg.tools["ada_market_quote"]
        self.assertEqual(spec.policy, "read")
        self.assertTrue(spec.secondary_allowed)
        self.assertEqual(spec.declaration["name"], "ada_market_quote")
        self.assertIn("kind", spec.declaration["parameters"]["properties"])


if __name__ == "__main__":
    unittest.main()
