import { useCallback, useEffect, useMemo, useState } from "react";
import BacktestPanel from "./components/BacktestPanel";
import PriceChart from "./components/PriceChart";
import RiskCalculator from "./components/RiskCalculator";
import SignalCard from "./components/SignalCard";
import SignalFeed from "./components/SignalFeed";
import { useMarketStream } from "./hooks/useMarketStream";
import { api } from "./lib/api";
import { fmtPrice } from "./lib/format";
import { ensureNotificationPermission, playChime, showBrowserNotification } from "./lib/notify";
import { TIMEFRAMES, type AppConfig, type Signal, type Timeframe } from "./types";

const DEFAULT_DISCLAIMER =
  "Educational analysis tool only — not financial advice. Trading XAU/USD carries a high risk of loss. This app never places orders.";

export default function App() {
  const [timeframe, setTimeframe] = useState<Timeframe>(() => (localStorage.getItem("tf") as Timeframe) || "15m");
  const [alerts, setAlerts] = useState(() => localStorage.getItem("alerts") === "1");
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [selected, setSelected] = useState<Signal | null>(null);
  const [toast, setToast] = useState<Signal | null>(null);

  useEffect(() => localStorage.setItem("tf", timeframe), [timeframe]);
  useEffect(() => localStorage.setItem("alerts", alerts ? "1" : "0"), [alerts]);
  useEffect(() => {
    api.config().then(setConfig).catch(() => setConfig(null));
  }, []);

  const onSignal = useCallback(
    (s: Signal, high: boolean) => {
      if (s.historical) return;
      setToast(s);
      window.setTimeout(() => setToast((t) => (t?.id === s.id ? null : t)), 8000);
      if (alerts && high) {
        playChime(s.action === "BUY");
        showBrowserNotification(
          `XAU/USD ${s.action} · ${s.timeframe} · ${s.confidence.toFixed(0)}%`,
          `Entry ${fmtPrice(s.entry)} · SL ${fmtPrice(s.sl)} · TP1 ${fmtPrice(s.tp1)} · TP2 ${fmtPrice(s.tp2)}\n${s.summary}`,
        );
      }
    },
    [alerts],
  );

  const stream = useMarketStream(timeframe, onSignal);

  const tfSignals = useMemo(() => stream.signals.filter((s) => s.timeframe === timeframe), [stream.signals, timeframe]);
  // Focus: user selection (on this timeframe) > latest open signal on this timeframe.
  const focus = useMemo(() => {
    if (selected && selected.timeframe === timeframe) return stream.signals.find((s) => s.id === selected.id) ?? selected;
    return tfSignals.find((s) => s.action !== "WAIT" && (s.status === "active" || s.status === "tp1_hit")) ?? null;
  }, [selected, tfSignals, stream.signals, timeframe]);

  const toggleAlerts = async () => {
    if (!alerts) {
      await ensureNotificationPermission();
      playChime(true); // unlocks audio playback after a user gesture
    }
    setAlerts(!alerts);
  };

  const selectSignal = (s: Signal) => {
    setSelected(s);
    if (s.timeframe !== timeframe) setTimeframe(s.timeframe);
  };

  const up = stream.price != null && stream.prevPrice != null && stream.price >= stream.prevPrice;

  return (
    <div className="flex min-h-screen flex-col">
      {/* ---------- header */}
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-slate-800 bg-slate-950/90 px-4 py-2.5 backdrop-blur">
        <div className="flex items-center gap-2">
          <div className="grid h-8 w-8 place-items-center rounded-md bg-amber-500 text-sm font-black text-slate-950">Au</div>
          <div>
            <div className="text-sm font-semibold text-slate-100">XAU/USD Signal Dashboard</div>
            <div className="text-[10px] uppercase tracking-wider text-slate-500">
              feed: {stream.provider || config?.provider || "…"} · alerts only, no auto-trading
            </div>
          </div>
        </div>

        <div className={`num text-2xl font-bold ${up ? "text-emerald-400" : "text-rose-400"}`}>{fmtPrice(stream.price)}</div>

        <nav className="flex rounded-lg bg-slate-900 p-0.5 ring-1 ring-slate-800">
          {TIMEFRAMES.map((tf) => (
            <button
              key={tf}
              onClick={() => { setTimeframe(tf); setSelected(null); }}
              className={`rounded-md px-3 py-1 text-xs font-semibold transition ${
                tf === timeframe ? "bg-amber-500 text-slate-950" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {tf}
            </button>
          ))}
        </nav>

        <div className="ml-auto flex items-center gap-3">
          <button
            onClick={toggleAlerts}
            title={`Sound + browser notification for new signals with confidence ≥ ${stream.highConfidence}`}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold ring-1 transition ${
              alerts ? "bg-amber-500/15 text-amber-300 ring-amber-500/40" : "bg-slate-900 text-slate-400 ring-slate-700"
            }`}
          >
            {alerts ? "🔔 Alerts on" : "🔕 Alerts off"}
          </button>
          <span className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <span className={`h-2 w-2 rounded-full ${stream.status === "open" ? "bg-emerald-400" : stream.status === "connecting" ? "bg-amber-400 animate-pulse" : "bg-rose-500"}`} />
            {stream.status === "open" ? "Live" : stream.status === "connecting" ? "Connecting" : "Offline — retrying"}
          </span>
        </div>
      </header>

      {stream.error && (
        <div className="bg-rose-500/10 px-4 py-1.5 text-xs text-rose-300">Data feed error: {stream.error}</div>
      )}

      {/* ---------- main grid */}
      <main className="grid flex-1 grid-cols-1 gap-3 p-3 xl:grid-cols-[1fr_400px]">
        <section className="flex min-w-0 flex-col gap-3">
          <div className="panel h-[58vh] min-h-[380px] overflow-hidden p-1">
            <PriceChart
              candles={stream.candles}
              snapshotId={stream.snapshotId}
              lastCandle={stream.lastCandle}
              analysis={stream.analysis}
              focusSignal={focus}
              timeframeSignals={tfSignals}
            />
          </div>
          <ZoneStrip analysis={stream.analysis} />
          <BacktestPanel defaults={config?.strategy ?? null} timeframe={timeframe} />
        </section>

        <aside className="flex min-w-0 flex-col gap-3">
          <SignalCard signal={focus} evaluation={stream.analysis?.evaluation ?? null} highConfidence={stream.highConfidence} />
          <RiskCalculator signal={focus} contractSize={Number(config?.strategy?.contract_size_oz ?? 100)} />
          <div className="flex h-[520px] flex-col">
            <SignalFeed signals={stream.signals} timeframe={timeframe} selectedId={focus?.id ?? null} onSelect={selectSignal} />
          </div>
        </aside>
      </main>

      <footer className="border-t border-slate-800 px-4 py-2.5 text-[11px] leading-relaxed text-slate-500">
        <strong className="text-amber-500/90">Risk disclaimer:</strong> {config?.disclaimer ?? DEFAULT_DISCLAIMER}
      </footer>

      {toast && (
        <button
          onClick={() => { selectSignal(toast); setToast(null); }}
          className={`fixed bottom-5 right-5 z-50 max-w-sm rounded-xl px-4 py-3 text-left shadow-2xl ring-1 ${
            toast.action === "BUY" ? "bg-emerald-950 ring-emerald-500/50" : "bg-rose-950 ring-rose-500/50"
          }`}
        >
          <div className="text-sm font-bold text-slate-100">
            New {toast.action} signal · {toast.timeframe} · {toast.confidence.toFixed(0)}%
          </div>
          <div className="mt-0.5 text-xs text-slate-300 num">
            Entry {fmtPrice(toast.entry)} · SL {fmtPrice(toast.sl)} · TP {fmtPrice(toast.tp1)} / {fmtPrice(toast.tp2)}
          </div>
          <div className="mt-1 line-clamp-2 text-[11px] text-slate-400">{toast.summary}</div>
        </button>
      )}
    </div>
  );
}

function ZoneStrip({ analysis }: { analysis: ReturnType<typeof useMarketStream>["analysis"] }) {
  if (!analysis?.zones.length) return null;
  const zones = [...analysis.zones].sort((a, b) => b.mid - a.mid);
  return (
    <div className="panel overflow-x-auto px-4 py-2.5">
      <div className="flex items-center gap-2">
        <span className="panel-title mr-1 shrink-0">Zones</span>
        {zones.map((z, i) => (
          <span
            key={i}
            title={`${z.swing_highs + z.swing_lows} swings · ${z.touches} touches · ${z.rejections} rejections`}
            className={`shrink-0 rounded-md px-2 py-1 text-[11px] num ring-1 ${
              z.kind === "support" ? "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30" : "bg-rose-500/10 text-rose-300 ring-rose-500/30"
            }`}
          >
            {z.kind === "support" ? "S" : "R"} {fmtPrice(z.low)}–{fmtPrice(z.high)} · {z.strength.toFixed(0)}
          </span>
        ))}
      </div>
    </div>
  );
}
