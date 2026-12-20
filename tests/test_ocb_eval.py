"""Offline tests for scripts/ocb-eval.py and tests/eval_ocb/cases.yml.

No live board/MDDB calls — validates the case schema, the assertion
engine, and that every referenced tool exists on the bridge.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
CASES = REPO / "tests" / "eval_ocb" / "cases.yml"
BRIDGE = REPO / "opencode" / "ada_mcp.py"
EVAL = REPO / "scripts" / "ocb-eval.py"


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cases():
    data = yaml.safe_load(CASES.read_text())
    assert isinstance(data, list) and data, "cases.yml must be a case list"
    return data


def test_case_schema(cases):
    ids = set()
    for case in cases:
        assert case["id"] not in ids, f"duplicate case id {case['id']}"
        ids.add(case["id"])
        assert case.get("prompt"), f"{case['id']} missing prompt"
        expect = case.get("expect")
        assert isinstance(expect, dict) and expect, \
            f"{case['id']} missing expect block"
        assert "tools" in case or "mode" in case, \
            f"{case['id']} needs tools or a live mode"


def test_case_tools_exist_on_bridge(cases):
    """Every tool named in cases.yml must be registered on ada_mcp."""
    eval_mod = _load_module(EVAL, "ocb_eval_test")
    bridge = eval_mod._load_bridge(BRIDGE)
    registered = set(bridge.mcp._tool_manager._tools)
    for case in cases:
        for call in case.get("tools") or []:
            assert call["tool"] in registered, \
                f"{case['id']}: unknown tool {call['tool']}"


def test_assertion_engine_positive():
    eval_mod = _load_module(EVAL, "ocb_eval_assert")
    expect = {
        "answer_contains": ["ada-ocb-board-read-latency"],
        "answer_contains_any": [["review", "column"]],
        "answer_not_contains": ["matched 2 cards"],
        "tools_used": ["ada_status"],
        "mutations_empty": True,
    }
    answer = '{"ok": true, "title": "ada-ocb-board-read-latency", "column": "review", "mutations_performed": []}'
    fails = eval_mod._expect_failures(expect, answer, ["ada_status"], [{}])
    assert fails == []


def test_assertion_engine_negative():
    eval_mod = _load_module(EVAL, "ocb_eval_assert_neg")
    expect = {
        "answer_contains": ["missing-needle"],
        "answer_contains_any": [["nope-a", "nope-b"]],
        "answer_not_contains": ["forbidden"],
        "tools_used": ["ada_status"],
        "tools_not_used": ["ada_ssot_get"],
    }
    answer = "forbidden needle present"
    docs = [{"ok": False, "error": "boom"}]
    fails = eval_mod._expect_failures(
        expect, answer, ["ada_ssot_get"], docs)
    assert any("missing-needle" in f for f in fails)
    assert any("nope-a" in f for f in fails)
    assert any("forbidden" in f for f in fails)
    assert any("ada_status" in f and "not used" in f for f in fails)
    assert any("ada_ssot_get" in f and "unexpectedly" in f for f in fails)
    assert any("ok=false" in f for f in fails)


def test_mutations_detected():
    eval_mod = _load_module(EVAL, "ocb_eval_mut")
    expect = {"mutations_empty": True}
    docs = [{"ok": True, "mutations_performed": [{"op": "queue"}]}]
    fails = eval_mod._expect_failures(expect, "{}", [], docs)
    assert any("mutation leaked" in f for f in fails)


def test_run_case_tools_offline(monkeypatch, tmp_path):
    """_run_case_tools against a stub bridge with canned tool results."""
    eval_mod = _load_module(EVAL, "ocb_eval_run")

    class _Tool:
        def __init__(self, fn):
            self.fn = fn

    class _Mgr:
        _tools = {
            "ada_status": _Tool(lambda **kw: '{"ok": true, "column": "review", "mutations_performed": []}'),
        }

    class _MCP:
        _tool_manager = _Mgr()

    class FakeBridge:
        mcp = _MCP()

    case = {
        "id": "stub", "prompt": "p",
        "tools": [{"tool": "ada_status", "args": {"card_reference": "X"}}],
        "expect": {"answer_contains": ["review"], "tools_used": ["ada_status"]},
    }
    rec = eval_mod._run_case_tools(case, FakeBridge())
    assert rec["ok"] is True
    assert rec["fails"] == []

    bad = dict(case, expect={"answer_contains": ["done-column"]})
    rec2 = eval_mod._run_case_tools(bad, FakeBridge())
    assert rec2["ok"] is False
    assert any("done-column" in f for f in rec2["fails"])


def _bridge_with_result(payload: str):
    class _Tool:
        def __init__(self, fn):
            self.fn = fn

    class _Mgr:
        _tools = {"ada_ssot_get": _Tool(lambda **kw: payload)}

    class _MCP:
        _tool_manager = _Mgr()

    class FakeBridge:
        mcp = _MCP()

    return FakeBridge()


def _infra_case():
    return {
        "id": "wedge", "prompt": "p",
        "tools": [{"tool": "ada_ssot_get",
                   "args": {"collection": "infrastructure-ssot",
                            "key": "host-roles"}}],
        "expect": {"answer_contains": ["never"],
                   "tools_used": ["ada_ssot_get"]},
    }


def test_infra_ok_false_degrades_not_fails():
    """ok:false with a connection/timeout error => DEGRADED, never FAIL."""
    eval_mod = _load_module(EVAL, "ocb_eval_infra")
    payload = ('{"ok": false, "operation": "ssot-get", "error": '
               '"<urlopen error [Errno 111] Connection refused>"}')
    rec = eval_mod._run_case_tools(_infra_case(), _bridge_with_result(payload))
    assert rec["degraded"] and "infra" in rec["degraded"]
    # degraded records pass the run-level gate regardless of fails
    assert all(r["ok"] or r.get("degraded") for r in [rec])


def test_non_infra_ok_false_still_fails():
    """ok:false for a real error (bad collection, missing key) stays FAIL."""
    eval_mod = _load_module(EVAL, "ocb_eval_noninfra")
    payload = ('{"ok": false, "operation": "ssot-get", '
               '"error": "collection not allowlisted: bogus"}')
    rec = eval_mod._run_case_tools(_infra_case(), _bridge_with_result(payload))
    assert rec["degraded"] is None
    assert rec["ok"] is False
    assert any("ok=false" in f for f in rec["fails"])


def test_infra_error_detector():
    eval_mod = _load_module(EVAL, "ocb_eval_detector")
    assert eval_mod._infra_error(
        {"ok": False, "error": "<urlopen error timed out>"})
    assert eval_mod._infra_error(
        {"ok": False, "error": "[Errno 111] Connection refused"})
    assert eval_mod._infra_error({"ok": False, "error": "boom"}) is None
    assert eval_mod._infra_error({"ok": True, "error": "refused"}) is None
    assert eval_mod._infra_error({}) is None
    # graceful-degradation shape: ok:true, infra string nested in errors[]
    nested = {"ok": True, "memory": {"errors": [
        "chaba-lessons:<urlopen error [Errno 111] Connection refused>"]}}
    assert eval_mod._infra_error(nested)
    # content mentioning timeouts is NOT an infra error
    benign = {"ok": True, "content": "the tool timed out yesterday",
              "errors": []}
    assert eval_mod._infra_error(benign) is None
