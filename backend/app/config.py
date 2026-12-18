"""
Central configuration.

EVERY tunable strategy parameter lives in `StrategyConfig` below, so you can
adjust the behaviour of the engine from one place. Runtime / infrastructure
settings (which data provider, API keys, polling interval...) live in
`AppSettings` and are read from environment variables or a `.env` file.

Strategy parameters can also be overridden per backtest request via the API
(POST /api/backtest  {"overrides": {"min_rr": 2.5}}), which makes it easy to
experiment without restarting the server.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Supported timeframes and their length in minutes.
TIMEFRAMES: dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
}
Timeframe = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


class StrategyConfig(BaseModel):
    """All knobs of the analysis + signal engine. Prices are in USD per troy ounce."""

    # ---------------------------------------------------------------- indicators
    ema_fast: int = Field(50, description="Fast EMA period (trend filter)")
    ema_slow: int = Field(200, description="Slow EMA period (trend filter)")
    rsi_period: int = Field(14, description="RSI period")
    rsi_oversold: float = Field(30.0, description="RSI below this = oversold (supports BUY)")
    rsi_overbought: float = Field(70.0, description="RSI above this = overbought (supports SELL)")
    atr_period: int = Field(14, description="ATR period (volatility unit for buffers)")

    # ------------------------------------------------- swing / S&R zone detection
    swing_left: int = Field(5, description="Bars to the LEFT a swing high/low must dominate")
    swing_right: int = Field(5, description="Bars to the RIGHT (confirmation delay, no repaint)")
    zone_lookback: int = Field(300, description="Bars of history used to build zones")
    zone_cluster_atr: float = Field(0.6, description="Swings closer than this x ATR merge into one zone")
    zone_min_width_atr: float = Field(0.25, description="Minimum zone thickness in ATR")
    zone_max_width_atr: float = Field(1.5, description="Zones wider than this are trimmed around their centre")
    zone_min_swings: int = Field(1, description="Minimum swing points for a zone to exist")
    zone_max_count: int = Field(8, description="Keep at most this many zones (strongest first)")
    zone_touch_cooldown: int = Field(3, description="Bars between two counted touches of the same zone")

    # ------------------------------------------------------- candlestick patterns
    pattern_min_range_atr: float = Field(0.5, description="Ignore candles smaller than this x ATR (noise)")
    pin_wick_body_ratio: float = Field(2.0, description="Pin bar: rejecting wick >= ratio x body")
    pin_wick_range_frac: float = Field(0.6, description="Pin bar: rejecting wick >= frac x candle range")
    pin_opposite_wick_frac: float = Field(0.25, description="Pin bar: opposite wick <= frac x range")
    doji_body_frac: float = Field(0.1, description="Doji: body <= frac x range")
    star_small_body_frac: float = Field(0.35, description="Star: middle body <= frac x first body")
    doji_can_trigger: bool = Field(False, description="Allow a lone Doji at a zone to trigger a signal")

    # ----------------------------------------------------------- signal / risk
    zone_proximity_atr: float = Field(0.35, description="Candle must reach within this x ATR of a zone")
    sl_atr_buffer: float = Field(0.5, description="SL placed this x ATR beyond the zone / pattern extreme")
    max_sl_atr: float = Field(3.0, description="Reject signals whose stop is wider than this x ATR")
    tp1_min_rr: float = Field(1.0, description="Nearest opposing zone must give at least this R:R (else WAIT)")
    min_rr: float = Field(2.0, description="Minimum R:R enforced on the final target (TP2)")
    tp_zone_buffer_atr: float = Field(0.1, description="Take profit placed this x ATR in front of the target zone")
    use_trend_filter: bool = Field(True, description="Score trend alignment (price vs EMA50/EMA200)")
    require_trend_alignment: bool = Field(False, description="Hard-block counter-trend signals")
    block_rsi_extreme_against: bool = Field(True, description="Block BUY when RSI overbought / SELL when oversold")
    min_confidence: float = Field(55.0, description="Signals below this confidence are downgraded to WAIT")
    high_confidence: float = Field(75.0, description="Confidence that triggers audio/browser notifications")

    # Confidence scoring weights (they add up to 100 by design).
    w_pattern: float = Field(30.0, description="Weight: pattern quality")
    w_zone: float = Field(30.0, description="Weight: zone strength")
    w_trend: float = Field(20.0, description="Weight: trend alignment")
    w_rsi: float = Field(10.0, description="Weight: RSI confirmation")
    w_rr: float = Field(10.0, description="Weight: reward-to-risk quality")

    # --------------------------------------------------------------- backtest
    bt_partial_at_tp1: float = Field(0.5, description="Fraction of position closed at TP1 (0 = none)")
    bt_breakeven_after_tp1: bool = Field(True, description="Move SL to entry after TP1 is hit")
    bt_max_bars_in_trade: int = Field(100, description="Close trade at market after this many bars")
    bt_risk_per_trade_pct: float = Field(1.0, description="Equity % risked per trade for the equity curve")
    bt_starting_balance: float = Field(10_000.0, description="Starting balance for the equity curve")
    bt_cost_per_oz: float = Field(0.30, description="Round-trip spread + commission in USD per ounce")

    # ------------------------------------------------------------- instrument
    contract_size_oz: float = Field(100.0, description="Ounces per 1.00 standard lot of XAU/USD")


class AppSettings(BaseSettings):
    """Infrastructure settings, read from env vars / backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    symbol: str = "XAU/USD"
    # mock | csv | twelvedata | oanda | apininjas | mt5
    data_provider: str = "mock"
    poll_seconds: float = 2.0
    candle_limit: int = 600
    # Timeframes monitored in the background even with no browser connected.
    # Reduce this when you use a rate-limited API (e.g. "15m,1h").
    watch_timeframes: str = "1m,5m,15m,1h,4h,1d"
    # Bars of history replayed through the signal engine at startup so the
    # signal feed is populated with past signals (and their outcomes).
    backfill_signal_bars: int = 250

    # Mock provider
    mock_base_price: float = 4000.0
    mock_daily_vol: float = 0.012  # ~1.2% daily volatility, typical for gold
    mock_speed: float = 1.0  # >1 runs simulated time faster than the wall clock
    mock_seed: int = 42

    # CSV provider (historical OHLCV file, any timeframe <= the requested one)
    csv_path: str = "data/xauusd_sample.csv"

    # Twelve Data
    twelvedata_api_key: str = ""
    # OANDA v20
    oanda_api_key: str = ""
    oanda_environment: str = "practice"  # practice | live
    # API Ninjas (spot price only -> candles are built from polled ticks)
    apininjas_api_key: str = ""

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # SAFETY: this application never sends orders. The flag exists only so a
    # future execution module has an explicit, default-off switch to check.
    enable_live_execution: bool = False

    @property
    def watch_list(self) -> list[str]:
        return [t.strip() for t in self.watch_timeframes.split(",") if t.strip() in TIMEFRAMES]


settings = AppSettings()
strategy_config = StrategyConfig()
