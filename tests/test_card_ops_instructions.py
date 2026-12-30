from pathlib import Path

import yaml

from backend.realtime_provider import DEFAULT_ADA_INSTRUCTIONS


def test_card_status_guidance_uses_existing_compact_surfaces():
    assert "use nest_status once for DevNest overview" in DEFAULT_ADA_INSTRUCTIONS
    assert "use kanban-brief then named-card reads for cards" in DEFAULT_ADA_INSTRUCTIONS
    assert "reuse answers and don't full-scan/repoll" in DEFAULT_ADA_INSTRUCTIONS


def test_no_phantom_failure_guidance_pinned():
    """Card ada-phantom-tool-failure-narration (session 46e21cd543):
    cms_read misses were narrated as 'kanban board unreachable' with
    zero kanban calls. Both guidance surfaces must keep the rule —
    instructions carry the generalized form, tool_guide the
    kanban-specific one."""
    assert "NO PHANTOM FAILURE" in DEFAULT_ADA_INSTRUCTIONS
    assert "unless THAT tool returned an error this turn" in DEFAULT_ADA_INSTRUCTIONS
    guide = yaml.safe_load(
        (Path(__file__).resolve().parents[1]
         / "backend" / "tool_guide.yml").read_text())
    kanban = guide["kanban"]
    assert "without a kanban call THIS session" in kanban
    assert "cms_read/memory misses say" in kanban
