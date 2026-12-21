"""ada_market_quote — drop-in tool.

(Rewritten 2026-12-21, card audit-fail-ada-market-quote / ADA-2907.
The trade-api backend this tool was built on was retired 2026-12-12
(OPS-2197): every kind started 404ing at the edge, and the HTTP-error
path stringified a missing 'error' field into the literal 'None'.
Sources are now the same live feeds scripts/ada/market-report-update.py
uses — Frankfurter (ECB FX fixings), api.chnwt.dev (Thai gold-bar GTA
fixing) and the Yahoo chart API (COMEX/NYMEX futures + DX-Y.NYB) — so
the tool no longer depends on the retired trade stack.)

Coverage (kind=):
- fx          USD -> currency pair, the 24 quote currencies (currency=
              arg, default THB): AUD BRL CAD CHF CNY CZK DKK EUR GBP
              HKD HUF INR JPY KRW MXN MYR NOK NZD PLN SEK SGD THB TRY
              ZAR — all covered by Frankfurter/ECB fixings
- gold        Thai gold bar (GTA XAU-THB fixing via api.chnwt.dev,
              THB per baht-weight) AND USD per oz (GC=F front-month
              future — Yahoo has no XAUUSD spot ticker) — both returned
              so the model can pick what the question meant
- dxy         US Dollar Index (DX-Y.NYB)
- oil         WTI (CL=F) and Brent (BZ=F) crude — pump diesel NOT
              covered
- silver / copper / natural_gas  (SI=F / HG=F / NG=F)

Not covered: SET/equity quotes (PTT, AOT, SET index), pump diesel —
answer honestly or fall back to web_search; this tool says so in its
error path rather than guessing.

Every quote carries as_of/age_days/stale — the feeds are daily closes
with known gaps (holidays, stalled series), so the model must always
say the date, never "today" unless as_of really is today.
thai_gold_bar is a single latest fixing (the API has no history) — it
reports as_of/age_days but no prev/change.

A hard transport failure posts an ops event through
runner.context.emit_ops_event (throttled per tool) so a source outage
lands in the hourly digest, not just the spoken error.
"""

from __future__ import annotations

import asyncio
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

DECLARATION = {
    "name": "ada_market_quote",
    "description": (
        "Market prices — kind='fx'|'gold'|'dxy'|'oil'|'silver'|"
        "'copper'|'natural_gas'. Use instead of web_search for "
        "gold/FX/DXY/crude; no SET stocks or diesel."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["fx", "gold", "dxy", "oil", "silver",
                         "copper", "natural_gas"],
                "description": "Which market series to quote.",
            },
            "currency": {
                "type": "string",
                "description": "3-letter quote currency for kind='fx' "
                               "(USD base, default THB).",
            },
        },
        "required": ["kind"],
    },
}

_ICT = timezone(timedelta(hours=7))

# Live sources (post-OPS-2197; the trade-api they replaced is retired).
_FRANKFURTER_URL = os.environ.get(
    "ADA_MARKET_FRANKFURTER_URL",
    "https://api.frankfurter.dev/v1").rstrip("/")
_YAHOO_CHART_URL = os.environ.get(
    "ADA_MARKET_YAHOO_CHART_URL",
    "https://query1.finance.yahoo.com/v8/finance/chart").rstrip("/")
_THAI_GOLD_URL = os.environ.get(
    "ADA_MARKET_THAI_GOLD_URL",
    "https://api.chnwt.dev/thai-gold-api/latest")

# Calendar-day lookback for the FX range fetch — survives holiday gaps.
_LOOKBACK_DAYS = 25
_STALE_DAYS = 4            # daily series older than this is flagged
# 8s/request: frankfurter.dev cold-starts measured ~7s (warm ~30ms);
# the single retry then lands on the now-warm instance. Two attempts
# worst-case 16s < the manifest's 20s tool timeout.
_HTTP_TIMEOUT = 8.0
_UA = {"User-Agent": "ada-market-quote/1.0"}
_CCY_RE = re.compile(r"^[A-Za-z]{3}$")
_KINDS = ("fx", "gold", "dxy", "oil", "silver", "copper", "natural_gas")


def _row_value(row: dict[str, Any]) -> float | None:
    for key in ("rate", "value", "price", "close"):
        v = row.get(key)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def _row_date(row: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(row.get("date") or ""))
    except ValueError:
        return None


