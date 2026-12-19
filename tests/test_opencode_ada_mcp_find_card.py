"""Unit tests for opencode/ada_mcp.py find_card — thin /board/resolve client.

Phase 2 (nesttools-phase2-thin-adapter): card resolution moved server-side
to board-api GET /board/resolve (scripts/board/board_views.py). The bridge
keeps only the HTTP call, error mapping, and the _safe_card projection.
"""
import importlib.util
import io
import json
import sys
import types
import urllib.error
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
    spec = importlib.util.spec_from_file_location("ada_mcp_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ada_mcp = _load_ada_mcp()

CARDS = [
    {
        "id": "unified-media-pack-layout",
        "ref": "MED-1032",
        "title": "Define unified durable media pack layout and local-cache contract",
        "brief": "Generalize the Nest artifact structure",
        "spec": "Verify a Hibiscus round-trip; Gaussian, image, video, audio, document jobs",
    },
    {
        "id": "kornia-mcp-gs-evaluator",
        "ref": "OPS-1055",
        "title": "Add read-only Kornia MCP tools for Gaussian capture evaluation",
        "brief": "Kornia evaluator for capture sets",
        "spec": "Start offline/read-only on the hibiscus fixture",
    },
]


def _resolve_door(monkeypatch, payload=None, error=None):
    """Stub _board_get; return the recorded (view, params) calls."""
    calls = []

    def fake(view, params=None, timeout=20):
        calls.append((view, params, timeout))
        if error is not None:
            raise error
        return payload if payload is not None else {"card": CARDS[0]}

    monkeypatch.setattr(ada_mcp, "_board_get", fake)
    return calls


def test_find_card_resolves_via_board_door(monkeypatch):
    calls = _resolve_door(monkeypatch)
    card = ada_mcp.find_card("MED-1032")
    assert card["id"] == "unified-media-pack-layout"
    assert calls == [("resolve", {"ref": "MED-1032"}, 20)]


def test_find_card_empty_reference_raises_value_error(monkeypatch):
    _resolve_door(monkeypatch)
    for blank in ("", "   "):
        try:
            ada_mcp.find_card(blank)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for blank reference")


def _http_error(payload: dict, code: int = 404) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://board.test/board/resolve",
        code=code, msg="err", hdrs=None,
        fp=io.BytesIO(json.dumps(payload).encode()))


def test_find_card_http_error_surfaces_server_detail(monkeypatch):
    err = _http_error({"error": "ambiguous reference: matched 2 cards"})
    _resolve_door(monkeypatch, error=err)
    try:
        ada_mcp.find_card("hibiscus")
    except LookupError as exc:
        assert "matched 2 cards" in str(exc)
    else:
        raise AssertionError("expected LookupError")


def test_find_card_http_error_without_detail_falls_back(monkeypatch):
    _resolve_door(monkeypatch, error=_http_error({}, code=500))
    try:
        ada_mcp.find_card("nope")
    except LookupError as exc:
        assert "no board card matched" in str(exc)
    else:
        raise AssertionError("expected LookupError")


def test_find_card_missing_card_raises_lookup(monkeypatch):
    for payload in ({}, {"card": None}, {"card": "not-a-dict"},
                    {"card": {"title": "no id"}}):
        _resolve_door(monkeypatch, payload=payload)
        try:
            ada_mcp.find_card("ghost")
        except LookupError as exc:
            assert "no board card matched" in str(exc)
        else:
            raise AssertionError(f"expected LookupError for {payload!r}")


def test_find_card_transport_error_wrapped(monkeypatch):
    _resolve_door(monkeypatch, error=TimeoutError("board-api down"))
    try:
        ada_mcp.find_card("ADA-1")
    except LookupError as exc:
        assert "board resolve failed" in str(exc)
        assert "board-api down" in str(exc)
    else:
        raise AssertionError("expected LookupError")


def test_safe_card_projects_tail_and_total():
    card = {
        "id": "c1", "ref": "ADA-1", "title": "t", "column": "doing",
        "comms": [{"text": f"m{i}"} for i in range(8)],
    }
    safe = ada_mcp._safe_card(card)
    assert safe["comms_total"] == 8
    assert [c["text"] for c in safe["comms_tail"]] == ["m3", "m4", "m5", "m6", "m7"]
    # idempotent on door-shaped rows (comms_tail/comms_total already set)
    again = ada_mcp._safe_card(safe)
    assert again["comms_total"] == 8
    assert again["comms_tail"] == safe["comms_tail"]


def test_safe_card_tolerates_string_rows():
    card = {
        "id": "c1", "ref": "ADA-1", "title": "t",
        "action": "manual",                      # string -> {}
        "requests": ["legacy string request"],   # passthrough
        "comms": ["plain comm line", {"text": "dict row"}],
    }
    safe = ada_mcp._safe_card(card)
    assert safe["action"] == {}
    assert safe["requests"] == ["legacy string request"]
    assert len(safe["comms_tail"]) == 2


def test_card_action_state_reads_action_and_claim():
    assert ada_mcp._card_action_state({}) == ("idle", "")
    assert ada_mcp._card_action_state(
        {"action": {"status": "running", "runner": "idc02"}}) == ("running", "idc02")
    # claim.runner/host is the fallback when action.runner is absent
    assert ada_mcp._card_action_state(
        {"action": {"status": "queued"},
         "claim": {"runner": "mn01"}}) == ("queued", "mn01")
    assert ada_mcp._card_action_state(
        {"action": {"status": "queued"},
         "claim": {"host": "idc03"}}) == ("queued", "idc03")


def test_request_open_semantics():
    assert ada_mcp._request_open("legacy string row") is True
    assert ada_mcp._request_open({"status": "open"}) is True
    assert ada_mcp._request_open({"status": "pending"}) is True
    assert ada_mcp._request_open({"status": "answered"}) is False
    assert ada_mcp._request_open({"status": "closed"}) is False
    card = {"requests": [
        {"id": "r1", "status": "answered"},
        {"id": "r2", "status": "open"},
        "stray string row",
    ]}
    assert [r.get("id") for r in ada_mcp._open_requests(card)] == ["r2"]
