"""Unit tests for opencode/ada_mcp.py _board_get retry + ada_card_context budget.

Card ada-ocb-eval-boardapi-timeout-flake (ADA-2826): board-api
/board/context exceeded the 20s default under idc03 load, flapping the
ada-ocb-eval card-context-pack case. ada_card_context now uses
timeout=45 + one transport retry; _board_get(retries=) must retry only
transport errors, never HTTPError.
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


def _urlopen_error(reason="timed out"):
    return urllib.error.URLError(reason)


def test_board_get_no_retry_by_default(monkeypatch):
    calls = []

    def fake_get(path, timeout=15):
        calls.append((path, timeout))
        raise _urlopen_error()

    monkeypatch.setattr(ada_mcp, "_get_json", fake_get)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)
    try:
        ada_mcp._board_get("context", {"ref": "X"})
    except urllib.error.URLError:
        pass
    else:
        raise AssertionError("expected URLError")
    assert len(calls) == 1


def test_board_get_retries_transport_error(monkeypatch):
    calls = []

    def fake_get(path, timeout=15):
        calls.append(timeout)
        if len(calls) == 1:
            raise _urlopen_error()
        return {"ok": True}

    monkeypatch.setattr(ada_mcp, "_get_json", fake_get)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)
    assert ada_mcp._board_get("context", {"ref": "X"},
                              timeout=45, retries=1) == {"ok": True}
    assert calls == [45, 45]


def test_board_get_does_not_retry_http_error(monkeypatch):
    calls = []

    def fake_get(path, timeout=15):
        calls.append(timeout)
        raise urllib.error.HTTPError(
            url="http://x", code=404, msg="nf", hdrs=None, fp=io.BytesIO(b"{}"))

    monkeypatch.setattr(ada_mcp, "_get_json", fake_get)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)
    try:
        ada_mcp._board_get("context", {"ref": "X"}, retries=3)
    except urllib.error.HTTPError:
        pass
    else:
        raise AssertionError("expected HTTPError")
    assert len(calls) == 1


def test_board_get_gives_up_after_retries(monkeypatch):
    calls = []

    def fake_get(path, timeout=15):
        calls.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(ada_mcp, "_get_json", fake_get)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)
    try:
        ada_mcp._board_get("context", {"ref": "X"}, timeout=45, retries=1)
    except TimeoutError:
        pass
    else:
        raise AssertionError("expected TimeoutError")
    assert calls == [45, 45]


def test_card_context_uses_wide_timeout_and_retry(monkeypatch):
    seen = {}

    def fake_board_get(view, params=None, timeout=20, retries=0):
        seen.update(view=view, params=params, timeout=timeout,
                    retries=retries)
        return {"card": {"id": "x"}, "context_markdown": "# pack"}

    monkeypatch.setattr(ada_mcp, "_board_get", fake_board_get)
    out = json.loads(ada_mcp.ada_card_context("ADA-1837", max_files=4))
    assert out["ok"] is True
    assert out["pack_markdown"] == "# pack"
    assert seen["view"] == "context"
    assert seen["timeout"] == 45
    assert seen["retries"] == 1
