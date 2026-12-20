"""Unit tests for opencode/ada_mcp.py MDDB transport retry (wedge resilience).

mddb-cms goes through connection-refused episodes; _mddb_post/_memory_mddb_post
retry transport-level failures with a short backoff while HTTP errors and
non-transient failures still surface immediately.
"""
import importlib.util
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
    spec = importlib.util.spec_from_file_location("ada_mcp_mddb_retry_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ada_mcp = _load_ada_mcp()


class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def _refused():
    return urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


def test_mddb_post_retries_transient_then_succeeds(monkeypatch):
    calls = []
    sleeps = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise _refused()
        return _Resp({"key": "k", "contentMd": "doc"})

    monkeypatch.setattr(ada_mcp.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ada_mcp.time, "sleep", sleeps.append)
    monkeypatch.setattr(ada_mcp, "_MDDB_RETRY_BACKOFF_S", (0.01, 0.01))

    doc = ada_mcp._mddb_post("get", {"collection": "c", "key": "k"})
    assert doc == {"key": "k", "contentMd": "doc"}
    assert len(calls) == 3
    assert sleeps == [0.01, 0.01]


def test_mddb_post_gives_up_after_max_attempts(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise _refused()

    monkeypatch.setattr(ada_mcp.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)
    monkeypatch.setattr(ada_mcp, "_MDDB_MAX_ATTEMPTS", 3)

    try:
        ada_mcp._mddb_post("get", {"collection": "c", "key": "k"})
    except urllib.error.URLError:
        pass
    else:
        raise AssertionError("expected URLError")
    assert len(calls) == 3


def test_mddb_post_does_not_retry_http_error(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 500, "boom", {}, None)

    monkeypatch.setattr(ada_mcp.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)

    try:
        ada_mcp._mddb_post("get", {"collection": "c", "key": "k"})
    except urllib.error.HTTPError:
        pass
    else:
        raise AssertionError("expected HTTPError")
    assert len(calls) == 1


def test_mddb_post_does_not_retry_non_transient(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise ValueError("bad payload")

    monkeypatch.setattr(ada_mcp.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)

    try:
        ada_mcp._mddb_post("get", {"collection": "c", "key": "k"})
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
    assert len(calls) == 1


def test_memory_mddb_post_uses_same_retry(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) == 1:
            raise _refused()
        return _Resp({"hits": []})

    monkeypatch.setattr(ada_mcp.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ada_mcp.time, "sleep", lambda s: None)
    monkeypatch.setattr(ada_mcp, "_MDDB_RETRY_BACKOFF_S", (0.0, 0.0))

    doc = ada_mcp._memory_mddb_post("search", {"collection": "c"})
    assert doc == {"hits": []}
    assert len(calls) == 2
    assert all("11023" in url for url in calls)
