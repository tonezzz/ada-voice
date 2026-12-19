"""Unit tests for opencode/ada_mcp.py board snapshot cache + /board/* doors.

Phase 2 (nesttools-phase2-thin-adapter): card resolution, ranking, sweep
classification and pick strategies moved server-side to board-api
GET /board/* (scripts/board/board_views.py). The bridge keeps the
20s snapshot cache for /cards reads, the door-name/param contract, and
the local selection-token minting on menu issuers.
"""
import importlib.util
import json
import os
import tempfile
import time
import types
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="mcp package (or tests dep stub) required")

ADA_MCP = Path(__file__).resolve().parents[1] / "opencode" / "ada_mcp.py"
_AUDIT = tempfile.mkdtemp(prefix="ada-mcp-snap-audit-")


def _load():
    os.environ["ADA_CONTROL_AUDIT_DIR"] = _AUDIT
    spec = importlib.util.spec_from_file_location(
        "ada_mcp_snapshots_under_test", ADA_MCP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def ada_mcp():
    mod = _load()
    mod._snapshot_cache.clear()
    mod.PENDING_NEXT_SELECTIONS.clear()
    return mod


def _tool(mod, name):
    return mod.mcp._tool_manager._tools[name].fn


def _strip_bridge(doc):
    """Drop the FastMCP bridge envelope the real decorator injects."""
    doc = dict(doc)
    doc.pop("bridge", None)
    return doc


def _board_door(monkeypatch, mod, responses=None, error=None):
    """Stub _board_get with per-view canned payloads; record calls."""
    calls = []
    responses = responses or {}

    def fake(view, params=None, timeout=20):
        calls.append((view, params, timeout))
        if error is not None:
            raise error
        payload = responses.get(view, {"ok": True})
        if callable(payload):
            return payload(view, params)
        return payload

    monkeypatch.setattr(mod, "_board_get", fake)
    return calls


# --------------------------------------------------------------------------
# snapshot cache (unchanged local machinery for /cards reads)
# --------------------------------------------------------------------------

def test_snapshot_ttl_constant_is_20_seconds(ada_mcp):
    assert ada_mcp._SNAPSHOT_TTL == 20.0


def test_cached_get_reuses_snapshot_within_ttl(ada_mcp, monkeypatch):
    fetched = []
    monkeypatch.setattr(
        ada_mcp, "_get_json",
        lambda path, timeout=15: fetched.append(path) or {"ok": True})
    clock = [1000.0]
    monkeypatch.setattr(ada_mcp, "time", types.SimpleNamespace(
        monotonic=lambda: clock[0], time=time.time, strftime=time.strftime))
    assert ada_mcp._get_json_cached("/cards?compact=1&limit=1000") == {"ok": True}
    clock[0] += 19.9
    assert ada_mcp._get_json_cached("/cards?compact=1&limit=1000") == {"ok": True}
    assert fetched == ["/cards?compact=1&limit=1000"]


def test_cached_get_refetches_after_ttl_and_evicts(ada_mcp, monkeypatch):
    fetched = []
    monkeypatch.setattr(
        ada_mcp, "_get_json",
        lambda path, timeout=15: fetched.append(path) or {"n": len(fetched)})
    clock = [500.0]
    monkeypatch.setattr(ada_mcp, "time", types.SimpleNamespace(
        monotonic=lambda: clock[0], time=time.time, strftime=time.strftime))
    ada_mcp._get_json_cached("/a")
    ada_mcp._get_json_cached("/b")
    clock[0] += 21.0  # past the 20s snapshot TTL
    ada_mcp._get_json_cached("/c")  # miss -> fetch -> evicts /a and /b
    assert fetched == ["/a", "/b", "/c"]
    assert list(ada_mcp._snapshot_cache) == ["/c"]
    assert ada_mcp._get_json_cached("/a") == {"n": 4}  # /a expired -> refetch
    assert fetched[-1] == "/a"


def test_cards_payload_drops_nondict_rows(ada_mcp):
    payload = {"cards": [{"id": "ok"}, "stray", 42, None, {"id": "ok2"}]}
    assert [c["id"] for c in ada_mcp._cards_payload(payload)] == ["ok", "ok2"]
    assert ada_mcp._cards_payload({"unexpected": True}) == []
    assert ada_mcp._cards_payload([1, 2, 3]) == []


# --------------------------------------------------------------------------
# read-door proxies: correct view + params, response passthrough
# --------------------------------------------------------------------------

def test_status_returns_safe_card_and_clears_menu(ada_mcp, monkeypatch):
    _board_door(monkeypatch, ada_mcp, {
        "resolve": {"card": {
            "id": "c1", "ref": "ADA-0101", "title": "t", "column": "doing",
            "comms": [{"text": "m"}], "action": {"status": "running"},
        }},
    })
    ada_mcp.PENDING_NEXT_SELECTIONS["ada-0101"] = ("tok", time.monotonic() + 900)
    doc = json.loads(_tool(ada_mcp, "ada_status")("ADA-0101"))
    assert doc["ok"] is True
    assert doc["operation"] == "status"
    assert doc["card"]["ref"] == "ADA-0101"
    assert doc["card"]["comms_tail"] == [{"text": "m"}]
    assert doc["card"]["comms_total"] == 1
    assert ada_mcp.PENDING_NEXT_SELECTIONS == {}


def test_status_error_envelope(ada_mcp, monkeypatch):
    _board_door(monkeypatch, ada_mcp, error=RuntimeError("board down"))
    # find_card wraps transport errors in LookupError
    doc = json.loads(_tool(ada_mcp, "ada_status")("ADA-0101"))
    assert doc["ok"] is False
    assert doc["operation"] == "status"
    assert "board down" in doc["error"] or "resolve failed" in doc["error"]
    assert doc["board_api"] == ada_mcp.BOARD_API


def test_next_card_proxies_next_door_and_mints_tokens(ada_mcp, monkeypatch):
    payload = {"ok": True, "operation": "next-card", "cards": [
        {"id": "c1", "ref": "ADA-0101", "title": "safe docs", "score": 90},
        {"id": "c2", "ref": "ops-0102", "title": "second", "score": 80},
        {"id": "c3", "title": "no ref"},
    ]}
    calls = _board_door(monkeypatch, ada_mcp, {"next": payload})
    doc = json.loads(_tool(ada_mcp, "ada_next_card")())
    assert doc["ok"] is True
    assert doc["mutations_performed"] == []
    assert calls == [("next", None, 20)]
    cands = doc["candidates"]
    # every candidate gets a token — keyed by ref, falling back to id
    assert all(c.get("selection_token") for c in cands)
    assert ada_mcp.PENDING_NEXT_SELECTIONS["ada-0101"][0] == \
        cands[0]["selection_token"]
    assert ada_mcp.PENDING_NEXT_SELECTIONS["ops-0102"][0] == \
        cands[1]["selection_token"]
    assert ada_mcp.PENDING_NEXT_SELECTIONS["c3"][0] == \
        cands[2]["selection_token"]
    assert len(ada_mcp.PENDING_NEXT_SELECTIONS) == 3


def test_card_pick_validates_strategy_and_proxies_pick_door(
        ada_mcp, monkeypatch):
    bad = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="bogus"))
    assert bad["ok"] is False
    assert "strategy must be one of" in bad["error"]

    payload = {"ok": True, "candidates": [
        {"card": {"id": "c1", "ref": "ADA-0101", "title": "pick me",
                  "spec": "s", "comms_tail": []},
         "why": "queued for dispatch"},
        {"card": {"id": "m1", "ref": "ADA-0991", "title": "manual"},
         "why": "human-only (manual action) — not runner-dispatchable",
         "human_only": True},
    ]}
    calls = _board_door(monkeypatch, ada_mcp, {"pick": payload})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(
        strategy="queue", limit=50, days=3))
    assert doc["ok"] is True
    assert doc["mutations_performed"] == []
    # limit clamps to 10, days passes through
    assert calls == [("pick", {"strategy": "queue", "limit": 10, "days": 3}, 20)]
    picks = doc["picks"]
    assert picks[0]["selection_token"]
    assert picks[0]["card"]["ref"] == "ADA-0101"
    # server human_only flag -> bridge marks dispatchable False
    assert picks[1]["human_only"] is True
    assert picks[1]["dispatchable"] is False
    assert picks[1]["selection_token"]
    assert len(ada_mcp.PENDING_NEXT_SELECTIONS) == 2


