"""Unit tests for opencode/ada_mcp.py staged-envelope tools
(ada_envelope_draft / ada_envelope_stage) and the dispatch liveness
guards on ada_dispatch_check / ada_card_action.

Phase 2 (nesttools-phase2-thin-adapter): envelope construction moved
server-side to board-api GET /board/envelope-draft; the bridge keeps
the two-call confirmed gate, the live-attempt refusal, the POST /card
write, and the /board/dispatch-check read-back verification.
"""
import importlib.util
import json
import sys
import types
from pathlib import Path


def _load_ada_mcp():
    mcp_mod = types.ModuleType("mcp")
    server_mod = types.ModuleType("mcp.server")
    fastmcp_mod = types.ModuleType("mcp.server.fastmcp")

    class FastMCP:
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, *args, **kwargs):
            def decorator(fn):
                return fn
            return decorator

    fastmcp_mod.FastMCP = FastMCP
    sys.modules.setdefault("mcp", mcp_mod)
    sys.modules.setdefault("mcp.server", server_mod)
    sys.modules.setdefault("mcp.server.fastmcp", fastmcp_mod)

    path = Path(__file__).resolve().parents[1] / "opencode" / "ada_mcp.py"
    spec = importlib.util.spec_from_file_location(
        "ada_mcp_envelope_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ada_mcp = _load_ada_mcp()


def _card(action=None, status=None):
    a = {"type": "dispatch", "repo": "chaba",
         "lane": "free_lane",
         "model": "litellm/gemini-3.5-flash-lite"}
    if action:
        a.update(action)
    if status:
        a["status"] = status
    return {"id": "ada-test-card", "ref": "ADA-9999",
            "title": "test card", "action": a, "claim": {}}


def _install_card(monkeypatch, card):
    monkeypatch.setattr(ada_mcp, "find_card", lambda ref: card)
    return card


GOOD_ACTION = {
    "executor": "opencode",
    "agent_profile": "ops-readonly",
    "target_host": "idc02",
    "artifact": "evals/opencode-lane/out/ada-test-card.json",
    "repo": "chaba",
}

DRAFT_PAYLOAD = {
    "ok": True,
    "action": {"type": "dispatch", "lane_envelope": {"stage": "S3"}},
    "missing_fields": [],
    "problems": [],
    "notes": ["profile ops-readonly admitted"],
}


def _doors(monkeypatch, drafts=None, checks=None):
    """Stub _board_get per view; return recorded calls."""
    calls = []
    drafts = drafts if drafts is not None else DRAFT_PAYLOAD
    checks = checks if checks is not None else {
        "ok": True, "missing_fields": [], "action_status": "queued"}

    def fake(view, params=None, timeout=20):
        calls.append((view, params, timeout))
        if view == "envelope-draft":
            return drafts
        if view == "dispatch-check":
            return checks
        return {"ok": True}

    monkeypatch.setattr(ada_mcp, "_board_get", fake)
    return calls


# --------------------------------------------------------------------------
# ada_envelope_draft — thin proxy
# --------------------------------------------------------------------------

def test_draft_proxies_envelope_draft_door(monkeypatch):
    _install_card(monkeypatch, _card())
    calls = _doors(monkeypatch)
    out = json.loads(ada_mcp.ada_envelope_draft("ADA-9999", GOOD_ACTION))
    assert out["ok"] is True
    assert out["action"]["lane_envelope"]["stage"] == "S3"
    assert calls == [("envelope-draft", {
        "ref": "ADA-9999",
        "action": json.dumps(GOOD_ACTION),
    }, 30)]


def test_draft_door_error_envelope(monkeypatch):
    _install_card(monkeypatch, _card())

    def boom(view, params=None, timeout=20):
        raise RuntimeError("board down")
    monkeypatch.setattr(ada_mcp, "_board_get", boom)
    out = json.loads(ada_mcp.ada_envelope_draft("ADA-9999", GOOD_ACTION))
    assert out["ok"] is False
    assert out["operation"] == "envelope-draft"
    assert "board down" in out["error"]
    assert out["mutations_performed"] == []


# --------------------------------------------------------------------------
# ada_envelope_stage — local gates + POST /card + verify
# --------------------------------------------------------------------------

def test_stage_preview_does_not_post(monkeypatch):
    _install_card(monkeypatch, _card())
    _doors(monkeypatch)
    posted = []
    monkeypatch.setattr(ada_mcp, "_post_json",
                        lambda *a, **k: posted.append(a) or {})
    out = json.loads(ada_mcp.ada_envelope_stage("ADA-9999", GOOD_ACTION))
    assert out["preview"] is True
    assert posted == []
    assert out["ok"] is True
    assert out["action"]["lane_envelope"]["stage"] == "S3"
    assert out["mutations_performed"] == []


def test_stage_preview_surfaces_missing_fields(monkeypatch):
    _install_card(monkeypatch, _card())
    _doors(monkeypatch, drafts={
        "ok": False, "action": {}, "missing_fields": ["executor"],
        "problems": ["profile not admitted"], "notes": []})
    out = json.loads(ada_mcp.ada_envelope_stage("ADA-9999", GOOD_ACTION))
    assert out["preview"] is True
    assert out["ok"] is False
    assert out["missing_fields"] == ["executor"]
    assert out["problems"] == ["profile not admitted"]


def test_stage_confirmed_posts_card_and_verifies(monkeypatch):
    card = _card()
    _install_card(monkeypatch, card)
    _doors(monkeypatch)
    posted = []

    def fake_post(path, payload, timeout=3):
        posted.append((path, payload))
        return {"ok": True, "message": "card ada-test-card re-queued"}

    monkeypatch.setattr(ada_mcp, "_post_json", fake_post)
    out = json.loads(ada_mcp.ada_envelope_stage(
        "ADA-9999", GOOD_ACTION, confirmed=True))
    assert out["ok"] is True, out
    assert posted and posted[0][0] == "/card"
    body = posted[0][1]
    assert body["id"] == "ada-test-card"
    assert body["on_exists"] == "queue"
    assert body["action"]["lane_envelope"]["stage"] == "S3"
    assert out["dispatch_check"]["ok"] is True
    assert out["action_status"] == "queued"
    assert out["mutations_performed"] == ["card.action", "action.status=queued"]


def test_stage_confirmed_refuses_incomplete_envelope(monkeypatch):
    _install_card(monkeypatch, _card())
    _doors(monkeypatch, drafts={
        "ok": False, "action": {}, "missing_fields": ["executor"],
        "problems": [], "notes": []})
    posted = []
    monkeypatch.setattr(ada_mcp, "_post_json",
                        lambda *a, **k: posted.append(a) or {})
    out = json.loads(ada_mcp.ada_envelope_stage(
        "ADA-9999", GOOD_ACTION, confirmed=True))
    assert out["ok"] is False
    assert "incomplete" in out["error"]
    assert posted == []


def test_stage_refuses_while_running(monkeypatch):
    _install_card(monkeypatch, _card(status="running"))
    calls = _doors(monkeypatch)
    posted = []
    monkeypatch.setattr(ada_mcp, "_post_json",
                        lambda *a, **k: posted.append(a) or {})
    out = json.loads(ada_mcp.ada_envelope_stage(
        "ADA-9999", GOOD_ACTION, confirmed=True))
    assert out["ok"] is False
    assert out["blocked_reason"] == "active_attempt"
    assert out["action_status"] == "running"
    assert posted == []
    # refusal happens before the draft door is even consulted
    assert calls == []


def test_stage_post_failure_reports_error(monkeypatch):
    _install_card(monkeypatch, _card())
    _doors(monkeypatch)

    def boom(path, payload, timeout=3):
        raise RuntimeError("board-api write failed")
    monkeypatch.setattr(ada_mcp, "_post_json", boom)
    out = json.loads(ada_mcp.ada_envelope_stage(
        "ADA-9999", GOOD_ACTION, confirmed=True))
    assert out["ok"] is False
    assert "write failed" in out["error"]
    assert out["mutations_performed"] == []


# --------------------------------------------------------------------------
# ada_dispatch_check / ada_card_action — door proxy + local gates
# --------------------------------------------------------------------------

def test_dispatch_check_proxies_board_door(monkeypatch):
    payload = {"ok": False, "missing_fields": ["executor"],
               "action_status": "idle"}
    calls = []

    def fake(view, params=None, timeout=20):
        calls.append((view, params, timeout))
        return payload
    monkeypatch.setattr(ada_mcp, "_board_get", fake)
    out = json.loads(ada_mcp.ada_dispatch_check("ADA-9999"))
    assert out == payload
    assert calls == [("dispatch-check", {"ref": "ADA-9999"}, 20)]


def test_card_action_queue_refused_while_running(monkeypatch):
    _install_card(monkeypatch, _card(status="running"))
    posted = []
    monkeypatch.setattr(ada_mcp, "_post_json",
                        lambda *a, **k: posted.append(a) or {})
    out = json.loads(ada_mcp.ada_card_action(
        "ADA-9999", "queue", confirmed=True))
    assert out["ok"] is False
    assert out["blocked_reason"] == "active_attempt"
    assert posted == []


def test_card_action_hold_still_previews_when_running(monkeypatch):
    _install_card(monkeypatch, _card(status="running"))
    out = json.loads(ada_mcp.ada_card_action("ADA-9999", "hold"))
    assert out["preview"]["action_status"] == "running"
    assert out["preview"]["do"] == "hold"


def test_card_action_rejects_unknown_do(monkeypatch):
    _install_card(monkeypatch, _card())
    out = json.loads(ada_mcp.ada_card_action("ADA-9999", "explode"))
    assert out["ok"] is False
    assert "not allowed" in out["error"]
