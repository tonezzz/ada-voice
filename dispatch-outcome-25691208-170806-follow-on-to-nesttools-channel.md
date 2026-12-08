# Dispatch outcome — nesttools-channel-aware-decls-ada-voice

## What changed

Applied the chaba spec `ada_voice_patch_spec` from
`chaba:docs/ssot/jobs/mcp-tools/2026-12-07-nesttools-channel-aware-decls.yml`
to `backend/realtime_provider.py` (+40 lines, one file):

1. New module constants `_CHANNEL_DECLS_YML` (env override
   `ADA_CHANNEL_DECLS_YML`, default
   `~/CascadeProjects/chaba/docs/ssot/generated/tool-surfaces/ada-voice/channel-decls.yml`)
   and `_CHANNEL_DECL_EXCLUSIONS_FALLBACK` (`{set_facial_expression, voice_fx}`
   for telegram/tg/line/web), plus `_channel_decl_exclusions(channel)` which
   returns `decls.voice - decls[channel]` from the generated YAML and falls
   back to the embedded map on any read/parse failure.
2. In `_session_config`, immediately after the `ADA_INCLUDED_TOOLS` /
   `ADA_EXCLUDED_TOOLS` computation and before `self._excluded_tools` is set:
   `if not included:` → normalize `self.channel or 'voice'` (lowercase,
   `tg`→`telegram`) and `excluded |= _channel_decl_exclusions(chan)`.
   The env allowlist remains the operator override; when it is set the
   channel filter is skipped.

Because the exclusions land in `excluded` before `self._excluded_tools`,
they gate all three surfaces at once: builtin function_declarations strip,
`tools_loader.registry().declarations(excluded)` (drops `voice_fx` tools.d
decl), and `_tool_excluded()` call-gating. `OpenRouterTextProvider`
inherits the filter free via its `GeminiLiveProvider._session_config()`
probe passing `channel=self.channel`.

## Verification

- Probe (`_session_config` on throwaway providers): voice (channel=None)
  declares **74** tools; telegram and line each declare **72**; the
  diff is exactly `{set_facial_expression, voice_fx}` — matches the spec.
- `_channel_decl_exclusions('voice') == []`; `tg`→`telegram` alias and the
  embedded fallback (via `ADA_CHANNEL_DECLS_YML=/nonexistent.yml`) verified.
- `python3 scripts/tool-lint.py`: clean (69 pre-existing warnings).
- `pytest tests/ -x -q`: **2076 passed, 5 skipped** (full suite).
- Live telegram "2 fewer lane tools" log line not exercised — that needs a
  deployed session; the declaration diff above is the mechanism behind it.

Not committed, not pushed, not deployed — left in the worktree for review.

## How to verify

```
cd <worktree> && git diff backend/realtime_provider.py
# probe:
~/CascadeProjects/ada-voice/.venv/bin/python - <<'PY'
import asyncio, sys; sys.path.insert(0,'.')
from backend.realtime_provider import GeminiLiveProvider
async def n(ch):
    p = GeminiLiveProvider(channel=ch, session_id='p')
    c = await p._session_config()
    return {fd['name'] for fd in c['tools'][0]['function_declarations']}
v, t = asyncio.run(n(None)), asyncio.run(n('telegram'))
print(sorted(v - t))   # ['set_facial_expression', 'voice_fx']
PY
```

## lessons:

- chaba's generated `channel-decls.yml` lists `voice`=77 names but the live
  builtin+tools.d decl surface here is 74 — the yml counts registry
  manifest keys, not every wire decl; the filter is a *complement*, so
  extra names are harmless.
- `_session_config` is safe to call on a throwaway provider for probing
  lane decls (OpenRouterTextProvider already does this) — no session is
  opened and the tool-decls cache write is best-effort.
- board-api `/comment` returns `{"error":"board write lock saturated"}`
  under kanban-commit's flock — retry after ~5s rather than treating it
  as a failure.
- The dispatch worktree has no `.venv`; reuse
  `~/CascadeProjects/ada-voice/.venv/bin/python` with cwd = worktree for
  pytest/probes.