def _quote(rows: list[dict[str, Any]], label: str, unit: str
           ) -> dict[str, Any] | None:
    """Latest + previous row -> a voice-sized quote dict, or None."""
    rows = sorted((r for r in rows if _row_date(r)), key=_row_date)
    if not rows:
        return None
    latest = rows[-1]
    value = _row_value(latest)
    if value is None:
        return None
    as_of = _row_date(latest)
    assert as_of is not None
    age = (date.today() - as_of).days
    q: dict[str, Any] = {
        "label": label, "value": value, "unit": unit,
        "as_of": as_of.isoformat(), "age_days": age,
    }
    if age > _STALE_DAYS:
        q["stale"] = True
    prev = next((r for r in reversed(rows[:-1])
                 if _row_value(r) is not None), None)
    if prev is not None:
        pv = _row_value(prev)
        pd = _row_date(prev)
        assert pv is not None and pd is not None
        q["prev_value"] = pv
        q["prev_date"] = pd.isoformat()
        q["change"] = round(value - pv, 4)
        if pv:
            q["change_pct"] = round((value - pv) / pv * 100, 2)
    return q


def _err_text(data: Any, status: int) -> str:
    """Best-effort message out of an error body — NEVER returns 'None'.
    Frankfurter uses {'message': ...}, FastAPI {'detail': ...} (a list
    on 422s), others {'error': ...}; an empty/non-JSON body falls back
    to the status code."""
    if isinstance(data, dict):
        msg = data.get("error") or data.get("detail") or data.get("message")
        if isinstance(msg, list):  # FastAPI validation errors
            msg = "; ".join(
                str(m.get("msg") or m) for m in msg if isinstance(m, dict))
        if msg:
            return str(msg)
    return f"HTTP {status}"


async def _get_json(client: httpx.AsyncClient, url: str,
                    params: dict[str, Any] | None = None
                    ) -> tuple[Any, str | None, bool]:
    """One GET -> (data, err, down). Transport/parse failures get a
    single second attempt (the feeds flake on cold connections).
    down=True only when every attempt failed at transport level — the
    outage class worth an ops event; HTTP>=400 is app-level."""
    err = None
    for _attempt in (1, 2):
        try:
            resp = await client.get(url, params=params or {})
        except (httpx.HTTPError, TimeoutError) as exc:
            err = (f"couldn't reach the source "
                   f"({exc.__class__.__name__})")
            continue
        try:
            data = resp.json()
        except Exception:
            data = None
        if resp.status_code >= 400:
            return None, _err_text(data, resp.status_code), False
        if not isinstance(data, (dict, list)):
            err = "the source returned an unreadable response"
            continue
        return data, None, False
    return None, err, True


async def _fetch_fx(client: httpx.AsyncClient, ccy: str, start: str,
                    end: str) -> tuple[list[dict[str, Any]] | None,
                                      str | None, bool]:
    """Frankfurter fixing range -> [{date, value}] (ccy per USD)."""
    data, err, down = await _get_json(
        client, f"{_FRANKFURTER_URL}/{start}..{end}",
        {"base": "USD", "symbols": ccy})
    if err:
        return None, err, down
    rates = (data or {}).get("rates") or {}
    rows = [{"date": d, "value": float(v[ccy])}
            for d, v in sorted(rates.items())
            if isinstance(v, dict)
            and isinstance(v.get(ccy), (int, float))]
    if not rows:
        return None, (f"no USD/{ccy} fixings in the last "
                      f"{_LOOKBACK_DAYS} days"), False
    return rows, None, False


async def _fetch_yahoo(client: httpx.AsyncClient, ticker: str
                       ) -> tuple[list[dict[str, Any]] | None,
                                  str | None, bool]:
    """Yahoo chart daily closes -> [{date, value}] (ICT calendar date)."""
    data, err, down = await _get_json(
        client, f"{_YAHOO_CHART_URL}/{ticker}",
        {"interval": "1d", "range": "1mo"})
    if err:
        return None, err, down
    chart = (data or {}).get("chart") or {}
    result = chart.get("result") or []
    if not result:
        e = chart.get("error") or {}
        detail = e.get("description") or e.get("code") or "empty result"
        return None, f"no data for {ticker} ({detail})", False
    res = result[0]
    ts = res.get("timestamp") or []
    closes = ((res.get("indicators") or {}).get("quote")
              or [{}])[0].get("close") or []
    rows = [{"date": datetime.fromtimestamp(t, _ICT).date().isoformat(),
             "value": float(c)}
            for t, c in zip(ts, closes)
            if isinstance(c, (int, float))]
    if not rows:
        return None, f"no recent closes for {ticker}", False
    return rows, None, False


async def _fetch_thai_gold(client: httpx.AsyncClient
                           ) -> tuple[list[dict[str, Any]] | None,
                                      str | None, bool]:
    """chnwt latest -> [{date, value}] single row (GTA gold_bar sell,
    THB per baht-weight). update_date is Buddhist-era 'DD/MM/YYYY'."""
    data, err, down = await _get_json(client, _THAI_GOLD_URL)
    if err:
        return None, err, down
    if (data or {}).get("status") != "success":
        return None, "thai gold API reported a non-success status", False
    resp = (data or {}).get("response") or {}
    price = ((resp.get("price") or {}).get("gold_bar") or {}).get("sell")
    try:
        value = float(str(price).replace(",", ""))
    except (TypeError, ValueError):
        return None, "thai gold API returned no gold_bar sell price", False
    as_of = date.today().isoformat()
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})",
                 str(resp.get("update_date") or ""))
    if m:
        try:
            as_of = date(int(m.group(3)) - 543, int(m.group(2)),
                         int(m.group(1))).isoformat()
        except ValueError:
            pass
    return [{"date": as_of, "value": value}], None, False


