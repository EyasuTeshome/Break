"""
Data-provider abstraction.

Every market-data source implements `MarketDataProvider`. The rest of the
system only ever sees a pandas DataFrame with this exact shape:

    index : tz-aware UTC DatetimeIndex (bar OPEN time), ascending, unique
    cols  : open, high, low, close, volume   (float64)

The last row may be the still-forming candle; `closed_only()` strips it.
To add a new source, subclass `MarketDataProvider`, implement `get_candles`
and register it in `app/data/factory.py`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone

import pandas as pd

from app.config import TIMEFRAMES

OHLCV_COLUMNS = ["open", "high", "low", "close", "volume"]


class MarketDataProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        """Return up to `limit` most recent candles (may include the forming one)."""

    async def get_latest_price(self, symbol: str) -> float | None:
        """Latest traded/mid price. Default: last close of the 1m series."""
        df = await self.get_candles(symbol, "1m", 2)
        return float(df["close"].iloc[-1]) if len(df) else None

    def now(self) -> datetime:
        """Provider clock (the mock provider may run simulated time)."""
        return datetime.now(timezone.utc)

    async def close(self) -> None:  # pragma: no cover - optional hook
        """Release network sessions etc."""


def timeframe_delta(timeframe: str) -> pd.Timedelta:
    return pd.Timedelta(minutes=TIMEFRAMES[timeframe])


def pandas_rule(timeframe: str) -> str:
    return f"{TIMEFRAMES[timeframe]}min"


def normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce any provider output into the canonical OHLCV frame."""
    df = df.copy()
    if "volume" not in df.columns:
        df["volume"] = 0.0
    df = df[OHLCV_COLUMNS].astype("float64")
    idx = pd.DatetimeIndex(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df.index = idx
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df.dropna()


def resample_ohlcv(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Aggregate a lower-timeframe OHLCV frame into `timeframe` bars."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    out = df.resample(pandas_rule(timeframe), label="left", closed="left").agg(agg)
    return out.dropna(subset=["open"])


def closed_only(df: pd.DataFrame, timeframe: str, now: datetime) -> pd.DataFrame:
    """Drop the last bar if it has not closed yet at `now` (prevents repainting)."""
    if df.empty:
        return df
    last_open = df.index[-1]
    if last_open + timeframe_delta(timeframe) > pd.Timestamp(now):
        return df.iloc[:-1]
    return df
