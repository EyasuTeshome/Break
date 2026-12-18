import type { AppConfig, BacktestResult, Timeframe } from "../types";

// Relative URLs work with the Vite dev proxy. Set VITE_API_URL to call a
// backend on another origin (e.g. http://localhost:8000).
const BASE = import.meta.env.VITE_API_URL ?? "";

export function wsUrl(timeframe: Timeframe): string {
  if (BASE) return `${BASE.replace(/^http/, "ws")}/ws/stream?timeframe=${timeframe}`;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}/ws/stream?timeframe=${timeframe}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  config: () => request<AppConfig>("/api/config"),
  backtest: (timeframe: Timeframe, bars: number, overrides: Record<string, number | boolean>) =>
    request<BacktestResult>("/api/backtest", {
      method: "POST",
      body: JSON.stringify({ timeframe, bars, overrides }),
    }),
};
