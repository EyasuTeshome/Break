"""
Synthetic XAU/USD data so the whole app runs out of the box (no API key).

How it works
------------
* For each timeframe a realistic history is generated on first request:
  regime-switching drift + mean reversion + occasional long-wick "pin" bars,
  scaled to gold-like volatility (~1.2 %/day by default). The history ends
  exactly at the shared current price, so all timeframes agree "now".
* A single live tick process (1 tick per simulated second) then drives the
  forming candle of every timeframe, rolling to a new candle when its period
  ends. Set MOCK_SPEED > 1 to run simulated time faster (great for demos:
  MOCK_SPEED=60 closes a 1m candle every real second).

The market runs 24/7 here; real gold closes on weekends. This data is for
development only and has no predictive value.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from app.config import TIMEFRAMES, AppSettings
from app.data.base import MarketDataProvider, pandas_rule

HISTORY_BARS = 2000  # generated per timeframe (enough for backtests)


class MockProvider(MarketDataProvider):
    name = "mock"

    def __init__(self, settings: AppSettings):
        self.speed = max(settings.mock_speed, 0.01)
        self.daily_vol = settings.mock_daily_vol
        self.base_price = settings.mock_base_price
        self.rng = np.random.default_rng(settings.mock_seed)
        self._real_start = time.monotonic()
        self._sim_start = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        self.price = self.base_price
        self._last_tick = self._sim_start
        self._series: dict[str, pd.DataFrame] = {}

    # ------------------------------------------------------------------ clock
    def now(self) -> datetime:
        elapsed = (time.monotonic() - self._real_start) * self.speed
        return self._sim_start + timedelta(seconds=elapsed)

    # --------------------------------------------------------------- public
    async def get_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        self._advance()
        df = self._ensure(timeframe)
        return df.iloc[-limit:].copy()

    async def get_latest_price(self, symbol: str) -> float | None:
        self._advance()
        return round(self.price, 2)

    # -------------------------------------------------------------- history
    def _ensure(self, tf: str) -> pd.DataFrame:
        if tf not in self._series:
            self._series[tf] = self._generate_history(tf, HISTORY_BARS)
        return self._series[tf]

    def _generate_history(self, tf: str, n: int) -> pd.DataFrame:
        minutes = TIMEFRAMES[tf]
        sigma = self.daily_vol * math.sqrt(minutes / 1440)
        rng = np.random.default_rng(self.rng.integers(1 << 31) + minutes)

        # Log-price path: regime drift + mean reversion around a wandering level.
        x = np.zeros(n + 1)
        level, drift, regime_left = 0.0, 0.0, 0
        for i in range(1, n + 1):
            if regime_left <= 0:
                drift = rng.normal(0, sigma * 0.15)
                regime_left = int(rng.integers(30, 150))
            regime_left -= 1
            level += rng.normal(0, sigma * 0.3)
            reversion = -0.04 * (x[i - 1] - level)
            x[i] = x[i - 1] + drift + reversion + rng.normal(0, sigma)
        x = x - x[-1] + math.log(self.price)  # end exactly at the live price
        closes = np.exp(x[1:])
        opens = np.exp(x[:-1])

        body_top = np.maximum(opens, closes)
        body_bot = np.minimum(opens, closes)
        wick_up = np.abs(rng.normal(0, sigma * 0.45, n)) * closes
        wick_dn = np.abs(rng.normal(0, sigma * 0.45, n)) * closes
        # Occasional long rejection wicks (pin bars) for realism.
        pins = rng.random(n) < 0.07
        side = rng.random(n) < 0.5
        long_wick = rng.uniform(1.2, 2.5, n) * sigma * closes
        wick_up = np.where(pins & side, long_wick, wick_up)
        wick_dn = np.where(pins & ~side, long_wick, wick_dn)

        highs = body_top + wick_up
        lows = body_bot - wick_dn
        vol = rng.lognormal(7, 0.4, n) * (1 + 50 * np.abs(closes - opens) / closes)

        now = pd.Timestamp(self.now()).floor(pandas_rule(tf))
        idx = pd.date_range(end=now - pd.Timedelta(minutes=minutes), periods=n, freq=pandas_rule(tf))
        hist = pd.DataFrame(
            {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vol}, index=idx
        )
        forming = pd.DataFrame(
            {"open": [self.price], "high": [self.price], "low": [self.price],
             "close": [self.price], "volume": [0.0]},
            index=pd.DatetimeIndex([now]),
        )
        return pd.concat([hist, forming]).round({"open": 2, "high": 2, "low": 2, "close": 2})

    # ------------------------------------------------------------ live ticks
    def _advance(self) -> None:
        """Generate ticks from the last tick up to the simulated 'now'."""
        now = self.now()
        n = int((now - self._last_tick).total_seconds())
        if n <= 0:
            return
        n = min(n, 200_000)
        sigma_s = self.daily_vol / math.sqrt(86_400)
        shocks = self.rng.normal(0, sigma_s, n)
        # Gentle pull back toward the base price keeps the walk bounded.
        log_p = math.log(self.price) + np.cumsum(shocks)
        log_p -= 1e-6 * (log_p - math.log(self.base_price))
        prices = np.round(np.exp(log_p), 2)
        times = pd.date_range(self._last_tick + timedelta(seconds=1), periods=n, freq="s")
        self.price = float(prices[-1])
        self._last_tick = self._last_tick + timedelta(seconds=n)
        for tf in list(self._series):
            self._apply_ticks(tf, times, prices)

    def _apply_ticks(self, tf: str, times: pd.DatetimeIndex, prices: np.ndarray) -> None:
        df = self._series[tf]
        buckets = times.floor(pandas_rule(tf))
        ticks = pd.DataFrame({"bucket": buckets, "price": prices})
        grouped = ticks.groupby("bucket", sort=True)["price"].agg(["first", "max", "min", "last", "count"])
        new_rows = []
        for bucket, row in grouped.iterrows():
            if bucket == df.index[-1]:
                df.iloc[-1, df.columns.get_loc("high")] = max(df["high"].iloc[-1], row["max"])
                df.iloc[-1, df.columns.get_loc("low")] = min(df["low"].iloc[-1], row["min"])
                df.iloc[-1, df.columns.get_loc("close")] = row["last"]
                df.iloc[-1, df.columns.get_loc("volume")] += row["count"]
            elif bucket > df.index[-1]:
                prev_close = new_rows[-1]["close"] if new_rows else df["close"].iloc[-1]
                new_rows.append({
                    "time": bucket, "open": prev_close,
                    "high": max(prev_close, row["max"]), "low": min(prev_close, row["min"]),
                    "close": row["last"], "volume": float(row["count"]),
                })
        if new_rows:
            add = pd.DataFrame(new_rows).set_index("time")
            add.index = pd.DatetimeIndex(add.index)
            df = pd.concat([df, add]).iloc[-(HISTORY_BARS + 1):]
        self._series[tf] = df
