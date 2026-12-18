"""
Confluence & signal-generation engine.

A BUY (mirror for SELL) is produced on a CLOSED candle only when:

  1. A bullish price-action pattern completed on that candle, AND
  2. the pattern's low traded into / within `zone_proximity_atr` x ATR of an
     S/R zone and the candle closed back above the zone midpoint (rejection),
  3. the stop (beyond the zone / pattern extreme + ATR buffer) is not wider
     than `max_sl_atr` x ATR,
  4. the nearest opposing zone leaves room for at least `tp1_min_rr`, and the
     final target (TP2) honours `min_rr`,
  5. optional filters pass (RSI not extreme against the trade, trend
     alignment if `require_trend_alignment`), and
  6. the blended confidence score >= `min_confidence`.

Otherwise the engine returns WAIT together with the reason it stood aside.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from app.analysis.levels import Zone
from app.analysis.patterns import PATTERNS
from app.config import StrategyConfig

# How many candles each pattern spans (for the SL extreme).
PATTERN_SPAN = {"Morning Star": 3, "Evening Star": 3, "Bullish Engulfing": 2, "Bearish Engulfing": 2}


@dataclass
class Signal:
    id: str
    symbol: str
    timeframe: str
    time: str  # open time of the signal candle (ISO, UTC)
    action: str  # BUY | SELL | WAIT
    confidence: float = 0.0
    entry: float | None = None
    entry_zone: tuple[float, float] | None = None
    sl: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    rr1: float | None = None
    rr2: float | None = None
    risk_per_oz: float | None = None
    patterns: list[str] = field(default_factory=list)
    zone: dict | None = None
    summary: str = ""
    reasons: list[str] = field(default_factory=list)
    indicators: dict = field(default_factory=dict)
    status: str = "active"  # active | tp1_hit | tp2_hit | stopped | breakeven | expired
    result_r: float | None = None
    closed_time: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    historical: bool = False  # True if produced by the startup back-fill

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("confidence", "entry", "sl", "tp1", "tp2", "rr1", "rr2", "risk_per_oz", "result_r"):
            if d[k] is not None:
                d[k] = round(float(d[k]), 2)
        if d["entry_zone"]:
            d["entry_zone"] = [round(float(x), 2) for x in d["entry_zone"]]
        return d


def _fmt(p: float) -> str:
    return f"${p:,.2f}"


def _finite(x) -> bool:
    return x is not None and isinstance(x, (int, float, np.floating)) and math.isfinite(x)


def _evaluate_direction(
    direction: int, df: pd.DataFrame, i: int, zones: list[Zone], names: list[str], cfg: StrategyConfig
) -> tuple[dict | None, str]:
    """Try to build a trade in `direction`. Returns (setup, reason_if_rejected)."""
    bar = df.iloc[i]
    close, atr = float(bar["close"]), float(bar["atr"])
    rsi, ema_f, ema_s = bar["rsi"], bar["ema_fast"], bar["ema_slow"]
    is_buy = direction == 1
    side = "BUY" if is_buy else "SELL"

    trigger = [n for n in names if PATTERNS[n][0] == direction]
    if not trigger and cfg.doji_can_trigger and "Doji" in names:
        trigger = ["Doji"]
    if not trigger:
        return None, ""

    span = max(PATTERN_SPAN.get(n, 1) for n in trigger)
    seg = df.iloc[max(0, i - span + 1) : i + 1]
    extreme = float(seg["low"].min()) if is_buy else float(seg["high"].max())
    tol = cfg.zone_proximity_atr * atr

    # ---- 1) zone rejection
    candidates = []
    for z in zones:
        if is_buy:
            reached = z.low - atr <= extreme <= z.high + tol
            rejected = close > z.mid
        else:
            reached = z.low - tol <= extreme <= z.high + atr
            rejected = close < z.mid
        if reached and rejected:
            candidates.append(z)
    if not candidates:
        key = "support" if is_buy else "resistance"
        near = [z for z in zones if (z.mid < close if is_buy else z.mid > close)]
        if near:
            nz = max(near, key=lambda z: z.mid) if is_buy else min(near, key=lambda z: z.mid)
            dist = abs(close - (nz.high if is_buy else nz.low)) / atr
            return None, (f"{trigger[0]} formed but not at a key {key} zone "
                          f"(nearest {_fmt(nz.low)}–{_fmt(nz.high)} is {dist:.1f} ATR away).")
        return None, f"{trigger[0]} formed but there is no {key} zone below/above price."
    zone = max(candidates, key=lambda z: z.strength)

    # ---- 2) hard filters
    if _finite(rsi) and cfg.block_rsi_extreme_against:
        if is_buy and rsi >= cfg.rsi_overbought:
            return None, f"{side} blocked: RSI {rsi:.1f} already overbought."
        if not is_buy and rsi <= cfg.rsi_oversold:
            return None, f"{side} blocked: RSI {rsi:.1f} already oversold."
    trend_ok = None
    if _finite(ema_s):
        trend_ok = close > ema_s if is_buy else close < ema_s
        if cfg.require_trend_alignment and not trend_ok:
            return None, f"{side} blocked: counter-trend (price {'below' if is_buy else 'above'} EMA{cfg.ema_slow})."

    # ---- 3) stop loss
    entry = close
    if is_buy:
        sl = min(extreme, zone.low) - cfg.sl_atr_buffer * atr
        risk = entry - sl
    else:
        sl = max(extreme, zone.high) + cfg.sl_atr_buffer * atr
        risk = sl - entry
    if risk <= 0:
        return None, "Invalid stop distance."
    if risk > cfg.max_sl_atr * atr:
        return None, f"{side} skipped: stop would be {risk / atr:.1f} ATR wide (max {cfg.max_sl_atr})."

    # ---- 4) targets at opposing zones
    buf = cfg.tp_zone_buffer_atr * atr
    if is_buy:
        tps = sorted(z.low - buf for z in zones if z.low - buf > entry + 0.1 * atr)
    else:
        tps = sorted((z.high + buf for z in zones if z.high + buf < entry - 0.1 * atr), reverse=True)
    rr = lambda tp: abs(tp - entry) / risk  # noqa: E731
    projected = ""
    if tps:
        tp1 = tps[0]
        if rr(tp1) < cfg.tp1_min_rr:
            opp = "resistance" if is_buy else "support"
            return None, (f"{side} skipped: next {opp} at {_fmt(tp1)} is too close "
                          f"(R:R {rr(tp1):.2f} < {cfg.tp1_min_rr}).")
        beyond = [t for t in tps[1:] if rr(t) >= cfg.min_rr]
        if rr(tp1) >= cfg.min_rr and len(tps) > 1:
            tp2 = tps[1]
        elif beyond:
            tp2 = beyond[0]
        else:
            step = max(cfg.min_rr, rr(tp1) + 1) * risk
            tp2 = entry + step if is_buy else entry - step
            projected = "tp2"
    else:
        tp1 = entry + direction * max(cfg.tp1_min_rr, 1.0) * risk
        tp2 = entry + direction * cfg.min_rr * risk
        projected = "both"

    # ---- 5) confidence
    qualities = [PATTERNS[n][1] for n in trigger]
    pattern_score = min(1.0, max(qualities) + 0.1 * (len(trigger) - 1))
    zone_score = zone.strength / 100
    if not cfg.use_trend_filter or not _finite(ema_s):
        trend_score = 0.5
    else:
        trend_score = 0.5 * float(trend_ok)
        if _finite(ema_f):
            trend_score += 0.5 * float(ema_f > ema_s if is_buy else ema_f < ema_s)
    if not _finite(rsi):
        rsi_score = 0.5
    elif is_buy:
        rsi_score = 1.0 if rsi <= cfg.rsi_oversold else 0.6 if rsi < 50 else 0.3
    else:
        rsi_score = 1.0 if rsi >= cfg.rsi_overbought else 0.6 if rsi > 50 else 0.3
    rr_score = min(1.0, rr(tp2) / (cfg.min_rr * 1.5))
    confidence = (
        cfg.w_pattern * pattern_score + cfg.w_zone * zone_score + cfg.w_trend * trend_score
        + cfg.w_rsi * rsi_score + cfg.w_rr * rr_score
    )

    # ---- 6) reasoning
    zone_kind = "support" if is_buy else "resistance"
    verb = "rejected" if len(trigger) == 1 else "(multiple patterns) rejected"
    summary = f"{' + '.join(trigger)} {verb} the {_fmt(zone.low)}–{_fmt(zone.high)} {zone_kind} zone"
    if _finite(rsi) and ((is_buy and rsi <= cfg.rsi_oversold) or (not is_buy and rsi >= cfg.rsi_overbought)):
        summary += f" with RSI {'oversold' if is_buy else 'overbought'} ({rsi:.1f})"
    summary += "."
    reasons = [
        f"Pattern: {', '.join(trigger)} on the closed candle (quality {pattern_score:.0%}).",
        (f"Zone: strength {zone.strength:.0f}/100 — {zone.swing_highs + zone.swing_lows} swing points, "
         f"{zone.touches} touches, {zone.rejections} rejections."),
    ]
    if _finite(ema_s):
        rel = "above" if close > ema_s else "below"
        fast = ""
        if _finite(ema_f):
            fast = f", EMA{cfg.ema_fast} {'>' if ema_f > ema_s else '<'} EMA{cfg.ema_slow}"
        reasons.append(f"Trend: price {rel} EMA{cfg.ema_slow}{fast} "
                       f"({'with' if trend_ok else 'against'} the trend).")
    else:
        reasons.append(f"Trend: not enough history for EMA{cfg.ema_slow}; trend treated as neutral.")
    if _finite(rsi):
        reasons.append(f"Momentum: RSI({cfg.rsi_period}) = {rsi:.1f}.")
    reasons.append(
        f"Risk: SL {_fmt(sl)} ({risk / atr:.1f} ATR from entry; {cfg.sl_atr_buffer} ATR beyond the "
        f"{'low' if is_buy else 'high'} of the zone/pattern), "
        f"TP1 {_fmt(tp1)} (1:{rr(tp1):.1f}), TP2 {_fmt(tp2)} (1:{rr(tp2):.1f})"
        + {
            "": " — both targets at opposing zones.",
            "tp2": f" — TP1 at the next opposing zone; TP2 projected to {max(cfg.min_rr, rr(tp1) + 1):.1f}R "
                   "(no further zone far enough).",
            "both": " — targets projected from risk (no opposing zone in range).",
        }[projected]
    )
    entry_zone = (min(entry, zone.high), entry) if is_buy else (entry, max(entry, zone.low))
    return {
        "action": side, "confidence": confidence, "entry": entry, "entry_zone": entry_zone,
        "sl": sl, "tp1": tp1, "tp2": tp2, "rr1": rr(tp1), "rr2": rr(tp2), "risk": risk,
        "patterns": trigger, "zone": zone.to_dict(), "summary": summary, "reasons": reasons,
    }, ""


def generate_signal(
    df: pd.DataFrame, i: int, zones: list[Zone], flags: pd.DataFrame,
    cfg: StrategyConfig, timeframe: str, symbol: str = "XAU/USD",
) -> Signal:
    """
    Evaluate bar `i` of `df` (CLOSED candles with indicator columns).
    `zones` must have been built from data up to and including bar i.
    """
    if i < 0:
        i = len(df) + i
    bar = df.iloc[i]
    t = df.index[i]
    ind = {k: (round(float(bar[k]), 2) if _finite(bar[k]) else None)
           for k in ("rsi", "atr", "ema_fast", "ema_slow", "close")}
    base = dict(symbol=symbol, timeframe=timeframe, time=t.isoformat(), indicators=ind)

    if not _finite(bar["atr"]) or bar["atr"] <= 0:
        return Signal(id=f"{timeframe}-{int(t.timestamp())}-WAIT", action="WAIT",
                      summary="Warming up: not enough candles for ATR yet.", **base)

    names = [c for c in flags.columns if bool(flags.iloc[i][c])]
    if not names:
        return Signal(id=f"{timeframe}-{int(t.timestamp())}-WAIT", action="WAIT",
                      summary="No actionable price-action pattern on the last closed candle.",
                      reasons=_context(df, i, zones), **base)

    setups, rejects = [], []
    for direction in (1, -1):
        setup, why = _evaluate_direction(direction, df, i, zones, names, cfg)
        if setup:
            setups.append(setup)
        elif why:
            rejects.append(why)

    if setups:
        best = max(setups, key=lambda s: s["confidence"])
        if best["confidence"] >= cfg.min_confidence:
            risk = best.pop("risk")
            return Signal(id=f"{timeframe}-{int(t.timestamp())}-{best['action']}",
                          risk_per_oz=risk, **best, **base)
        rejects.append(f"{best['action']} setup found ({best['summary']}) but confidence "
                       f"{best['confidence']:.0f} < minimum {cfg.min_confidence:.0f}.")

    return Signal(
        id=f"{timeframe}-{int(t.timestamp())}-WAIT", action="WAIT", patterns=names,
        summary=rejects[0] if rejects else f"{', '.join(names)} detected — no directional confluence.",
        reasons=rejects[1:] + _context(df, i, zones), **base,
    )


def _context(df: pd.DataFrame, i: int, zones: list[Zone]) -> list[str]:
    close = float(df["close"].iloc[i])
    sup = [z for z in zones if z.mid < close]
    res = [z for z in zones if z.mid > close]
    out = []
    if sup:
        z = max(sup, key=lambda z: z.mid)
        out.append(f"Nearest support: {_fmt(z.low)}–{_fmt(z.high)} (strength {z.strength:.0f}).")
    if res:
        z = min(res, key=lambda z: z.mid)
        out.append(f"Nearest resistance: {_fmt(z.low)}–{_fmt(z.high)} (strength {z.strength:.0f}).")
    return out