# kind -> [(source, fetch kwargs, label, unit, symbol)]
#   source: key into _FETCHERS; kwargs passed through to the fetcher.
def _series_specs(kind: str, ccy: str, today: date
                  ) -> list[tuple[str, dict[str, Any], str, str, str]]:
    start = (today - timedelta(days=_LOOKBACK_DAYS)).isoformat()
    end = today.isoformat()
    if kind == "fx":
        return [("fx", {"ccy": ccy, "start": start, "end": end},
                 f"USD/{ccy}", f"{ccy} per USD", ccy)]
    if kind == "gold":
        return [("thai_gold", {}, "thai_gold_bar",
                 "THB per baht-weight", "XAU-THB"),
                ("yahoo", {"ticker": "GC=F"}, "gold_spot",
                 "USD per oz", "GOLD")]
    if kind == "dxy":
        return [("yahoo", {"ticker": "DX-Y.NYB"}, "dollar_index",
                 "index points", "DXY")]
    if kind == "oil":
        return [("yahoo", {"ticker": "CL=F"}, "wti_crude",
                 "USD per barrel", "WTI"),
                ("yahoo", {"ticker": "BZ=F"}, "brent_crude",
                 "USD per barrel", "BRENT")]
    if kind == "silver":
        return [("yahoo", {"ticker": "SI=F"}, "silver_spot",
                 "USD per oz", "SILVER")]
    if kind == "copper":
        # HG=F is COMEX copper futures — USD per pound, not per tonne.
        return [("yahoo", {"ticker": "HG=F"}, "copper",
                 "USD per lb", "COPPER")]
    if kind == "natural_gas":
        return [("yahoo", {"ticker": "NG=F"}, "natural_gas",
                 "USD per mmbtu", "NATURAL_GAS")]
    return []


_FETCHERS = {
    "fx": _fetch_fx,
    "yahoo": _fetch_yahoo,
    "thai_gold": _fetch_thai_gold,
}


async def run(runner: Any, **args: Any) -> dict[str, Any]:
    kind = str(args.get("kind") or "").strip().lower()
    if kind not in _KINDS:
        return {"ok": False,
                "error": f"unknown kind {kind!r} — use fx, gold, dxy, "
                         "oil, silver, copper, or natural_gas"}
    ccy = str(args.get("currency") or "THB").strip().upper()
    if kind == "fx" and not _CCY_RE.fullmatch(ccy):
        return {"ok": False,
                "error": f"{ccy!r} is not a 3-letter currency code"}
    specs = _series_specs(kind, ccy, date.today())

    async with httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT, headers=_UA,
            follow_redirects=True) as client:
        results = await asyncio.gather(*(
            _FETCHERS[src](client, **kw) for src, kw, *_ in specs))

    quotes: list[dict[str, Any]] = []
    missing: list[tuple[str, str]] = []
    downs: list[str] = []
    for (_src, _kw, label, unit, symbol), (rows, err, down) \
            in zip(specs, results):
        if down:
            downs.append(label)
        if err:
            missing.append((label, err))
            continue
        q = _quote(rows or [], label, unit)
        if q:
            q["symbol"] = symbol
            quotes.append(q)
        else:
            missing.append((label, "no usable rows"))

    if downs:
        ctx = getattr(runner, "context", None)
        if ctx is not None:
            ctx.emit_ops_event(
                "market_quote_api_down",
                f"ada_market_quote kind={kind}: unreachable source(s): "
                + ", ".join(downs),
                tool="ada_market_quote")

    if not quotes:
        detail = "; ".join(f"{label}: {err}"
                           for label, err in missing) or "no data"
        return {"ok": False,
                "error": ("the market data sources failed — " + detail +
                          ". Say the data is unavailable rather than "
                          "guessing")}

    out: dict[str, Any] = {"ok": True, "kind": kind, "quotes": quotes}
    notes = []
    if missing:
        notes.append("unavailable: " + ", ".join(
            f"{label} ({err})" for label, err in missing))
    stale = [q["label"] for q in quotes if q.get("stale")]
    if stale:
        notes.append("data for " + ", ".join(stale) +
                     " is days old — always say the as_of date aloud")
    if kind == "gold":
        notes.append("thai_gold_bar is the GTA baht-weight fixing "
                     "(single latest, no prev/change); gold_spot is "
                     "the GC=F USD/oz future")
    if notes:
        out["note"] = " · ".join(notes)
    return out
