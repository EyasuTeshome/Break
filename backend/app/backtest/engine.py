"""
Walk-forward backtester + trade simulator (also used for paper-trading the
live signal feed, so backtest and live outcomes follow identical rules).

Rules / assumptions
-------------------
* At each closed bar t, zones are rebuilt from data <= t only and the signal
  engine is evaluated exactly as it runs live (no look-ahead).
* Fill at the signal candle's close (= the signal's entry price).
* One position at a time; a new signal is ignored while a trade is open.
* Bar-by-bar exit check. If SL and a TP are both inside the same candle the
  SL is assumed first (pessimistic).
* `bt_partial_at_tp1` of the position is closed at TP1; optionally the stop
  then moves to breakeven; the rest targets TP2.
* Trades open longer than `bt_max_bars_in_trade` bars close at market.
* `bt_cost_per_oz` (spread + commission) is deducted from every trade.
Results are expressed in R (multiples of the initial risk) and as an equity
curve risking `bt_risk_per_trade_pct` of equity per trade (compounded).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.analysis.indicators import add_indicators
from app.analysis.levels import build_zones
from app.analysis.patterns import detect_patterns
from app.config import StrategyConfig
from app.strategy.signals import Signal, generate_signal


@dataclass
class TradeOutcome:
    status: str  # active | tp1_hit | tp2_hit | stopped | breakeven | expired
    exit_index: int | None
    exit_price: float | None
    r: float | None  # realised R (None while open)
    tp1_hit: bool


def simulate_trade(df: pd.DataFrame, i: int, sig: Signal, cfg: StrategyConfig) -> TradeOutcome:
    """Follow a BUY/SELL signal issued on bar i through the subsequent bars of df."""
    direction = 1 if sig.action == "BUY" else -1
    entry, sl, tp1, tp2 = sig.entry, sig.sl, sig.tp1, sig.tp2
    risk = abs(entry - sl)
    highs, lows, closes = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    partial = cfg.bt_partial_at_tp1
    cost_r = cfg.bt_cost_per_oz / risk if risk > 0 else 0.0
    stop, tp1_hit, banked = sl, False, 0.0

    def r_of(price: float) -> float:
        return float(direction * (price - entry) / risk)

    last = min(len(df) - 1, i + cfg.bt_max_bars_in_trade)
    for j in range(i + 1, last + 1):
        hi, lo = highs[j], lows[j]
        stop_hit = lo <= stop if direction == 1 else hi >= stop
        if stop_hit:
            remaining = 1 - partial if tp1_hit else 1.0
            r = banked + remaining * r_of(stop) - cost_r
            status = "breakeven" if tp1_hit and abs(stop - entry) < 1e-9 else "stopped"
            return TradeOutcome(status, j, stop, r, tp1_hit)
        if not tp1_hit and (hi >= tp1 if direction == 1 else lo <= tp1):
            tp1_hit = True
            banked = partial * r_of(tp1)
            if cfg.bt_breakeven_after_tp1:
                stop = entry
        if hi >= tp2 if direction == 1 else lo <= tp2:
            remaining = 1 - partial if tp1_hit else 1.0
            if not tp1_hit:  # gapped straight through TP1 to TP2
                tp1_hit, banked = True, partial * r_of(tp1)
                remaining = 1 - partial
            return TradeOutcome("tp2_hit", j, tp2, banked + remaining * r_of(tp2) - cost_r, True)

    if last == i + cfg.bt_max_bars_in_trade and last < len(df):
        remaining = 1 - partial if tp1_hit else 1.0
        r = banked + remaining * r_of(closes[last]) - cost_r
        return TradeOutcome("expired", last, float(closes[last]), r, tp1_hit)
    return TradeOutcome("tp1_hit" if tp1_hit else "active", None, None, None, tp1_hit)


def scan_signals(
    df_ind: pd.DataFrame, flags: pd.DataFrame, cfg: StrategyConfig, timeframe: str,
    start: int, symbol: str = "XAU/USD", one_at_a_time: bool = True,
) -> list[tuple[int, Signal, TradeOutcome]]:
    """Walk forward from bar `start`, returning (bar index, signal, outcome) for every trade."""
    warmup = max(cfg.atr_period + 1, cfg.swing_left + cfg.swing_right + 10, 30)
    start = max(start, warmup)
    has_pattern = flags.any(axis=1).to_numpy()
    out: list[tuple[int, Signal, TradeOutcome]] = []
    busy_until = -1
    for i in range(start, len(df_ind)):
        if not has_pattern[i] or (one_at_a_time and i <= busy_until):
            continue
        zones = build_zones(df_ind.iloc[: i + 1], cfg, float(df_ind["atr"].iloc[i]))
        sig = generate_signal(df_ind, i, zones, flags, cfg, timeframe, symbol)
        if sig.action == "WAIT":
            continue
        outcome = simulate_trade(df_ind, i, sig, cfg)
        out.append((i, sig, outcome))
        if outcome.exit_index is None:
            busy_until = len(df_ind)  # still open: nothing after it can be taken
        else:
            busy_until = outcome.exit_index
    return out


def run_backtest(df: pd.DataFrame, cfg: StrategyConfig, timeframe: str, symbol: str = "XAU/USD") -> dict:
    """Backtest on CLOSED candles. Returns summary statistics, equity curve and trades."""
    df_ind = add_indicators(df, cfg)
    flags = detect_patterns(df_ind, cfg)
    results = scan_signals(df_ind, flags, cfg, timeframe, start=0, symbol=symbol)

    closed = [(i, s, o) for i, s, o in results if o.r is not None]
    rs = np.array([o.r for _, _, o in closed], dtype=float)
    equity = cfg.bt_starting_balance
    peak, max_dd = equity, 0.0
    curve = [{"time": int(df.index[0].timestamp()), "equity": round(equity, 2)}]
    cum_r, peak_r, max_dd_r = 0.0, 0.0, 0.0
    trades = []
    for i, s, o in results:
        if o.r is not None:
            equity *= 1 + o.r * cfg.bt_risk_per_trade_pct / 100
            peak = max(peak, equity)
            max_dd = max(max_dd, (peak - equity) / peak)
            cum_r += o.r
            peak_r = max(peak_r, cum_r)
            max_dd_r = max(max_dd_r, peak_r - cum_r)
            curve.append({"time": int(df.index[o.exit_index].timestamp()), "equity": round(equity, 2)})
        trades.append({
            "time": s.time, "action": s.action, "entry": round(s.entry, 2), "sl": round(s.sl, 2),
            "tp1": round(s.tp1, 2), "tp2": round(s.tp2, 2), "planned_rr": round(s.rr2, 2),
            "confidence": round(s.confidence, 1), "patterns": s.patterns, "status": o.status,
            "exit_time": df.index[o.exit_index].isoformat() if o.exit_index is not None else None,
            "exit_price": round(o.exit_price, 2) if o.exit_price is not None else None,
            "r": round(o.r, 2) if o.r is not None else None,
        })

    wins, losses = rs[rs > 0], rs[rs <= 0]
    gross_loss = -losses.sum()
    stats = {
        "timeframe": timeframe,
        "bars": len(df),
        "from": df.index[0].isoformat(),
        "to": df.index[-1].isoformat(),
        "trades": int(len(rs)),
        "open_trades": len(results) - len(closed),
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "win_rate": round(float(len(wins) / len(rs) * 100), 1) if len(rs) else 0.0,
        "avg_r": round(float(rs.mean()), 2) if len(rs) else 0.0,
        "avg_win_r": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss_r": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "avg_planned_rr": round(float(np.mean([s.rr2 for _, s, _ in results])), 2) if results else 0.0,
        "total_r": round(float(rs.sum()), 2),
        "profit_factor": round(float(wins.sum() / gross_loss), 2) if gross_loss > 0 else None,
        "max_drawdown_pct": round(float(max_dd) * 100, 2),
        "max_drawdown_r": round(float(max_dd_r), 2),
        "start_balance": cfg.bt_starting_balance,
        "end_balance": round(float(equity), 2),
        "return_pct": round(float(equity / cfg.bt_starting_balance - 1) * 100, 2),
    }
    return {"stats": stats, "equity_curve": curve, "trades": trades}
