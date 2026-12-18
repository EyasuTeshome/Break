"""
Write a synthetic XAU/USD OHLCV CSV (for DATA_PROVIDER=csv or offline backtests).

    python -m scripts.make_sample_csv --timeframe 15m --out data/xauusd_sample.csv

For real backtests, replace it with exported broker/vendor history using the
columns: time,open,high,low,close,volume (UTC).
"""

import argparse
import asyncio
from pathlib import Path

from app.config import AppSettings
from app.data.base import closed_only
from app.data.mock_provider import MockProvider


async def main(timeframe: str, out: str) -> None:
    provider = MockProvider(AppSettings())
    df = closed_only(await provider.get_candles("XAU/USD", timeframe, 5000), timeframe, provider.now())
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    df.rename_axis("time").to_csv(out)
    print(f"wrote {len(df)} {timeframe} candles to {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeframe", default="15m")
    ap.add_argument("--out", default="data/xauusd_sample.csv")
    a = ap.parse_args()
    asyncio.run(main(a.timeframe, a.out))
