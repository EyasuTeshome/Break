"""
MarketService: the live heart of the app.

* Polls the data provider every `poll_seconds` for each watched/subscribed
  timeframe.
* Whenever a NEW candle closes, rebuilds indicators, zones and patterns and
  evaluates the signal engine on that closed candle (no repainting).
* Paper-tracks every BUY/SELL signal against subsequent candles using the
  same simulator as the backtester (active -> tp1_hit -> tp2_hit / stopped...).
* Pushes everything to WebSocket clients:
    snapshot       full state for the client's timeframe (on connect/switch)
    tick           the forming candle + latest price (every poll)
    analysis       zones / patterns / EMAs / latest evaluation (on candle close)
    signal         a new BUY/SELL signal (sent to every client)
    signal_update  a tracked signal changed status (sent to every client)
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd
from fastapi import WebSocket

from app.analysis.indicators import add_indicators
from app.analysis.levels import build_zones
from app.analysis.patterns import detect_patterns, pattern_hits
from app.backtest.engine import scan_signals, simulate_trade
from app.config import TIMEFRAMES, AppSettings, StrategyConfig
from app.data.base import MarketDataProvider, closed_only
from app.strategy.signals import Signal, generate_signal

log = logging.getLogger("market")
MAX_SIGNALS = 300
CHART_PATTERN_BARS = 200


def candles_to_json(df: pd.DataFrame) -> list[dict]:
    return [
        {"time": int(t.timestamp()), "open": round(r.open, 2), "high": round(r.high, 2),
         "low": round(r.low, 2), "close": round(r.close, 2), "volume": round(r.volume, 2)}
        for t, r in zip(df.index, df.itertuples(index=False))
    ]


def series_to_json(s: pd.Series) -> list[dict]:
    s = s.dropna()
    return [{"time": int(t.timestamp()), "value": round(float(v), 2)} for t, v in s.items()]


def analyze(closed: pd.DataFrame, cfg: StrategyConfig, timeframe: str, symbol: str) -> tuple[dict, Signal, pd.DataFrame]:
    """Full analysis of CLOSED candles. Returns (payload, latest evaluation, df with indicators)."""
    df_ind = add_indicators(closed, cfg)
    flags = detect_patterns(df_ind, cfg)
    atr_now = float(df_ind["atr"].iloc[-1]) if len(df_ind) else float("nan")
    zones = build_zones(df_ind, cfg, atr_now)
    signal = generate_signal(df_ind, -1, zones, flags, cfg, timeframe, symbol)
    hits = pattern_hits(df_ind, flags, start=max(0, len(df_ind) - CHART_PATTERN_BARS))
    payload = {
        "timeframe": timeframe,
        "last_closed": int(df_ind.index[-1].timestamp()),
        "zones": [z.to_dict() for z in zones],
        "patterns": [{**h.to_dict(), "time": int(pd.Timestamp(h.time).timestamp())} for h in hits],
        "ema_fast": series_to_json(df_ind["ema_fast"]),
        "ema_slow": series_to_json(df_ind["ema_slow"]),
        "indicators": signal.indicators,
        "evaluation": signal.to_dict(),
    }
    return payload, signal, df_ind


@dataclass
class TFState:
    candles: pd.DataFrame | None = None
    df_ind: pd.DataFrame | None = None
    last_closed: pd.Timestamp | None = None
    analysis: dict | None = None
    error: str | None = None


@dataclass(eq=False)
class Client:
    ws: WebSocket
    timeframe: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class MarketService:
    def __init__(self, provider: MarketDataProvider, settings: AppSettings, cfg: StrategyConfig):
        self.provider = provider
        self.settings = settings
        self.cfg = cfg
        self.symbol = settings.symbol
        self.state: dict[str, TFState] = {tf: TFState() for tf in TIMEFRAMES}
        self.signals: OrderedDict[str, Signal] = OrderedDict()
        self.clients: set[Client] = set()
        self.price: float | None = None
        self._task: asyncio.Task | None = None
        self._refresh_lock = asyncio.Lock()

    # ------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        for tf in self.settings.watch_list:
            try:
                await self.refresh(tf, emit=False)
                await self._backfill(tf)
            except Exception as exc:  # keep the server up even if one feed fails
                log.exception("startup refresh failed for %s", tf)
                self.state[tf].error = str(exc)
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self.provider.close()

    # ------------------------------------------------------------- polling
    def active_timeframes(self) -> list[str]:
        tfs = set(self.settings.watch_list) | {c.timeframe for c in self.clients}
        return [tf for tf in TIMEFRAMES if tf in tfs]

    async def _loop(self) -> None:
        while True:
            for tf in self.active_timeframes():
                try:
                    await self.refresh(tf)
                except Exception as exc:
                    log.warning("refresh %s failed: %s", tf, exc)
                    self.state[tf].error = str(exc)
                    await self._send_tf(tf, {"type": "error", "timeframe": tf, "message": str(exc)})
            await asyncio.sleep(self.settings.poll_seconds)

    async def refresh(self, tf: str, emit: bool = True) -> None:
        async with self._refresh_lock:
            st = self.state[tf]
            df = await self.provider.get_candles(self.symbol, tf, self.settings.candle_limit)
            if df.empty:
                return
            st.candles, st.error = df, None
            self.price = float(df["close"].iloc[-1])
            closed = closed_only(df, tf, self.provider.now())
            new_close = len(closed) > 0 and closed.index[-1] != st.last_closed
            if new_close:
                payload, signal, df_ind = await asyncio.to_thread(analyze, closed, self.cfg, tf, self.symbol)
                st.analysis, st.df_ind, st.last_closed = payload, df_ind, closed.index[-1]
                updates = self._track_open_signals(tf)
                fresh = None
                if signal.action != "WAIT" and signal.id not in self.signals:
                    fresh = signal
                    self._add_signal(signal)
            if not emit:
                return
            last = df.iloc[-1:]
            await self._send_tf(tf, {"type": "tick", "timeframe": tf, "price": self.price,
                                     "candle": candles_to_json(last)[0]})
            if new_close:
                await self._send_tf(tf, {"type": "analysis", "timeframe": tf, "analysis": st.analysis})
                for s in updates:
                    await self.broadcast({"type": "signal_update", "signal": s.to_dict()})
                if fresh:
                    await self.broadcast({"type": "signal", "signal": fresh.to_dict(),
                                          "high_confidence": fresh.confidence >= self.cfg.high_confidence})

    # ------------------------------------------------------------- signals
    def _add_signal(self, sig: Signal) -> None:
        self.signals[sig.id] = sig
        self.signals = OrderedDict(sorted(self.signals.items(), key=lambda kv: kv[1].time))
        while len(self.signals) > MAX_SIGNALS:
            self.signals.popitem(last=False)

    def _track_open_signals(self, tf: str) -> list[Signal]:
        """Re-simulate still-open signals of `tf` against the latest closed candles."""
        df_ind = self.state[tf].df_ind
        changed = []
        for sig in self.signals.values():
            if sig.timeframe != tf or sig.status not in ("active", "tp1_hit"):
                continue
            ts = pd.Timestamp(sig.time)
            if ts not in df_ind.index:
                continue
            outcome = simulate_trade(df_ind, df_ind.index.get_loc(ts), sig, self.cfg)
            if outcome.status != sig.status:
                sig.status = outcome.status
                sig.result_r = outcome.r
                if outcome.exit_index is not None:
                    sig.closed_time = df_ind.index[outcome.exit_index].isoformat()
                changed.append(sig)
        return changed

    async def _backfill(self, tf: str) -> None:
        """Replay recent history so the feed starts with past signals + outcomes."""
        df_ind = self.state[tf].df_ind
        if df_ind is None or self.settings.backfill_signal_bars <= 0:
            return
        flags = detect_patterns(df_ind, self.cfg)
        start = max(0, len(df_ind) - self.settings.backfill_signal_bars)
        results = await asyncio.to_thread(
            scan_signals, df_ind, flags, self.cfg, tf, start, self.symbol, False
        )
        for i, sig, outcome in results:
            sig.historical = True
            sig.created_at = df_ind.index[i].isoformat()
            sig.status, sig.result_r = outcome.status, outcome.r
            if outcome.exit_index is not None:
                sig.closed_time = df_ind.index[outcome.exit_index].isoformat()
            self._add_signal(sig)

    def list_signals(self, timeframe: str | None = None, limit: int = 100) -> list[dict]:
        items = [s for s in reversed(self.signals.values()) if timeframe in (None, s.timeframe)]
        return [s.to_dict() for s in items[:limit]]

    # ------------------------------------------------------------ snapshot
    async def snapshot(self, tf: str) -> dict:
        st = self.state[tf]
        if st.candles is None:
            await self.refresh(tf, emit=False)
        return {
            "type": "snapshot",
            "timeframe": tf,
            "symbol": self.symbol,
            "provider": self.provider.name,
            "price": self.price,
            "candles": candles_to_json(st.candles) if st.candles is not None else [],
            "analysis": st.analysis,
            "signals": self.list_signals(limit=100),
            "high_confidence": self.cfg.high_confidence,
            "error": st.error,
            "server_time": datetime.now(timezone.utc).isoformat(),
        }

    # ----------------------------------------------------------- websockets
    async def _send(self, client: Client, msg: dict) -> None:
        try:
            async with client.lock:
                await client.ws.send_json(msg)
        except Exception:
            self.clients.discard(client)

    async def _send_tf(self, tf: str, msg: dict) -> None:
        await asyncio.gather(*(self._send(c, msg) for c in list(self.clients) if c.timeframe == tf))

    async def broadcast(self, msg: dict) -> None:
        await asyncio.gather(*(self._send(c, msg) for c in list(self.clients)))

    async def subscribe(self, client: Client, tf: str) -> None:
        client.timeframe = tf
        self.clients.add(client)
        await self._send(client, await self.snapshot(tf))
