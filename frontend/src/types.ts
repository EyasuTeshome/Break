// Mirrors the JSON produced by the FastAPI backend.

export type Timeframe = "1m" | "5m" | "15m" | "1h" | "4h" | "1d";
export const TIMEFRAMES: Timeframe[] = ["1m", "5m", "15m", "1h", "4h", "1d"];

export interface Candle {
  time: number; // UNIX seconds (bar open)
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface Zone {
  low: number;
  high: number;
  mid: number;
  kind: "support" | "resistance";
  strength: number;
  swing_highs: number;
  swing_lows: number;
  touches: number;
  rejections: number;
  last_touch: string | null;
}

export interface PatternHit {
  time: number;
  index: number;
  name: string;
  direction: -1 | 0 | 1;
  quality: number;
  high: number;
  low: number;
}

export type SignalStatus = "active" | "tp1_hit" | "tp2_hit" | "stopped" | "breakeven" | "expired";

export interface Signal {
  id: string;
  symbol: string;
  timeframe: Timeframe;
  time: string;
  action: "BUY" | "SELL" | "WAIT";
  confidence: number;
  entry: number | null;
  entry_zone: [number, number] | null;
  sl: number | null;
  tp1: number | null;
  tp2: number | null;
  rr1: number | null;
  rr2: number | null;
  risk_per_oz: number | null;
  patterns: string[];
  zone: Zone | null;
  summary: string;
  reasons: string[];
  indicators: { rsi: number | null; atr: number | null; ema_fast: number | null; ema_slow: number | null; close: number | null };
  status: SignalStatus;
  result_r: number | null;
  closed_time: string | null;
  created_at: string;
  historical: boolean;
}

export interface LinePoint {
  time: number;
  value: number;
}

export interface Analysis {
  timeframe: Timeframe;
  last_closed: number;
  zones: Zone[];
  patterns: PatternHit[];
  ema_fast: LinePoint[];
  ema_slow: LinePoint[];
  indicators: Signal["indicators"];
  evaluation: Signal;
}

export interface AppConfig {
  symbol: string;
  provider: string;
  timeframes: Timeframe[];
  strategy: Record<string, number | boolean>;
  disclaimer: string;
  live_execution: boolean;
}

export interface BacktestStats {
  timeframe: string;
  bars: number;
  from: string;
  to: string;
  trades: number;
  open_trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  avg_r: number;
  avg_win_r: number;
  avg_loss_r: number;
  avg_planned_rr: number;
  total_r: number;
  profit_factor: number | null;
  max_drawdown_pct: number;
  max_drawdown_r: number;
  start_balance: number;
  end_balance: number;
  return_pct: number;
}

export interface BacktestTrade {
  time: string;
  action: "BUY" | "SELL";
  entry: number;
  sl: number;
  tp1: number;
  tp2: number;
  planned_rr: number;
  confidence: number;
  patterns: string[];
  status: SignalStatus;
  exit_time: string | null;
  exit_price: number | null;
  r: number | null;
}

export interface BacktestResult {
  stats: BacktestStats;
  equity_curve: { time: number; equity: number }[];
  trades: BacktestTrade[];
  disclaimer: string;
}
