"""
Download recent COMEX gold futures (GC=F) candles from Yahoo Finance into
CSV files the app can read (DATA_PROVIDER=csv or backtests).

    python -m scripts.fetch_yahoo_gold --range 1mo --interval 15m

NOTE: GC=F is the front-month FUTURES contract, not spot XAU/USD. It moves
almost identically but usually trades a few dollars above spot. Yahoo limits
intraday history (e.g. 15m: last ~60 days, 1h: last ~730 days). Data is for
personal/educational use under Yahoo's terms.
"""

import argparse
import json
import urllib.request
from pathlib import Path

import pandas as pd

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={iv}"


def fetch(symbol: str, rng: str, interval: str) -> pd.DataFrame:
    req = urllib.request.Request(URL.format(sym=symbol, rng=rng, iv=interval),
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)["chart"]["result"][0]
    q = data["indicators"]["quote"][0]
    df = pd.DataFrame(
        {"open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"], "volume": q["volume"]},
        index=pd.to_datetime(data["timestamp"], unit="s", utc=True),
    )
    return df.dropna(subset=["open", "high", "low", "close"]).rename_axis("time")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="GC=F")
    ap.add_argument("--range", default="1mo")
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = a.out or f"data/gold_{a.range}_{a.interval}.csv"
    df = fetch(a.symbol, a.range, a.interval)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    df.round(2).to_csv(out)
    print(f"{out}: {len(df)} candles {df.index[0]} -> {df.index[-1]}")
