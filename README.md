# XAU/USD Signal Dashboard

![Dashboard](docs/dashboard.png)

A web app that watches Gold (XAU/USD) candles across several timeframes, runs automated price-action analysis, and shows trade ideas with clear reasoning. It finds support/resistance **zones**, detects candlestick patterns at those zones, filters them with trend and momentum indicators, and produces structured signals (BUY / SELL / WAIT, entry, SL, TP1/TP2, R:R, confidence, plain-English reasons). It also includes a live chart, a signal feed, a risk/lot-size calculator, alerts, and a backtester.

> ## ⚠️ Risk disclaimer
> This is an **educational analysis tool, not financial advice.** Trading leveraged products such as XAU/USD carries a high risk of losing money. The signals come from simple, transparent rules. They can and will be wrong, and backtest or paper results do not guarantee future performance. **The app only analyses and alerts. It contains no order-execution code.** `ENABLE_LIVE_EXECUTION` is a placeholder switch that is off by default, and nothing reads it to trade.

---

## 1. Architecture

```
┌──────────────────────────── backend (FastAPI) ─────────────────────────────┐
│                                                                            │
│  data/            ──►  services/market_service.py  ──►  api/routes.py      │
│  (provider            poll → detect candle close →      REST  /api/*       │
│   adapters)           analyse → signal → paper-track    WS    /ws/stream   │
│                              │                                             │
│                              ▼                                             │
│     analysis/indicators.py   EMA, RSI, ATR (Wilder)                        │
│     analysis/levels.py       swings → clustered S/R zones → strength       │
│     analysis/patterns.py     engulfing, pin bars, doji, stars              │
│     strategy/signals.py      confluence engine → Signal (BUY/SELL/WAIT)    │
│     strategy/risk.py         position sizing                               │
│     backtest/engine.py       walk-forward backtest + trade simulator       │
│     config.py                ★ every tunable parameter in one place        │
└────────────────────────────────────────────────────────────────────────────┘
                         ▲  JSON over WebSocket / REST
┌──────────────────────── frontend (React + Vite + Tailwind) ────────────────┐
│ hooks/useMarketStream.ts   one WS connection, auto-reconnect, tf switching │
│ components/PriceChart.tsx  lightweight-charts: candles, EMAs, zone bands,  │
│                            pattern/signal markers, entry/SL/TP lines       │
│ components/SignalCard.tsx  active signal + reasoning / WAIT explanation    │
│ components/SignalFeed.tsx  live + replayed signals with paper outcomes     │
│ components/RiskCalculator  balance × risk% → lots                          │
│ components/BacktestPanel   run backtests with parameter overrides          │
│ lib/notify.ts              WebAudio chime + browser notifications          │
└────────────────────────────────────────────────────────────────────────────┘
```

### Folder structure

```
backend/
  app/
    main.py                 FastAPI app + lifespan (starts the market service)
    config.py               StrategyConfig (strategy knobs) + AppSettings (env)
    data/
      base.py               MarketDataProvider interface, OHLCV helpers
      mock_provider.py      synthetic XAU/USD feed (default, no API key)
      providers.py          CSV, Twelve Data, OANDA, API Ninjas, MetaTrader 5
      factory.py            picks the provider from DATA_PROVIDER
    analysis/
      indicators.py         ema / rsi / atr
      levels.py             find_swings, build_zones, Zone
      patterns.py           detect_patterns, pattern_hits
    strategy/
      signals.py            generate_signal → Signal
      risk.py               position_size
    backtest/engine.py      simulate_trade, scan_signals, run_backtest
    services/market_service.py
    api/routes.py
  scripts/make_sample_csv.py
  tests/                    pytest suite (engine + API + WebSocket)
  requirements.txt
  .env.example
frontend/
  src/ App.tsx, types.ts, hooks/, components/, lib/
  vite.config.ts            dev proxy: /api and /ws → localhost:8000
```

---

## 2. Setup and running

Requirements: **Python 3.10+** and **Node 18+**.

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # optional: edit settings
uvicorn app.main:app --reload --port 8000
```

Check it at http://localhost:8000/api/health, or browse the API at http://localhost:8000/docs.

Tip: for a fast demo with the mock feed, run with `MOCK_SPEED=60` so one simulated minute passes every real second:

```bash
MOCK_SPEED=60 uvicorn app.main:app --port 8000
```

### Frontend (in a second terminal)

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. The Vite dev server forwards `/api` and `/ws` to the backend.

For a production build, run `npm run build` and serve `frontend/dist` behind a reverse proxy that sends `/api` and `/ws` to the backend. You can also set `VITE_API_URL=https://your-backend` at build time.

### Tests

```bash
cd backend && python -m pytest -q
```

---

## 3. Connecting a real data feed

Set `DATA_PROVIDER` (and its key) in `backend/.env`:

