import { useCallback, useEffect, useRef, useState } from "react";
import { wsUrl } from "../lib/api";
import type { Analysis, Candle, Signal, Timeframe } from "../types";

export type ConnStatus = "connecting" | "open" | "closed";

export interface StreamState {
  status: ConnStatus;
  provider: string;
  price: number | null;
  prevPrice: number | null;
  candles: Candle[];
  /** Increments whenever `candles` is replaced wholesale (snapshot). */
  snapshotId: number;
  /** Most recent forming candle from a tick. */
  lastCandle: Candle | null;
  analysis: Analysis | null;
  signals: Signal[];
  highConfidence: number;
  error: string | null;
}

const initial: StreamState = {
  status: "connecting",
  provider: "",
  price: null,
  prevPrice: null,
  candles: [],
  snapshotId: 0,
  lastCandle: null,
  analysis: null,
  signals: [],
  highConfidence: 75,
  error: null,
};

/**
 * Single WebSocket connection to the backend.
 * - reconnects with exponential back-off
 * - switching timeframe sends {"type":"subscribe"} on the open socket
 * - `onSignal` fires for every NEW live BUY/SELL signal (any timeframe)
 */
export function useMarketStream(
  timeframe: Timeframe,
  onSignal?: (s: Signal, highConfidence: boolean) => void,
): StreamState {
  const [state, setState] = useState<StreamState>(initial);
  const wsRef = useRef<WebSocket | null>(null);
  const tfRef = useRef(timeframe);
  const onSignalRef = useRef(onSignal);
  onSignalRef.current = onSignal;

  const handle = useCallback((msg: any) => {
    switch (msg.type) {
      case "snapshot":
        if (msg.timeframe !== tfRef.current) return;
        setState((s) => ({
          ...s,
          provider: msg.provider,
          price: msg.price,
          prevPrice: s.price,
          candles: msg.candles,
          snapshotId: s.snapshotId + 1,
          lastCandle: null,
          analysis: msg.analysis,
          signals: msg.signals,
          highConfidence: msg.high_confidence,
          error: msg.error,
        }));
        break;
      case "tick":
        if (msg.timeframe !== tfRef.current) return;
        setState((s) => ({ ...s, price: msg.price, prevPrice: s.price, lastCandle: msg.candle, error: null }));
        break;
      case "analysis":
        if (msg.timeframe !== tfRef.current) return;
        setState((s) => ({ ...s, analysis: msg.analysis }));
        break;
      case "signal":
        setState((s) => ({ ...s, signals: [msg.signal, ...s.signals.filter((x) => x.id !== msg.signal.id)].slice(0, 300) }));
        onSignalRef.current?.(msg.signal, msg.high_confidence);
        break;
      case "signal_update":
        setState((s) => ({ ...s, signals: s.signals.map((x) => (x.id === msg.signal.id ? msg.signal : x)) }));
        break;
      case "error":
        setState((s) => ({ ...s, error: msg.message }));
        break;
    }
  }, []);

  // Connection lifecycle (once).
  useEffect(() => {
    let retry = 0;
    let timer: number | undefined;
    let ping: number | undefined;
    let disposed = false;

    const connect = () => {
      setState((s) => ({ ...s, status: "connecting" }));
      const ws = new WebSocket(wsUrl(tfRef.current));
      wsRef.current = ws;
      ws.onopen = () => {
        retry = 0;
        setState((s) => ({ ...s, status: "open" }));
        ping = window.setInterval(() => ws.readyState === 1 && ws.send(JSON.stringify({ type: "ping" })), 25_000);
      };
      ws.onmessage = (e) => handle(JSON.parse(e.data));
      ws.onclose = () => {
        window.clearInterval(ping);
        if (disposed) return;
        setState((s) => ({ ...s, status: "closed" }));
        timer = window.setTimeout(connect, Math.min(15_000, 1000 * 2 ** retry++));
      };
      ws.onerror = () => ws.close();
    };
    connect();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      window.clearInterval(ping);
      wsRef.current?.close();
    };
  }, [handle]);

  // Timeframe switch.
  useEffect(() => {
    tfRef.current = timeframe;
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "subscribe", timeframe }));
  }, [timeframe]);

  return state;
}
