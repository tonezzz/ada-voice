"""Unit tests for opencode/ada_mcp.py native-menu selection gate.

The pick -> confirm -> act flow must only act on cards that were
actually offered by ada_next_card/ada_card_pick, with the per-card
selection_token that was issued. Phase 2 moved ranking/pick/preflight/
dispatch-check computation server-side (board-api /board/*); these
tests cover the gates that stayed local: _selection_gate states, the
confirmation envelopes, token minting on menu issuers, and the
preflight receipt passthrough.
"""
import importlib.util
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="mcp package (or tests dep stub) required")

ADA_MCP = Path(__file__).resolve().parents[1] / "opencode" / "ada_mcp.py"
_AUDIT = tempfile.mkdtemp(prefix="ada-mcp-gate-audit-")


def _load():
    os.environ["ADA_CONTROL_AUDIT_DIR"] = _AUDIT
    spec = importlib.util.spec_from_file_location(
        "ada_mcp_gate_under_test", ADA_MCP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def ada_mcp():
    mod = _load()
    mod._snapshot_cache.clear()
    mod.PENDING_NEXT_SELECTIONS.clear()
    yield mod
    mod.PENDING_NEXT_SELECTIONS.clear()


def _tool(mod, name):
    return mod.mcp._tool_manager._tools[name].fn


def _strip_bridge(doc):
    """Drop the FastMCP bridge envelope the real decorator injects."""
    doc = dict(doc)
    doc.pop("bridge", None)
    return doc


def _card(card_id, ref, title, column="backlog", priority="high",
          updated="2026-11-10 08:00", **extra):
    card = {
        "id": card_id, "ref": ref, "title": title, "column": column,
        "priority": priority, "updated": updated,
        "brief": f"{title} — self-contained work for the bounded lane",
        "spec": "verify with tests",
        "action": {}, "requests": [], "comms": [],
    }
    card.update(extra)
    return card


def _doors(monkeypatch, mod, responses=None):
    """Stub _board_get with per-view canned payloads; record calls."""
    calls = []
    responses = responses or {}

    def fake(view, params=None, timeout=20):
        calls.append((view, params, timeout))
        payload = responses.get(view, {"ok": True})
        return payload(view, params) if callable(payload) else payload

    monkeypatch.setattr(mod, "_board_get", fake)
    return calls


# --------------------------------------------------------------------------
# _selection_gate states (unchanged local machinery)
# --------------------------------------------------------------------------

def test_gate_open_when_no_pending_menu(ada_mcp):
    assert ada_mcp._selection_gate("ADA-0001", "") is None
    assert ada_mcp._selection_gate("ADA-0001", "any") is None


def test_gate_requires_issued_token_for_pending_card(ada_mcp):
    ada_mcp.PENDING_NEXT_SELECTIONS["ada-0001"] = ("tok-1", time.monotonic() + 900)
    assert ada_mcp._selection_gate("ADA-0001", "") == "selection_token_required"
    assert ada_mcp._selection_gate("ADA-0001", "wrong") == "selection_token_required"
    # correct token opens and consumes the entry
    assert ada_mcp._selection_gate("ADA-0001", "tok-1") is None
    assert ada_mcp.PENDING_NEXT_SELECTIONS == {}


def test_gate_rejects_card_outside_current_menu(ada_mcp):
    ada_mcp.PENDING_NEXT_SELECTIONS["ada-0001"] = ("tok-1", time.monotonic() + 900)
    assert ada_mcp._selection_gate("ADA-9999", "tok-1") == \
        "selection_not_in_current_menu"


def test_gate_prunes_expired_menu_entries(ada_mcp):
    ada_mcp.PENDING_NEXT_SELECTIONS["ada-0001"] = ("tok-1", time.monotonic() - 1)
    assert ada_mcp._selection_gate("ADA-9999", "") is None
    assert ada_mcp.PENDING_NEXT_SELECTIONS == {}


# --------------------------------------------------------------------------
# menu issuers: door proxy + local token minting
# --------------------------------------------------------------------------

def test_next_card_proxies_door_and_issues_selection_tokens(
        ada_mcp, monkeypatch):
    payload = {"ok": True, "cards": [
        _card("c1", "ADA-0101", "write docs for the bridge"),
        _card("c2", "ADA-0102", "deploy the gpu render pipeline"),
    ]}
    calls = _doors(monkeypatch, ada_mcp, {"next": payload})
    doc = json.loads(_tool(ada_mcp, "ada_next_card")())
    assert doc["ok"] is True
    assert doc["mutations_performed"] == []
    assert calls == [("next", None, 20)]
    # ranking is server-side now; the bridge passes candidates through
    # and mints a selection_token per candidate ref/id.
    assert len(doc["candidates"]) == 2
    tokens = {c.get("ref"): c.get("selection_token")
              for c in doc["candidates"]}
    assert all(tokens.values())
    for cand in doc["candidates"]:
        ref = str(cand["ref"]).lower()
        assert ada_mcp.PENDING_NEXT_SELECTIONS[ref][0] == cand["selection_token"]


def test_card_pick_validates_strategy_and_mints_tokens(ada_mcp, monkeypatch):
    bad = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="bogus"))
    assert bad["ok"] is False
    assert "strategy must be one of" in bad["error"]

    payload = {"ok": True, "candidates": [
        {"card": _card("c1", "ADA-0101", "stale doing"),
         "why": "stalest doing card"},
    ]}
    calls = _doors(monkeypatch, ada_mcp, {"pick": payload})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(
        strategy="sweep", limit=5))
    assert doc["ok"] is True
    assert doc["mutations_performed"] == []
    assert calls == [("pick", {"strategy": "sweep", "limit": 5, "days": 7}, 20)]
    assert len(doc["picks"]) == 1
    token = doc["picks"][0]["selection_token"]
    assert ada_mcp.PENDING_NEXT_SELECTIONS["ada-0101"][0] == token


