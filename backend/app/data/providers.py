"""
Live / historical data adapters.

* CSVProvider        - historical OHLCV file (backtesting, offline work)
* TwelveDataProvider - REST time_series (free tier: 8 req/min, 800/day)
* OandaProvider      - OANDA v20 REST candles (practice or live account)
* ApiNinjasProvider  - spot gold price only; candles are built from polled ticks
* MT5Provider        - MetaTrader 5 terminal via the `MetaTrader5` package (Windows)

All adapters return the canonical frame described in `app/data/base.py`.
NOTE: the network adapters follow each vendor's public docs but must be
verified against your own account (symbols and permissions differ per plan).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

from app.data.base import (
    MarketDataProvider,
    normalize_ohlcv,
    pandas_rule,
    resample_ohlcv,
)


# --------------------------------------------------------------------- CSV
class CSVProvider(MarketDataProvider):
    """
    Reads a CSV with columns: time,open,high,low,close[,volume]
    (`time` parseable by pandas; assumed UTC if naive). The file may be in any
    timeframe <= the requested one; it is resampled up on demand.
    """

    name = "csv"

    def __init__(self, path: str):
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(
                f"CSV file '{path}' not found. Generate a sample with "
                "`python -m scripts.make_sample_csv` or set CSV_PATH."
            )
        raw = pd.read_csv(p)
        raw.columns = [c.strip().lower() for c in raw.columns]
        time_col = next(c for c in raw.columns if c in ("time", "datetime", "date", "timestamp"))
        raw.index = pd.to_datetime(raw[time_col], utc=True)
        self._base = normalize_ohlcv(raw)
        self._cache: dict[str, pd.DataFrame] = {}

    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        if timeframe not in self._cache:
            self._cache[timeframe] = resample_ohlcv(self._base, timeframe)
        return self._cache[timeframe].iloc[-limit:].copy()

    def now(self) -> datetime:
        # Treat every bar of a historical file as closed.
        return datetime.now(timezone.utc).replace(year=9999)


# --------------------------------------------------------------- Twelve Data
class TwelveDataProvider(MarketDataProvider):
    name = "twelvedata"
    URL = "https://api.twelvedata.com/time_series"
    INTERVALS = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h", "1d": "1day"}

    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError("TWELVEDATA_API_KEY is required for DATA_PROVIDER=twelvedata")
        self.api_key = api_key
        self.client = httpx.AsyncClient(timeout=15)

    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        params = {
            "symbol": symbol, "interval": self.INTERVALS[timeframe],
            "outputsize": min(limit, 5000), "timezone": "UTC", "apikey": self.api_key,
        }
        r = await self.client.get(self.URL, params=params)
        r.raise_for_status()
        data = r.json()
        if data.get("status") == "error":
            raise RuntimeError(f"Twelve Data error: {data.get('message')}")
        df = pd.DataFrame(data["values"])
        df.index = pd.to_datetime(df["datetime"], utc=True)
        return normalize_ohlcv(df)

    async def close(self) -> None:
        await self.client.aclose()


# --------------------------------------------------------------------- OANDA
class OandaProvider(MarketDataProvider):
    name = "oanda"
    GRANULARITY = {"1m": "M1", "5m": "M5", "15m": "M15", "1h": "H1", "4h": "H4", "1d": "D"}

    def __init__(self, api_key: str, environment: str = "practice"):
        if not api_key:
            raise ValueError("OANDA_API_KEY is required for DATA_PROVIDER=oanda")
        host = "api-fxtrade.oanda.com" if environment == "live" else "api-fxpractice.oanda.com"
        self.client = httpx.AsyncClient(
            base_url=f"https://{host}/v3", timeout=15,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        instrument = symbol.replace("/", "_")  # XAU/USD -> XAU_USD
        params = {"granularity": self.GRANULARITY[timeframe], "count": min(limit, 5000),
                  "price": "M", "alignmentTimezone": "UTC", "dailyAlignment": 0}
        r = await self.client.get(f"/instruments/{instrument}/candles", params=params)
        r.raise_for_status()
        rows = [
            {"time": c["time"], "open": c["mid"]["o"], "high": c["mid"]["h"],
             "low": c["mid"]["l"], "close": c["mid"]["c"], "volume": c["volume"]}
            for c in r.json()["candles"]
        ]
        df = pd.DataFrame(rows)
        df.index = pd.to_datetime(df["time"], utc=True)
        return normalize_ohlcv(df)

    async def close(self) -> None:
        await self.client.aclose()


# ---------------------------------------------------------------- API Ninjas
class ApiNinjasProvider(MarketDataProvider):
    """
    API Ninjas' gold endpoint returns only the current spot price, so this
    adapter polls it and aggregates ticks into 1-minute candles in memory,
    resampling to higher timeframes on request. Optionally back-fill history
    from a CSV (`history_csv`) so analysis can start immediately; otherwise
    the engine waits until enough bars have accumulated.
    """

    name = "apininjas"
    URL = "https://api.api-ninjas.com/v1/goldprice"

    def __init__(self, api_key: str, history_csv: str | None = None, min_poll_seconds: float = 10):
        if not api_key:
            raise ValueError("APININJAS_API_KEY is required for DATA_PROVIDER=apininjas")
        self.client = httpx.AsyncClient(timeout=10, headers={"X-Api-Key": api_key})
        self.min_poll = min_poll_seconds
        self._last_poll = 0.0
        self._ticks: list[tuple[pd.Timestamp, float]] = []
        self._history = None
        if history_csv and Path(history_csv).exists():
            self._history = CSVProvider(history_csv)._base
        self._lock = asyncio.Lock()

    async def _poll(self) -> None:
        async with self._lock:
            loop = asyncio.get_running_loop()
            if loop.time() - self._last_poll < self.min_poll:
                return
            self._last_poll = loop.time()
            r = await self.client.get(self.URL)
            r.raise_for_status()
            price = float(r.json()["price"])
            self._ticks.append((pd.Timestamp.now(tz="UTC"), price))
            self._ticks = self._ticks[-200_000:]

    async def get_latest_price(self, symbol: str) -> float | None:
        await self._poll()
        return self._ticks[-1][1] if self._ticks else None

    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        await self._poll()
        frames = []
        if self._history is not None:
            frames.append(self._history)
        if self._ticks:
            t = pd.DataFrame(self._ticks, columns=["time", "price"]).set_index("time")["price"]
            ohlc = t.resample("1min").ohlc().dropna()
            ohlc["volume"] = t.resample("1min").count()
            frames.append(ohlc)
        if not frames:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        base = normalize_ohlcv(pd.concat(frames))
        return resample_ohlcv(base, timeframe).iloc[-limit:]

    async def close(self) -> None:
        await self.client.aclose()


# ------------------------------------------------------------ MetaTrader 5
class MT5Provider(MarketDataProvider):
    """Requires Windows + a running MT5 terminal + `pip install MetaTrader5`."""

    name = "mt5"

    def __init__(self, symbol_override: str = "XAUUSD"):
        import MetaTrader5 as mt5  # noqa: N813 - optional dependency

        if not mt5.initialize():
            raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")
        self.mt5 = mt5
        self.symbol = symbol_override
        self.tf_map = {
            "1m": mt5.TIMEFRAME_M1, "5m": mt5.TIMEFRAME_M5, "15m": mt5.TIMEFRAME_M15,
            "1h": mt5.TIMEFRAME_H1, "4h": mt5.TIMEFRAME_H4, "1d": mt5.TIMEFRAME_D1,
        }

    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        rates = await asyncio.to_thread(
            self.mt5.copy_rates_from_pos, self.symbol, self.tf_map[timeframe], 0, limit
        )
        df = pd.DataFrame(rates)
        df.index = pd.to_datetime(df["time"], unit="s", utc=True)
        df = df.rename(columns={"tick_volume": "volume"})
        return normalize_ohlcv(df)


__all__ = [
    "CSVProvider", "TwelveDataProvider", "OandaProvider", "ApiNinjasProvider", "MT5Provider",
    "pandas_rule",
]
