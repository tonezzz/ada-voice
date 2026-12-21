# dispatch-outcome — ada-memory-search-cms-plane-circuit-breaker

Card: `ada-memory-search-cms-plane-circuit-breaker`
Branch: `dispatch/25691221-081213-root-cause-verified-live-2026-` (commit `f98aa302`, not pushed per dispatch rules)

## What changed

Root cause confirmed in code: `memory_search(bank="all")` gathers
`_timed_bank_docs` across every bank; CMS collections (`infrastructure-ssot`,
`documents`, `ada-cms-*`, `chaba-*`, `kb-*`, … per `backend/mddb_planes.py`)
route to `MDDB_CMS_URL` (:11027) but shared the 20s httpx default, and
`vector_search` retried transport failures with 3s+8s backoff — a wedged
CMS listener stalled the whole fan-out while :11023 stayed healthy.

- `backend/mddb_client.py`
  - `ADA_CMS_PLANE_TIMEOUT_S` (env, default **2.5s**): passed as a
    per-request `timeout=` on every CMS-plane read inside `_read_post`
    (`/search`, `/vector-search`, `/get`). Other planes keep the 20s
    client default.
  - In-process circuit breaker per client: `ADA_CMS_CIRCUIT_THRESHOLD`
    (default **2**) consecutive CMS timeouts/5xx → open for
    `ADA_CMS_CIRCUIT_COOLDOWN_S` (default **45s**); afterwards exactly one
    half-open probe is admitted (`_cms_probe_in_flight`). Probe success
    resets; probe failure reopens. While open, `_read_post` raises
    `CmsPlaneOpenError` instantly — all existing callers already degrade
    to `[]`/`None`.
  - `vector_search` aborts its retry backoff early once the CMS circuit
    is open.
  - Explicit `base_url` clients never route CMS → breaker inert for
    pinned/lab clients.
- `backend/memory_ops.py`
  - Fan-out (`all` and comma lists) pre-filters banks whose collection's
    CMS circuit is open; single-bank CMS searches fail fast identically.
  - Result gains `degraded: true` + `cms_plane_skipped: true` (+
    `cms_plane_skipped_banks`) while the plane is skipped.
  - `_cms_plane_open()` checks `type(mddb)` so `AsyncMock`/`FakeMddb`
    doubles never trip it.
- `tests/test_cms_plane_circuit.py` — 11 new tests (see spec_coverage).
- `docs/ssot/jobs/ada/2026-12-21-memory-search-cms-plane-circuit-breaker.yml`
  — trail doc.
- `opencode/ada_mcp.py` — assessed, **no change**: its CMS legs
  (`_mddb_post` → ssot_search etc.) are deadline-bounded single calls,
  not a gather fan-out; its `ada_memory_search` reads `MDDB_MEMORY`
  (:11023) + local files only.

## Verification

- `pytest tests/test_cms_plane_circuit.py` — **11 passed**
- `pytest tests/ -x -q` — **2125 passed, 8 skipped** (full suite, ~4.5 min)
- `python3 scripts/tool-lint.py` — clean

 spec_coverage:
  - item: "Tighter per-plane read timeout for CMS-plane (:11027) searches — ADA_CMS_PLANE_TIMEOUT_S default 2.5s, separate from primary :11023"
    status: done
    note: backend/mddb_client.py `_read_post` passes timeout=ADA_CMS_PLANE_TIMEOUT_S (env, 2.5) on CMS-routed reads only; pinned by test_cms_reads_use_tighter_timeout / test_primary_plane_keeps_default_timeout
  - item: "Lightweight in-process circuit breaker on CMS plane — 2 consecutive timeouts/5xx -> open for ADA_CMS_CIRCUIT_COOLDOWN_S (default 45s); half-open single probe after cooldown"
    status: done
    note: MddbClient._cms_failures/_cms_open_until/_cms_probe_in_flight + _cms_claim/_cms_ok/_cms_failed; tests test_circuit_opens_after_two_failures_and_skips_fast, test_half_open_probe_recovers_on_success, test_failed_probe_reopens_circuit
  - item: "While open, memory_search fast-skips CMS-plane banks and returns primary :11023 hits immediately with degraded:true and cms_plane_skipped:true"
    status: done
    note: memory_ops fan-out pre-filter + single-bank fast-fail; tests test_open_circuit_skips_cms_banks_instantly (<0.5s, zero CMS HTTP), test_single_cms_bank_fast_fails_while_open, test_wedged_cms_returns_primary_hits_fast
  - item: "Unit tests: normal fan-out unchanged when CMS healthy; fast return of :11023 hits within ~2.5s when CMS hangs; circuit opens after 2 failures and skips CMS in <50ms until cooldown, then recovers"
    status: done
    note: tests/test_cms_plane_circuit.py — 11 tests all green; skip-while-open measured <50ms, wedged first-detection search returns in ms with mocked transport (real 2.5s bound is the httpx timeout kwarg, asserted directly since MockTransport doesn't enforce timeouts)
  - item: "DONE-WHEN: pytest passes on new + existing memory tests"
    status: done
    note: full suite 2125 passed / 8 skipped
  - item: "DONE-WHEN: PR/branch is merged for staging/prod deploy"
    status: not-done
    note: dispatch rules forbid pushing; branch dispatch/25691221-081213-root-cause-verified-live-2026- @ f98aa302 awaits merge-sweep/kanban-act
  - item: "opencode/ada_mcp.py CMS legs if applicable"
    status: done
    note: assessed — no change needed (deadline-bounded single calls; its memory_search never touches :11027); documented in SSOT job yml

## Notes / caveats

- First wedge detection still costs up to ~2 CMS timeouts (2×2.5s across
  concurrent banks, shared failure counter opens the circuit fast);
  every search after that skips CMS entirely until the probe recovers.
- CMS **writes** keep the 20s default (spec scoped to reads).
- `record_use_bg`'s merge-read uses `prefer_leader` and bypasses
  `_read_post`, so a wedged CMS can leave a background bookkeeping task
  hanging ≤20s — best-effort, never blocks recall.

lessons:
- httpx.MockTransport does NOT enforce per-request timeouts — assert the
  timeout kwarg via a post spy, or raise ReadTimeout in the handler.
- bank='all' hit merge sorts writable banks above read-only on score
  ties — CMS/reference hits need limit>5 in fan-out tests to survive
  the top-k cut.
- Patching "backend.mddb_client.asyncio.sleep" patches asyncio.sleep
  globally (same module object) — fine for AsyncMock await, but don't
  asyncio.sleep inside MockTransport handlers under that patch.
