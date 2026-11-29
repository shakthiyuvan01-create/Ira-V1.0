"""Live information: internet speed, crypto and stock prices, cricket scores.

Ported from the owner's Brahma Sol "features" (speed test, crypto price, stock
price, live cricket) and rewritten for IRA: one tool, no new dependencies, and
measured numbers only. When a measurement fails, IRA says so instead of
reporting estimated values.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

import requests

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) IRA-assistant"}


def _speed_test() -> str:
    # Latency: median of five small requests to Cloudflare's edge.
    pings = []
    for _ in range(5):
        t0 = time.perf_counter()
        requests.get("https://speed.cloudflare.com/__down?bytes=0", headers=_UA, timeout=5)
        pings.append((time.perf_counter() - t0) * 1000)
    ping = sorted(pings)[len(pings) // 2]

    size = 25_000_000
    t0 = time.perf_counter()
    received = 0
    with requests.get(f"https://speed.cloudflare.com/__down?bytes={size}", headers=_UA,
                      timeout=30, stream=True) as r:
        r.raise_for_status()
        for chunk in r.iter_content(1 << 16):
            received += len(chunk)
    down = received * 8 / (time.perf_counter() - t0) / 1e6

    payload = b"0" * 8_000_000
    t0 = time.perf_counter()
    requests.post("https://speed.cloudflare.com/__up", data=payload, headers=_UA, timeout=30)
    up = len(payload) * 8 / (time.perf_counter() - t0) / 1e6

    return (f"Internet speed: {down:.1f} Mbps download, {up:.1f} Mbps upload, "
            f"{ping:.0f} ms latency (measured against Cloudflare).")


def _crypto(coin: str) -> str:
    coin_id = (coin or "bitcoin").strip().lower().replace(" ", "-")
    aliases = {"btc": "bitcoin", "eth": "ethereum", "sol": "solana", "doge": "dogecoin",
               "xrp": "ripple", "ada": "cardano", "bnb": "binancecoin"}
    coin_id = aliases.get(coin_id, coin_id)
    r = requests.get("https://api.coingecko.com/api/v3/simple/price",
                     params={"ids": coin_id, "vs_currencies": "usd,inr",
                             "include_24hr_change": "true"},
                     headers=_UA, timeout=10)
    r.raise_for_status()
    data = r.json().get(coin_id)
    if not data:
        return f"I couldn't find a coin called '{coin}'. Try its full name, such as ethereum."
    change = data.get("usd_24h_change")
    trend = f", {change:+.2f}% over 24 hours" if change is not None else ""
    return (f"{coin_id.replace('-', ' ').title()} is ${data['usd']:,.2f} "
            f"(Rs {data.get('inr', 0):,.0f}){trend}.")


def _stock(symbol: str) -> str:
    symbol = (symbol or "").strip().upper()
    if not symbol:
        return "Tell me the stock symbol, for example AAPL, or RELIANCE.NS for NSE."
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                     params={"range": "5d", "interval": "1d"}, headers=_UA, timeout=10)
    if r.status_code == 404:
        return f"I couldn't find the stock symbol {symbol}."
    r.raise_for_status()
    result = (r.json().get("chart") or {}).get("result") or []
    if not result:
        return f"No market data came back for {symbol}."
    meta = result[0].get("meta") or {}
    price = meta.get("regularMarketPrice")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    currency = meta.get("currency", "")
    name = meta.get("longName") or meta.get("shortName") or symbol
    if price is None:
        return f"No current price is available for {symbol}."
    change = f", {((price - prev) / prev * 100):+.2f}% from the previous close" if prev else ""
    return f"{name} ({symbol}) is at {price:,.2f} {currency}{change}."


def _cricket(limit: int = 5) -> str:
    r = requests.get("https://static.cricinfo.com/rss/livescores.xml", headers=_UA, timeout=10)
    r.raise_for_status()
    items = ET.fromstring(r.content).findall(".//item")
    titles = [re.sub(r"\s+", " ", (i.findtext("title") or "")).strip() for i in items]
    titles = [t for t in titles if t][:limit]
    if not titles:
        return "There are no live cricket matches listed right now."
    return "Live cricket: " + "; ".join(titles) + "."


def live_info(parameters: dict | None = None, player=None) -> str:
    p = parameters or {}
    kind = (p.get("kind") or p.get("action") or "").strip().lower()
    try:
        if kind in ("speed_test", "speed", "internet_speed"):
            if player is not None:
                try:
                    player.write_log("SYS: Running internet speed test...")
                except Exception:
                    pass
            return _speed_test()
        if kind in ("crypto", "crypto_price"):
            return _crypto(p.get("symbol") or p.get("query") or "bitcoin")
        if kind in ("stock", "stock_price"):
            return _stock(p.get("symbol") or p.get("query") or "")
        if kind in ("cricket", "cricket_scores"):
            return _cricket()
        return "Choose one of: speed_test, crypto, stock, cricket."
    except requests.RequestException as exc:
        return f"I couldn't reach the data source: {exc}"


TOOL = {
    "name": "live_info",
    "description": (
        "Live information: internet speed test (download, upload, latency), "
        "cryptocurrency price, stock price, and live cricket scores."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "kind": {"type": "STRING", "description": "speed_test | crypto | stock | cricket"},
            "symbol": {"type": "STRING", "description": "Coin name (bitcoin, ethereum) or stock symbol (AAPL, TCS.NS)"},
        },
        "required": ["kind"],
    },
    "handler": live_info,
}
