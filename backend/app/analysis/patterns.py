"""
Vectorised candlestick pattern recognition.

Each detector returns a boolean Series aligned to the input. A pattern is
attached to the bar on which it COMPLETES (e.g. the 3rd candle of a Morning
Star), so it is fully known once that bar closes. Candles smaller than
`pattern_min_range_atr` x ATR are ignored to filter out noise.

Detected: Bullish/Bearish Engulfing, Hammer (bullish pin bar),
Shooting Star (bearish pin bar), Doji, Morning Star, Evening Star.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.config import StrategyConfig

# name -> (direction, base quality 0..1). Direction 0 = neutral.
PATTERNS: dict[str, tuple[int, float]] = {
    "Bullish Engulfing": (1, 0.80),
    "Bearish Engulfing": (-1, 0.80),
    "Hammer / Bullish Pin Bar": (1, 0.75),
    "Shooting Star / Bearish Pin Bar": (-1, 0.75),
    "Morning Star": (1, 0.90),
    "Evening Star": (-1, 0.90),
    "Doji": (0, 0.35),
}


@dataclass
class PatternHit:
    time: str
    index: int
    name: str
    direction: int  # +1 bullish, -1 bearish, 0 neutral
    quality: float  # 0..1
    high: float
    low: float

    def to_dict(self) -> dict:
        return {**self.__dict__, "quality": round(self.quality, 2)}


def detect_patterns(df: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
    """Return a boolean DataFrame (one column per pattern). Requires an 'atr' column."""
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    upper = h - pd.concat([o, c], axis=1).max(axis=1)
    lower = pd.concat([o, c], axis=1).min(axis=1) - l
    bull, bear = c > o, c < o
    big_enough = rng >= cfg.pattern_min_range_atr * df["atr"]

    po, pc, pbody = o.shift(1), c.shift(1), body.shift(1)
    bull_engulf = bear.shift(1, fill_value=False) & bull & (c >= po) & (o <= pc) & (body > pbody) & big_enough
    bear_engulf = bull.shift(1, fill_value=False) & bear & (c <= po) & (o >= pc) & (body > pbody) & big_enough

    hammer = (
        (lower >= cfg.pin_wick_body_ratio * body)
        & (lower >= cfg.pin_wick_range_frac * rng)
        & (upper <= cfg.pin_opposite_wick_frac * rng)
        & big_enough
    )
    shooting = (
        (upper >= cfg.pin_wick_body_ratio * body)
        & (upper >= cfg.pin_wick_range_frac * rng)
        & (lower <= cfg.pin_opposite_wick_frac * rng)
        & big_enough
    )
    doji = (body <= cfg.doji_body_frac * rng) & big_enough & ~hammer & ~shooting

    # Three-candle stars: big candle, small "star", strong reversal candle
    # closing beyond the midpoint of the first candle's body.
    o2, c2, body2 = o.shift(2), c.shift(2), body.shift(2)
    body1 = body.shift(1)
    avg_body = body.rolling(20, min_periods=5).mean()
    first_big = body2 >= avg_body.shift(2)
    small_mid = body1 <= cfg.star_small_body_frac * body2
    morning = (c2 < o2) & first_big & small_mid & bull & (c >= (o2 + c2) / 2) & big_enough
    evening = (c2 > o2) & first_big & small_mid & bear & (c <= (o2 + c2) / 2) & big_enough

    return pd.DataFrame(
        {
            "Bullish Engulfing": bull_engulf,
            "Bearish Engulfing": bear_engulf,
            "Hammer / Bullish Pin Bar": hammer,
            "Shooting Star / Bearish Pin Bar": shooting,
            "Morning Star": morning,
            "Evening Star": evening,
            "Doji": doji,
        },
        index=df.index,
    ).fillna(False).astype(bool)


def pattern_hits(df: pd.DataFrame, flags: pd.DataFrame, start: int = 0) -> list[PatternHit]:
    """Flatten the boolean frame into a list of hits from bar `start` onward."""
    hits: list[PatternHit] = []
    rng = (df["high"] - df["low"]).to_numpy()
    atr = df["atr"].to_numpy()
    sub = flags.iloc[start:]
    rows, cols = np.nonzero(sub.to_numpy())
    for r, ci in zip(rows, cols):
        i = start + int(r)
        name = flags.columns[ci]
        direction, base = PATTERNS[name]
        # Bigger-than-usual candles get a small quality bonus (max +0.1).
        size_bonus = 0.0 if not np.isfinite(atr[i]) or atr[i] == 0 else min(0.1, 0.05 * (rng[i] / atr[i] - 1))
        hits.append(
            PatternHit(
                time=df.index[i].isoformat(), index=i, name=name, direction=direction,
                quality=float(np.clip(base + size_bonus, 0, 1)),
                high=float(df["high"].iloc[i]), low=float(df["low"].iloc[i]),
            )
        )
    return hits
