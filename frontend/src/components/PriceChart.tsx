import { useEffect, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { Analysis, Candle, Signal } from "../types";
import { ZonesPrimitive } from "./zonesPrimitive";

interface Props {
  candles: Candle[];
  snapshotId: number;
  lastCandle: Candle | null;
  analysis: Analysis | null;
  focusSignal: Signal | null;
  timeframeSignals: Signal[];
}

const t = (s: number) => s as UTCTimestamp;

export default function PriceChart({ candles, snapshotId, lastCandle, analysis, focusSignal, timeframeSignals }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const candleSeries = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const emaFast = useRef<ISeriesApi<"Line"> | null>(null);
  const emaSlow = useRef<ISeriesApi<"Line"> | null>(null);
  const zones = useRef(new ZonesPrimitive());
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const priceLines = useRef<IPriceLine[]>([]);
  const [show, setShow] = useState({ zones: true, patterns: true, ema: true, signals: true });

  // ---- create chart once
  useEffect(() => {
    const el = box.current!;
    const c = createChart(el, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#94a3b8", fontSize: 11 },
      grid: { vertLines: { color: "rgba(51,65,85,0.25)" }, horzLines: { color: "rgba(51,65,85,0.25)" } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#334155" },
      timeScale: { borderColor: "#334155", timeVisible: true, secondsVisible: false, rightOffset: 8 },
    });
    const cs = c.addSeries(CandlestickSeries, {
      upColor: "#10b981", downColor: "#f43f5e", borderVisible: false,
      wickUpColor: "#10b981", wickDownColor: "#f43f5e",
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    cs.attachPrimitive(zones.current);
    emaFast.current = c.addSeries(LineSeries, { color: "#f59e0b", lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, title: "EMA50" });
    emaSlow.current = c.addSeries(LineSeries, { color: "#818cf8", lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, title: "EMA200" });
    markers.current = createSeriesMarkers(cs, []);
    chart.current = c;
    candleSeries.current = cs;
    return () => {
      c.remove();
      chart.current = null;
    };
  }, []);

  // ---- full data on snapshot (timeframe switch / reconnect)
  useEffect(() => {
    if (!candleSeries.current || !candles.length) return;
    candleSeries.current.setData(candles.map((c) => ({ ...c, time: t(c.time) })));
    chart.current?.timeScale().setVisibleLogicalRange({ from: candles.length - 150, to: candles.length + 5 });
  }, [snapshotId]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- live forming candle
  useEffect(() => {
    if (lastCandle && candleSeries.current) {
      try {
        candleSeries.current.update({ ...lastCandle, time: t(lastCandle.time) });
      } catch {
        /* out-of-order tick right after a timeframe switch */
      }
    }
  }, [lastCandle]);

  // ---- overlays from analysis
  useEffect(() => {
    zones.current.setZones(show.zones && analysis ? analysis.zones : []);
    const toLine = (pts: { time: number; value: number }[]) => pts.map((p) => ({ time: t(p.time), value: p.value }));
    emaFast.current?.setData(show.ema && analysis ? toLine(analysis.ema_fast) : []);
    emaSlow.current?.setData(show.ema && analysis ? toLine(analysis.ema_slow) : []);
  }, [analysis, show.zones, show.ema]);

  // ---- markers: patterns + signals
  useEffect(() => {
    const list: SeriesMarker<Time>[] = [];
    if (show.patterns && analysis) {
      // Labels only on the most recent patterns to keep the chart readable.
      const labelFrom = analysis.last_closed - 40 * barSeconds(analysis.patterns);
      for (const p of analysis.patterns) {
        list.push({
          time: t(p.time),
          position: p.direction >= 0 ? "belowBar" : "aboveBar",
          shape: "circle",
          size: 0.4,
          color: p.direction > 0 ? "#34d399" : p.direction < 0 ? "#fb7185" : "#94a3b8",
          text: p.time >= labelFrom ? abbreviate(p.name) : "",
        });
      }
    }
    if (show.signals) {
      for (const s of timeframeSignals) {
        if (s.action === "WAIT") continue;
        list.push({
          time: t(Date.parse(s.time) / 1000),
          position: s.action === "BUY" ? "belowBar" : "aboveBar",
          shape: s.action === "BUY" ? "arrowUp" : "arrowDown",
          color: s.action === "BUY" ? "#10b981" : "#f43f5e",
          size: 1.6,
          text: `${s.action} ${s.confidence.toFixed(0)}`,
        });
      }
    }
    list.sort((a, b) => (a.time as number) - (b.time as number));
    markers.current?.setMarkers(list);
  }, [analysis, timeframeSignals, show.patterns, show.signals]);

  // ---- entry / SL / TP lines for the focused signal
  useEffect(() => {
    const cs = candleSeries.current;
    if (!cs) return;
    priceLines.current.forEach((l) => cs.removePriceLine(l));
    priceLines.current = [];
    const s = focusSignal;
    if (!s || s.action === "WAIT" || s.entry == null) return;
    const add = (price: number | null, color: string, title: string, style = LineStyle.Dashed) => {
      if (price == null) return;
      priceLines.current.push(cs.createPriceLine({ price, color, title, lineStyle: style, lineWidth: 2, axisLabelVisible: true }));
    };
    add(s.entry, "#facc15", `ENTRY ${s.action}`, LineStyle.Solid);
    add(s.sl, "#f43f5e", "SL");
    add(s.tp1, "#34d399", `TP1 1:${s.rr1?.toFixed(1)}`);
    add(s.tp2, "#10b981", `TP2 1:${s.rr2?.toFixed(1)}`);
  }, [focusSignal]);

  const toggle = (k: keyof typeof show) => setShow((s) => ({ ...s, [k]: !s[k] }));

  return (
    <div className="relative h-full w-full">
      <div className="absolute left-2 top-2 z-10 flex gap-1">
        {(Object.keys(show) as (keyof typeof show)[]).map((k) => (
          <button
            key={k}
            onClick={() => toggle(k)}
            className={`rounded px-2 py-0.5 text-[11px] font-medium capitalize ring-1 transition ${
              show[k] ? "bg-slate-800/90 text-slate-200 ring-slate-600" : "bg-slate-900/60 text-slate-500 ring-slate-800"
            }`}
          >
            {k}
          </button>
        ))}
      </div>
      <div ref={box} className="h-full w-full" />
    </div>
  );
}

/** Smallest gap between pattern times ~= bar length (fallback 1 minute). */
function barSeconds(patterns: { time: number }[]): number {
  let best = Infinity;
  for (let i = 1; i < patterns.length; i++) {
    const d = patterns[i].time - patterns[i - 1].time;
    if (d > 0 && d < best) best = d;
  }
  return Number.isFinite(best) ? best : 60;
}

function abbreviate(name: string): string {
  const map: Record<string, string> = {
    "Bullish Engulfing": "BuE",
    "Bearish Engulfing": "BeE",
    "Hammer / Bullish Pin Bar": "Pin",
    "Shooting Star / Bearish Pin Bar": "SS",
    "Morning Star": "MS",
    "Evening Star": "ES",
    Doji: "D",
  };
  return map[name] ?? name;
}
