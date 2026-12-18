"""
Swing detection and Support / Resistance ZONE construction.

Pipeline
--------
1. Swings: a bar is a swing high if its high is strictly above the previous
   `swing_left` highs and >= the next `swing_right` highs (mirror for lows).
   A swing is only *known* `swing_right` bars later, and because this runs on
   whatever slice of history it is given, it never peeks into the future.
2. Clustering: swing prices are sorted and chained together while the gap to
   the cluster is <= `zone_cluster_atr` x ATR. Each cluster becomes a zone
   [low, high] (thickness clamped between min/max ATR widths).
3. Scoring: for every zone we count
     - swings that formed it,
     - touch episodes (bars that traded into the zone, separated by a cooldown),
     - rejections (touch bars where only the wick entered; body stayed outside),
   and blend them with recency into a 0-100 strength score.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from app.config import StrategyConfig


@dataclass
class Zone:
    low: float
    high: float
    mid: float
    kind: str  # "support" | "resistance" (relative to the latest close)
    strength: float  # 0..100
    swing_highs: int
    swing_lows: int
    touches: int
    rejections: int
    last_touch: str | None  # ISO time of the most recent touch

    def to_dict(self) -> dict:
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def find_swings(df: pd.DataFrame, left: int, right: int) -> tuple[pd.Series, pd.Series]:
    """Boolean Series marking swing highs and swing lows (at the pivot bar)."""
    high, low = df["high"], df["low"]
    left_max = high.shift(1).rolling(left, min_periods=left).max()
    right_max = high[::-1].shift(1).rolling(right, min_periods=right).max()[::-1]
    left_min = low.shift(1).rolling(left, min_periods=left).min()
    right_min = low[::-1].shift(1).rolling(right, min_periods=right).min()[::-1]
    swing_high = (high > left_max) & (high >= right_max)
    swing_low = (low < left_min) & (low <= right_min)
    return swing_high.fillna(False), swing_low.fillna(False)


def _count_touches(
    opens: np.ndarray, highs: np.ndarray, lows: np.ndarray, closes: np.ndarray,
    z_low: float, z_high: float, cooldown: int,
) -> tuple[int, int, int]:
    """Return (touch episodes, rejections, index of last touch or -1)."""
    touching = (lows <= z_high) & (highs >= z_low)
    idx = np.flatnonzero(touching)
    if idx.size == 0:
        return 0, 0, -1
    # A new episode starts when the gap since the previous touching bar > cooldown.
    episodes = 1 + int(np.sum(np.diff(idx) > cooldown))
    # Rejection = only the WICK entered the zone; the body stayed outside on one side.
    body_above = (np.minimum(opens, closes) > z_high)
    body_below = (np.maximum(opens, closes) < z_low)
    rejected = touching & (body_above | body_below)
    return episodes, int(rejected.sum()), int(idx[-1])


def build_zones(df: pd.DataFrame, cfg: StrategyConfig, atr_value: float | None = None) -> list[Zone]:
    """Build S/R zones from the last `cfg.zone_lookback` bars of `df`."""
    window = df.iloc[-cfg.zone_lookback :]
    if len(window) < cfg.swing_left + cfg.swing_right + 5:
        return []
    if atr_value is None or not math.isfinite(atr_value):
        atr_value = float((window["high"] - window["low"]).tail(50).mean())
    if atr_value <= 0:
        return []

    sh, sl = find_swings(window, cfg.swing_left, cfg.swing_right)
    points = [(p, "H") for p in window["high"][sh]] + [(p, "L") for p in window["low"][sl]]
    if not points:
        return []
    points.sort(key=lambda x: x[0])

    # --- chain clustering on price
    clusters: list[list[tuple[float, str]]] = [[points[0]]]
    for price, kind in points[1:]:
        if price - clusters[-1][-1][0] <= cfg.zone_cluster_atr * atr_value:
            clusters[-1].append((price, kind))
        else:
            clusters.append([(price, kind)])

    opens, highs = window["open"].to_numpy(), window["high"].to_numpy()
    lows, closes = window["low"].to_numpy(), window["close"].to_numpy()
    last_close = float(closes[-1])
    n = len(window)
    zones: list[Zone] = []
    for cl in clusters:
        if len(cl) < cfg.zone_min_swings:
            continue
        prices = np.array([p for p, _ in cl])
        z_low, z_high = float(prices.min()), float(prices.max())
        centre = float(np.median(prices))
        min_w, max_w = cfg.zone_min_width_atr * atr_value, cfg.zone_max_width_atr * atr_value
        if z_high - z_low < min_w:
            z_low, z_high = centre - min_w / 2, centre + min_w / 2
        elif z_high - z_low > max_w:
            z_low, z_high = centre - max_w / 2, centre + max_w / 2

        touches, rejections, last_idx = _count_touches(
            opens, highs, lows, closes, z_low, z_high, cfg.zone_touch_cooldown
        )
        n_high = sum(1 for _, k in cl if k == "H")
        n_low = len(cl) - n_high
        raw = 1.5 * len(cl) + 1.0 * touches + 1.0 * rejections
        recency = 0.6 + 0.4 * ((last_idx + 1) / n if last_idx >= 0 else 0)
        strength = 100 * (1 - math.exp(-raw / 15)) * recency
        mid = (z_low + z_high) / 2
        zones.append(
            Zone(
                low=z_low, high=z_high, mid=mid,
                kind="support" if mid < last_close else "resistance",
                strength=round(strength, 1), swing_highs=n_high, swing_lows=n_low,
                touches=touches, rejections=rejections,
                last_touch=window.index[last_idx].isoformat() if last_idx >= 0 else None,
            )
        )

    zones.sort(key=lambda z: z.strength, reverse=True)
    zones = zones[: cfg.zone_max_count]
    zones.sort(key=lambda z: z.mid)
    return zones