def test_card_pick_non_manual_pick_keeps_shape(ada_mcp, monkeypatch):
    payload = {"ok": True, "candidates": [
        {"card": {"id": "n1", "ref": "ADA-0992"}, "why": "queued for dispatch"},
    ]}
    _board_door(monkeypatch, ada_mcp, {"pick": payload})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="queue"))
    pick = doc["picks"][0]
    assert "human_only" not in pick
    assert "dispatchable" not in pick


def test_kanban_sweep_proxies_sweep_door_with_clamped_params(
        ada_mcp, monkeypatch):
    payload = {"ok": True, "operation": "kanban-sweep",
               "counts": {"attention_items": 0}}
    calls = _board_door(monkeypatch, ada_mcp, {"sweep": payload})
    doc = json.loads(_tool(ada_mcp, "ada_kanban_sweep")(
        window_hours=999, limit=0))
    assert _strip_bridge(doc) == payload   # passthrough, no re-shaping
    # hours clamp 1..168, limit clamp 1..100, 30s door timeout
    assert calls == [("sweep", {"window_hours": 168, "limit": 1}, 30)]


def test_kanban_sweep_error_envelope(ada_mcp, monkeypatch):
    _board_door(monkeypatch, ada_mcp, error=RuntimeError("boom"))
    doc = json.loads(_tool(ada_mcp, "ada_kanban_sweep")())
    assert doc["ok"] is False
    assert doc["operation"] == "kanban-sweep"
    assert "boom" in doc["error"]
    assert doc["mutations_performed"] == []


def test_attention_proxies_attention_door(ada_mcp, monkeypatch):
    payload = {"ok": True, "operation": "attention",
               "pending_requests": [{"id": "c1"}]}
    calls = _board_door(monkeypatch, ada_mcp, {"attention": payload})
    doc = json.loads(_tool(ada_mcp, "ada_attention")(oldest=99))
    assert _strip_bridge(doc) == payload
    assert calls == [("attention", {"oldest": 20}, 20)]  # clamp 0..20


def test_attention_error_envelope(ada_mcp, monkeypatch):
    _board_door(monkeypatch, ada_mcp, error=RuntimeError("down"))
    doc = json.loads(_tool(ada_mcp, "ada_attention")())
    assert doc["ok"] is False
    assert doc["operation"] == "attention"
    assert doc["mutations"] == []