| Provider | `DATA_PROVIDER` | Notes |
|---|---|---|
| Synthetic | `mock` (default) | Works offline. Gold-like volatility. Runs 24/7 with no weekend gap. **Its signals and backtests mean nothing.** |
| CSV history | `csv` | `CSV_PATH` points to a file with `time,open,high,low,close[,volume]` in UTC. It is resampled up to each timeframe. Best for real backtests. |
| Twelve Data | `twelvedata` | `TWELVEDATA_API_KEY`. The free tier allows about 8 requests/min, so use e.g. `WATCH_TIMEFRAMES=15m,1h` and `POLL_SECONDS=30`. |
| OANDA v20 | `oanda` | `OANDA_API_KEY`, `OANDA_ENVIRONMENT=practice|live`. Instrument `XAU_USD`. Uses mid prices. |
| API Ninjas | `apininjas` | `APININJAS_API_KEY`. The API returns **spot price only**, so candles are built from polled ticks. You can backfill history from `CSV_PATH`. |
| MetaTrader 5 | `mt5` | Windows only. Needs a running MT5 terminal and `pip install MetaTrader5`. Symbol `XAUUSD`. |

To add another source, subclass `MarketDataProvider` in `app/data/`, implement `get_candles()` so it returns the standard OHLCV DataFrame, and register it in `factory.py`.

To create a synthetic CSV for trying the CSV path: `python -m scripts.make_sample_csv --timeframe 15m`.

**Real recent history (no API key):** `python -m scripts.fetch_yahoo_gold --range 1mo --interval 15m` downloads COMEX gold futures (GC=F) candles from Yahoo Finance into `data/`. Set `CSV_PATH=data/gold_1mo_15m.csv` and `DATA_PROVIDER=csv` to analyse or backtest them. GC=F is a futures contract, so it trades a few dollars away from spot XAU/USD and shifts when the contract rolls. Yahoo keeps 15m data for about 60 days and 1h data for about 2 years.

---

## 4. How the engine decides

1. **Swings.** A bar is a swing high when its high is above the previous `swing_left` highs and at least as high as the next `swing_right` highs. A swing is only confirmed `swing_right` bars later, so it never repaints.
2. **Zones.** Swing prices within `zone_cluster_atr × ATR` of each other are merged into a band. Each band is scored 0–100 from the number of swings, touch episodes, wick-only rejections, and how recent they are.
3. **Patterns.** The engine looks for Bullish/Bearish Engulfing, Hammer / Bullish Pin Bar, Shooting Star / Bearish Pin Bar, Doji, and Morning/Evening Star. Candles smaller than `pattern_min_range_atr × ATR` are ignored.
4. **Confluence (closed candles only).** A bullish pattern whose low reaches a zone (within `zone_proximity_atr × ATR`) and closes back above the zone midpoint becomes a BUY candidate. SELL is the mirror image.
   - **SL** goes beyond the zone or pattern extreme, plus `sl_atr_buffer × ATR`. The trade is rejected if the stop is wider than `max_sl_atr × ATR`.
   - **TP1** is placed just in front of the next opposing zone. If that zone is too close (below `tp1_min_rr`), the result is WAIT.
   - **TP2** is the next opposing zone that gives at least `min_rr`. If there is none, TP2 is projected from the risk.
   - **Filters.** A BUY is blocked if RSI is overbought, and a SELL if RSI is oversold. Counter-trend trades are blocked only if `require_trend_alignment` is on.
   - **Confidence** = weighted pattern quality + zone strength + trend alignment + RSI + R:R. Weights are `w_*`. Anything below `min_confidence` becomes WAIT, with the reason given.
5. **Paper tracking.** Every BUY/SELL is followed candle by candle with the same simulator the backtester uses: active → TP1 hit (partial close, stop to breakeven) → TP2 hit / stopped / breakeven / expired.

All of these thresholds are in **`backend/app/config.py` → `StrategyConfig`**. The backtest panel can override the main ones per run, without a restart.

### Backtest assumptions
- Fills happen at the signal candle's close.
- One trade is open at a time.
- If the SL and a TP fall inside the same candle, the SL is assumed to be hit first.
- `bt_cost_per_oz` is charged on every trade for spread and commission.
- An equity curve is built by compounding `bt_risk_per_trade_pct`.

Live tracking only checks **closed** candles. A stop hit inside a forming candle shows up when that candle closes.

---

## 5. API reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | provider, price, `live_execution: false` |
| GET | `/api/config` | strategy parameters, timeframes, disclaimer |
| GET | `/api/candles?timeframe=15m&limit=500` | OHLCV |
| GET | `/api/analysis?timeframe=15m` | zones, patterns, EMAs, latest evaluation |
| GET | `/api/signals?timeframe=&limit=` | signal history with paper outcomes |
| POST | `/api/backtest` | `{"timeframe":"1h","bars":2000,"overrides":{"min_rr":2.5}}` |
| POST | `/api/risk/position-size` | `{"balance":10000,"risk_pct":1,"entry":4000,"sl":3990}` |
| WS | `/ws/stream?timeframe=15m` | `snapshot`, `tick`, `analysis`, `signal`, `signal_update`. Send `{"type":"subscribe","timeframe":"1h"}` to switch timeframe. |

## Notes and limitations
- Indicators and patterns are written in pure pandas/numpy using the standard TA-Lib/TradingView formulas, so nothing native has to be compiled. To compare against TA-Lib, call `talib.CDLENGULFING` etc. next to `detect_patterns()`.
- The mock feed has **no edge by design** because it is a random walk. Expect backtests on it to lose money after costs. Judge the rules only on real history, and test them forward on a demo account before you risk money.
- The network adapters (Twelve Data, OANDA, API Ninjas, MT5) follow each vendor's public docs but were not tested against live accounts here. Check symbols and plan limits for your own account.
