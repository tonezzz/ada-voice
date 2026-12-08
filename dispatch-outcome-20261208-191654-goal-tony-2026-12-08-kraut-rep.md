# dispatch outcome — kraut-weather-emit-wind-kt-on-get-rk600-95ed6e

## What changed

`get_rk600_weather` now emits a top-level `wind_kt` field in knots,
closing the gap where `sensor.rk600_wind_speed` (m/s since the
2026-11-24 relabel) could be narrated raw.

- `backend/home_assistant.py`
  - New `_WIND_KT_FACTORS` table + `_wind_kt(state, unit)` helper,
    mirroring chaba `scripts/ada/weather-bakeoff.py` `wind_knots()`:
    m/s ×1.94384, km/h ÷1.852, kn|kts|knots ×1, mph ÷1.150779.
    Returns `None` for unavailable/unknown/unparseable states or
    unrecognized/missing units.
  - `rk600_weather()` sets `out["wind_kt"]` from
    `sensor.rk600_wind_speed` (null when the sensor is absent or bad).
    The RikaCloud fallback path is untouched — `weather_station`
    already reports `wind_kt`.
- `backend/tool_guide.yml` — `get_rk600_weather` entry now says:
  narrate wind in knots (kt); `wind_kt` is pre-converted, do not
  re-convert the m/s sensor by hand.
- `tests/test_home_assistant.py` — 4 new tests: unit-factor coverage,
  bad-input → None, end-to-end m/s → kt through `rk600_weather()`,
  and None when the wind sensor is missing/unavailable.

Commit `6faf10e` on `dispatch/20261208-191654-goal-tony-2026-12-08-kraut-rep`,
pushed to origin. Merge to `main` goes through the normal gated
merge-sweep/deploy flow — deploy itself is out of scope per the card.

## Verification

- `python3 scripts/tool-lint.py` → clean (69 warnings, pre-existing).
- `.venv/bin/python -m pytest tests/ -x -q` → **2084 passed, 2 skipped**
  (fresh venv built from `backend/requirements.txt` + pytest; the
  dispatch worktree ships no `.venv`).

## Constraints honored

- No michael-ha HA YAML/dashboard changes.
- `weather_station`, `rika-wx-alert`, `weather-bakeoff` untouched.
- No deploy performed.

## lessons:

- The dispatch worktree has no `.venv`; `python3 -m venv .venv &&
  .venv/bin/pip install -r backend/requirements.txt pytest` works but
  takes ~4 min — budget for it before pytest.
- `rk600_weather()` sets `wind_kt` before the ok=False fallback check,
  so the key is always present (null) on the HA path; the cloud
  fallback returns the `weather_station` shape which already carries
  its own `wind_kt`.