# --------------------------------------------------------------------------
# queue picks: server human_only flag -> bridge dispatchable False (ADA-0189)
# --------------------------------------------------------------------------

def _pick_row(ref="ADA-0991", card_id="m1", human_only=False, why=""):
    row = {"card": _card(card_id, ref, "queued item",
                         action={"status": "queued", "type": "manual"}),
           "why": why or ("human-only (manual action) — not runner-dispatchable"
                          if human_only else "queued for dispatch")}
    if human_only:
        row["human_only"] = True
    return row


def test_card_pick_queue_marks_manual_card_human_only(ada_mcp, monkeypatch):
    _doors(monkeypatch, ada_mcp, {"pick": {"ok": True, "candidates": [
        _pick_row(human_only=True)]}})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="queue"))
    assert doc["ok"] is True
    assert doc["mutations_performed"] == []
    pick = doc["picks"][0]
    assert "human-only" in pick["why"]
    assert pick["human_only"] is True
    assert pick["dispatchable"] is False
    # still selectable for context/planning: token is issued and bound
    assert pick["selection_token"]
    assert ada_mcp.PENDING_NEXT_SELECTIONS["ada-0991"][0] == \
        pick["selection_token"]


def test_card_pick_queue_keeps_non_manual_card_unchanged(ada_mcp, monkeypatch):
    _doors(monkeypatch, ada_mcp, {"pick": {"ok": True, "candidates": [
        _pick_row(ref="ADA-0992", card_id="n1", human_only=False)]}})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="queue"))
    pick = doc["picks"][0]
    assert pick["why"] == "queued for dispatch"
    assert "human_only" not in pick
    assert "dispatchable" not in pick
    assert pick["selection_token"]


def test_card_pick_queue_mixed_keeps_order_and_both_tokens(
        ada_mcp, monkeypatch):
    _doors(monkeypatch, ada_mcp, {"pick": {"ok": True, "candidates": [
        _pick_row(human_only=True),
        _pick_row(ref="ADA-0992", card_id="n1", human_only=False),
    ]}})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="queue"))
    assert [p["card"]["id"] for p in doc["picks"]] == ["m1", "n1"]
    manual_pick, normal_pick = doc["picks"]
    assert manual_pick["human_only"] is True
    assert manual_pick["dispatchable"] is False
    assert normal_pick["why"] == "queued for dispatch"
    assert "human_only" not in normal_pick
    assert manual_pick["selection_token"] != normal_pick["selection_token"]
    assert len(ada_mcp.PENDING_NEXT_SELECTIONS) == 2


def test_manual_pick_keeps_selection_token_and_confirmation_gates(
        ada_mcp, monkeypatch):
    manual = _card("m1", "ADA-0991", "human-only queued item",
                   action={"status": "queued", "type": "manual"})
    _doors(monkeypatch, ada_mcp, {"pick": {"ok": True, "candidates": [
        {"card": manual, "why": "human-only", "human_only": True}]},
        "plan": {"ok": True, "operation": "plan", "card": manual}})
    doc = json.loads(_tool(ada_mcp, "ada_card_pick")(strategy="queue"))
    token = doc["picks"][0]["selection_token"]

    wrong = json.loads(_tool(ada_mcp, "ada_plan")(
        "ADA-0991", selection_confirmation="ADA-0992",
        selection_token=token))
    assert wrong["ok"] is False
    assert wrong["error"] == "selection_confirmation_required"

    wrong_token = json.loads(_tool(ada_mcp, "ada_plan")(
        "ADA-0991", selection_confirmation="ADA-0991",
        selection_token="not-the-issued-token"))
    assert wrong_token["ok"] is False
    assert wrong_token["error"] == "selection_token_required"

    # A correctly confirmed + tokenised pick still opens for planning:
    # find_card (resolve door) + /board/plan are stubbed via _board_get.
    monkeypatch.setattr(ada_mcp, "find_card", lambda ref: manual)
    ok = json.loads(_tool(ada_mcp, "ada_plan")(
        "ADA-0991", selection_confirmation="ADA-0991",
        selection_token=token))
    assert ok["ok"] is True
    assert ada_mcp.PENDING_NEXT_SELECTIONS == {}


