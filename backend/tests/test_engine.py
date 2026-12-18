import asyncio

import numpy as np
import pandas as pd
import pytest

from app.analysis.indicators import add_indicators, atr, rsi
from app.analysis.levels import build_zones, find_swings
from app.analysis.patterns import detect_patterns
from app.backtest.engine import run_backtest, simulate_trade
from app.config import AppSettings, StrategyConfig
from app.data.base import closed_only
from app.data.mock_provider import MockProvider
from app.strategy.risk import position_size
from app.strategy.signals import Signal, generate_signal

CFG = StrategyConfig()


def frame(rows):
    idx = pd.date_range("2026-01-01", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1.0)


@pytest.fixture(scope="module")
def mock_df():
    p = MockProvider(AppSettings(mock_seed=7))
    df = asyncio.run(p.get_candles("XAU/USD", "1h", 2000))
    return closed_only(df, "1h", p.now())


def test_rsi_bounds_and_atr_positive(mock_df):
    r = rsi(mock_df["close"]).dropna()
    assert ((r >= 0) & (r <= 100)).all()
    assert (atr(mock_df).dropna() > 0).all()


def test_swings_detect_obvious_peak():
    highs = [1, 2, 3, 4, 10, 4, 3, 2, 1, 1, 1]
    df = frame([(h - 0.5, h, h - 1, h - 0.2) for h in highs])
    sh, _ = find_swings(df, 3, 3)
    assert list(np.flatnonzero(sh)) == [4]


def test_swing_not_confirmed_without_right_bars():
    highs = [1, 2, 3, 4, 10, 4]
    df = frame([(h - 0.5, h, h - 1, h - 0.2) for h in highs])
    sh, _ = find_swings(df, 3, 3)
    assert not sh.any()  # needs 3 bars to the right -> no repaint/look-ahead


def test_bullish_engulfing_and_hammer():
    base = [(100, 101, 99, 100)] * 20
    rows = base + [(101, 101.2, 99.0, 99.2), (99.0, 102.0, 98.9, 101.8)]  # bear then bull engulf
    rows += [(100.0, 100.2, 96.0, 100.1)]  # hammer: long lower wick
    df = add_indicators(frame(rows), CFG)
    flags = detect_patterns(df, CFG)
    assert flags["Bullish Engulfing"].iloc[-2]
    assert flags["Hammer / Bullish Pin Bar"].iloc[-1]


def test_zones_are_sorted_and_scored(mock_df):
    df = add_indicators(mock_df, CFG)
    zones = build_zones(df, CFG, float(df["atr"].iloc[-1]))
    assert 0 < len(zones) <= CFG.zone_max_count
    assert all(z.low < z.high and 0 <= z.strength <= 100 for z in zones)
    assert [z.mid for z in zones] == sorted(z.mid for z in zones)


def test_signal_levels_are_consistent(mock_df):
    df = add_indicators(mock_df, CFG)
    flags = detect_patterns(df, CFG)
    found = 0
    for i in np.flatnonzero(flags.any(axis=1).to_numpy())[-150:]:
        zones = build_zones(df.iloc[: i + 1], CFG, float(df["atr"].iloc[i]))
        s = generate_signal(df, int(i), zones, flags, CFG, "1h")
        if s.action == "BUY":
            assert s.sl < s.entry < s.tp1 < s.tp2
        elif s.action == "SELL":
            assert s.sl > s.entry > s.tp1 > s.tp2
        else:
            continue
        found += 1
        assert s.rr2 >= CFG.min_rr - 1e-9 and s.rr1 >= CFG.tp1_min_rr - 1e-9
        assert s.confidence >= CFG.min_confidence and s.reasons
    assert found > 0


def test_simulate_trade_paths():
    rows = [(100, 100.5, 99.5, 100)] * 3 + [(100, 103, 99.9, 102.5), (102.5, 106.5, 102, 106)]
    df = frame(rows)
    sig = Signal(id="x", symbol="XAU/USD", timeframe="15m", time=str(df.index[2]), action="BUY",
                 entry=100, sl=98, tp1=102, tp2=106)
    cfg = CFG.model_copy(update={"bt_cost_per_oz": 0})
    out = simulate_trade(df, 2, sig, cfg)
    assert out.status == "tp2_hit" and out.r == pytest.approx(0.5 * 1 + 0.5 * 3)
    # Stop first when the candle spans both SL and TP (pessimistic).
    df2 = frame(rows[:3] + [(100, 107, 97, 100)])
    assert simulate_trade(df2, 2, sig, cfg).status == "stopped"


def test_backtest_runs(mock_df):
    res = run_backtest(mock_df.iloc[-800:], CFG, "1h")
    st = res["stats"]
    assert st["trades"] == st["wins"] + st["losses"]
    assert 0 <= st["max_drawdown_pct"] <= 100


def test_position_size():
    r = position_size(10_000, 1, 4000, 3990)  # $100 risk, $10 stop, 100 oz/lot
    assert r["lots"] == pytest.approx(0.10) and r["actual_risk"] <= r["risk_amount"]
    with pytest.raises(ValueError):
        position_size(10_000, 1, 4000, 4000)
