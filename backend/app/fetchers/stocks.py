from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) KindleDashboard/1.0"}

STOCK_RANGES = {
    "1d": ("1d", "5m", "Today"),
    "5d": ("5d", "30m", "Past 5 Days"),
    "1mo": ("1mo", "1d", "Past Month"),
    "6mo": ("6mo", "1d", "Past 6 Months"),
    "1y": ("1y", "1wk", "Past Year"),
}


async def fetch_stock_news(symbol: str, name: str = "", limit: int = 6) -> List[Dict[str, Any]]:
    """Fetch recent news headlines for a stock/crypto ticker from Yahoo Finance search."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []

    queries: List[str] = [sym]
    cleaned_name = (name or "").strip()
    for suffix in (" USD", " - USD", " Inc.", " Inc", " Corp.", " Corp", " Corporation"):
        if cleaned_name.endswith(suffix):
            cleaned_name = cleaned_name[: -len(suffix)].strip()
    if cleaned_name and cleaned_name.upper() != sym:
        queries.append(cleaned_name)
    elif "-" in sym:
        base = sym.split("-", 1)[0].strip()
        if base and base != sym:
            queries.append(base)

    now_ts = time.time()
    url = "https://query1.finance.yahoo.com/v1/finance/search"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            raw_news: List[Dict[str, Any]] = []
            for q in queries:
                resp = await client.get(
                    url,
                    params={"q": q, "newsCount": limit, "quotesCount": 0},
                    headers=HEADERS,
                )
                if resp.status_code != 200:
                    continue
                items = resp.json().get("news") or []
                if items:
                    raw_news = items
                    break
        out: List[Dict[str, Any]] = []
        for item in raw_news[:limit]:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            pub = str(item.get("publisher") or "").strip()
            ts = item.get("providerPublishTime")
            age = ""
            if isinstance(ts, (int, float)) and ts > 0:
                diff = max(0, int(now_ts - float(ts)))
                if diff < 3600:
                    age = f"{max(1, diff // 60)}m ago"
                elif diff < 86400:
                    age = f"{diff // 3600}h ago"
                else:
                    age = f"{diff // 86400}d ago"
            out.append({"title": title, "publisher": pub, "age": age})
        return out
    except Exception:
        return []


async def fetch_stock_detail(
    symbol: str,
    range_key: str = "1d",
    tz_name: str = "America/New_York",
) -> Dict[str, Any]:
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"symbol": "", "error": "No ticker symbol configured."}
    rk = range_key if range_key in STOCK_RANGES else "1d"
    y_range, y_interval, range_label = STOCK_RANGES[rk]
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(url, params={"range": y_range, "interval": y_interval}, headers=HEADERS)
            resp.raise_for_status()
            result = (resp.json().get("chart", {}).get("result") or [None])[0]
        if not result:
            return {"symbol": sym, "range": rk, "range_label": range_label, "error": "Ticker not found."}
        meta = result.get("meta", {})
        price = float(meta.get("regularMarketPrice", 0.0))
        prev_close = float(meta.get("chartPreviousClose", meta.get("previousClose", price)) or price)
        timestamps = result.get("timestamp") or []
        quote_ind = (result.get("indicators", {}).get("quote") or [{}])[0]
        closes_raw = quote_ind.get("close") or []
        reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
        day_start = reg.get("start")
        day_end = reg.get("end")
        day_span = (day_end - day_start) if (rk == "1d" and day_start and day_end and day_end > day_start) else None

        paired: List[tuple[float, float, Optional[int]]] = []
        valid_pairs = [(i, c) for i, c in enumerate(closes_raw) if c is not None]
        n_valid = max(1, len(valid_pairs) - 1)
        for pos, (idx_p, c) in enumerate(valid_pairs):
            val = float(c)
            ts = int(timestamps[idx_p]) if (idx_p < len(timestamps) and timestamps[idx_p] is not None) else None
            if day_span and ts is not None:
                frac = max(0.0, min(1.0, (float(ts) - float(day_start)) / float(day_span)))
            else:
                frac = pos / n_valid
            paired.append((frac, val, ts))

        if len(paired) > 64:
            step = (len(paired) - 1) / 63.0
            sampled = [paired[round(i * step)] for i in range(64)]
        else:
            sampled = paired

        history_x = [round(p[0], 4) for p in sampled]
        history = [p[1] for p in sampled]

        if rk == "1d":
            ref_price = prev_close
        else:
            ref_price = history[0] if history else prev_close
        delta = price - ref_price
        pct = (delta / ref_price * 100.0) if ref_price else 0.0

        try:
            tz = ZoneInfo(tz_name or "America/New_York")
        except Exception:
            tz = timezone.utc

        def _fmt_ts(ts_val: Optional[int]) -> str:
            if not ts_val:
                return ""
            dt = datetime.fromtimestamp(ts_val, tz=tz)
            if rk == "1d":
                return dt.strftime("%-I:%M %p")
            if rk in ("5d", "1mo", "6mo"):
                return dt.strftime("%b %-d")
            return dt.strftime("%b %Y")

        if rk == "1d" and day_start and day_end:
            start_lbl = _fmt_ts(int(day_start))
            end_lbl = _fmt_ts(int(day_end))
        elif sampled:
            start_lbl = _fmt_ts(sampled[0][2])
            end_lbl = _fmt_ts(sampled[-1][2])
        else:
            start_lbl, end_lbl = "", ""

        return {
            "symbol": sym,
            "name": str(meta.get("shortName") or meta.get("longName") or sym).strip(),
            "exchange": str(meta.get("exchangeName") or "").strip(),
            "currency": str(meta.get("currency") or "USD").strip(),
            "range": rk,
            "range_label": range_label,
            "price": price,
            "prev_close": prev_close,
            "delta": delta,
            "pct": pct,
            "day_high": meta.get("regularMarketDayHigh"),
            "day_low": meta.get("regularMarketDayLow"),
            "high_52w": meta.get("fiftyTwoWeekHigh"),
            "low_52w": meta.get("fiftyTwoWeekLow"),
            "volume": meta.get("regularMarketVolume"),
            "history": history,
            "history_x": history_x,
            "start_label": start_lbl,
            "end_label": end_lbl,
            "error": None,
        }
    except Exception as exc:
        return {"symbol": sym, "range": rk, "range_label": range_label, "error": str(exc)}


async def _fetch_one(client: httpx.AsyncClient, symbol: str) -> Dict[str, Any]:
    sym = symbol.strip().upper()
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    params = {"range": "1d", "interval": "5m"}
    try:
        resp = await client.get(url, params=params, headers=HEADERS)
        resp.raise_for_status()
        result = (resp.json().get("chart", {}).get("result") or [None])[0]
        if not result:
            return {"symbol": sym, "error": "Not found"}
        meta = result.get("meta", {})
        price = float(meta.get("regularMarketPrice", 0.0))
        prev = float(meta.get("chartPreviousClose", meta.get("previousClose", price)) or price)
        timestamps = result.get("timestamp") or []
        closes_raw = (result.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
        reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
        day_start = reg.get("start")
        day_end = reg.get("end")
        day_span = (day_end - day_start) if (day_start and day_end and day_end > day_start) else None

        paired: List[tuple[float, float]] = []
        for idx_p, c in enumerate(closes_raw):
            if c is None:
                continue
            val = float(c)
            if day_span and idx_p < len(timestamps) and timestamps[idx_p] is not None:
                frac = max(0.0, min(1.0, (float(timestamps[idx_p]) - float(day_start)) / float(day_span)))
            else:
                frac = idx_p / max(1, len(closes_raw) - 1)
            paired.append((frac, val))

        # Downsample dense 24h crypto/intraday series to <= 48 crisp points (always preserving latest point)
        if len(paired) > 48:
            step = (len(paired) - 1) / 47.0
            sampled = [paired[round(i * step)] for i in range(48)]
        else:
            sampled = paired
        history_x = [round(p[0], 4) for p in sampled]
        history = [p[1] for p in sampled]
        delta = price - prev
        pct = (delta / prev * 100.0) if prev else 0.0
        return {
            "symbol": sym,
            "price": price,
            "prev_close": prev,
            "delta": delta,
            "pct": pct,
            "history": history,
            "history_x": history_x,
            "error": None,
        }
    except Exception as exc:
        return {"symbol": sym, "error": str(exc)}


async def fetch_stocks(settings: Dict[str, Any]) -> Dict[str, Any]:
    raw_syms = settings.get("symbols") or settings.get("symbol") or ["SPY", "AAPL", "MSFT", "BTC-USD"]
    if isinstance(raw_syms, str):
        symbols = [s.strip().upper() for s in raw_syms.replace("\n", ",").split(",") if s.strip()]
    else:
        symbols = [str(s).strip().upper() for s in raw_syms if str(s).strip()]

    if not symbols:
        return {"quotes": [], "empty_hint": "Add ticker symbols (e.g. SPY, AAPL, BTC-USD) in the Designer UI.", "error": None}

    async with httpx.AsyncClient(timeout=12.0) as client:
        quotes = await asyncio.gather(*(_fetch_one(client, s) for s in symbols[:8]))

    return {
        "quotes": list(quotes),
        "show_sparkline": bool(settings.get("show_sparkline", True)),
        "empty_hint": None,
        "error": None,
    }