# --------------------------------------------------------------------------
# gated tools: confirmation + token envelopes
# --------------------------------------------------------------------------

def test_plan_requires_exact_confirmation(ada_mcp):
    doc = json.loads(_tool(ada_mcp, "ada_plan")(
        "ADA-0101", selection_confirmation="ada-9999"))
    assert doc["ok"] is False
    assert doc["error"] == "selection_confirmation_required"
    assert doc["expected"] == "ADA-0101"


def test_plan_blocks_card_outside_issued_menu(ada_mcp, monkeypatch):
    _doors(monkeypatch, ada_mcp, {"next": {"ok": True, "cards": [
        _card("c1", "ADA-0101", "safe docs")]}})
    _tool(ada_mcp, "ada_next_card")()  # issues menu for ada-0101 only
    doc = json.loads(_tool(ada_mcp, "ada_plan")(
        "ADA-0102", selection_confirmation="ADA-0102",
        selection_token="whatever"))
    assert doc["ok"] is False
    assert doc["error"] == "selection_not_in_current_menu"


def test_plan_accepts_issued_token_and_consumes_it(ada_mcp, monkeypatch):
    _doors(monkeypatch, ada_mcp, {
        "next": {"ok": True, "cards": [_card("c1", "ADA-0101", "safe docs")]},
        "plan": {"ok": True, "operation": "plan", "ref": "ADA-0101"},
    })
    menu = json.loads(_tool(ada_mcp, "ada_next_card")())
    token = menu["candidates"][0]["selection_token"]
    monkeypatch.setattr(ada_mcp, "find_card",
                        lambda ref: _card("c1", "ADA-0101", "safe docs"))
    doc = json.loads(_tool(ada_mcp, "ada_plan")(
        "ADA-0101", selection_confirmation="ADA-0101",
        selection_token=token))
    assert doc["ok"] is True
    assert doc["operation"] == "plan"
    assert doc["memory"]["deferred"] is True
    assert doc["requires_native_followup"] is True
    assert ada_mcp.PENDING_NEXT_SELECTIONS == {}


def test_preflight_requires_confirmation_then_proxies_receipt(
        ada_mcp, monkeypatch):
    receipt = {
        "ok": True, "operation": "preflight",
        "workflow_id": "ada-preflight-123",
        "plan": {"ok": True, "card": {"ref": "ADA-0101"}},
        "start_check": {"gates": {"card_found": True}},
        "dispatch_check": {"ok": False, "missing_fields": ["executor"]},
        "ready_for_dispatch": False,
        "mutations_performed": [],
    }
    calls = _doors(monkeypatch, ada_mcp, {"preflight": receipt})
    wrong = json.loads(_tool(ada_mcp, "ada_preflight")(
        "ADA-0101", selection_confirmation="other"))
    assert wrong["ok"] is False
    assert wrong["error"] == "selection_confirmation_required"
    assert calls == []  # no door call before confirmation

    doc = json.loads(_tool(ada_mcp, "ada_preflight")(
        "ADA-0101", selection_confirmation="ADA-0101"))
    assert doc["ok"] is True
    assert calls == [("preflight", {"ref": "ADA-0101"}, 30)]
    # the receipt's plan leg gets the fast-path memory markers injected
    assert doc["plan"]["memory"]["deferred"] is True
    assert doc["plan"]["requires_native_followup"] is True
    assert doc["ready_for_dispatch"] is False


def test_preflight_invalid_receipt_shape_fails(ada_mcp, monkeypatch):
    _doors(monkeypatch, ada_mcp, {"preflight": ["not", "a", "dict"]})
    doc = json.loads(_tool(ada_mcp, "ada_preflight")(
        "ADA-0101", selection_confirmation="ADA-0101"))
    assert doc["ok"] is False
    assert "invalid shape" in doc["error"]


def test_status_clears_pending_menu(ada_mcp, monkeypatch):
    ada_mcp.PENDING_NEXT_SELECTIONS["ada-0101"] = ("t", time.monotonic() + 900)
    monkeypatch.setattr(ada_mcp, "_board_get", lambda *a, **k: {
        "card": _card("c1", "ADA-0101", "x")})
    doc = json.loads(_tool(ada_mcp, "ada_status")("ADA-0101"))
    assert doc["ok"] is True
    assert ada_mcp.PENDING_NEXT_SELECTIONS == {}


def test_start_check_requires_handoff_confirmation(ada_mcp):
    doc = json.loads(_tool(ada_mcp, "ada_start_check")(
        "ADA-0101", handoff_confirmation="other"))
    assert doc["ok"] is False
    assert doc["error"] == "handoff_confirmation_required"


def test_start_check_proxies_door_after_confirmation(ada_mcp, monkeypatch):
    payload = {"ok": True, "operation": "start-check", "ready": True}
    calls = _doors(monkeypatch, ada_mcp, {"start-check": payload})
    doc = json.loads(_tool(ada_mcp, "ada_start_check")(
        "ADA-0101", handoff_confirmation="ADA-0101"))
    assert _strip_bridge(doc) == payload
    assert calls == [("start-check", {"ref": "ADA-0101"}, 20)]
