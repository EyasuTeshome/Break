import { useEffect, useRef, useState } from "react";
import { ColorType, LineSeries, createChart, type UTCTimestamp } from "lightweight-charts";
import { api } from "../lib/api";
import { STATUS_LABEL, fmtPrice, fmtTime } from "../lib/format";
import { TIMEFRAMES, type BacktestResult, type Timeframe } from "../types";

interface Props {
  defaults: Record<string, number | boolean> | null;
  timeframe: Timeframe;
}

// The most useful knobs to experiment with; everything else lives in backend/app/config.py.
const TUNABLE: { key: string; label: string; step?: string }[] = [
  { key: "min_rr", label: "Min R:R (TP2)", step: "0.1" },
  { key: "tp1_min_rr", label: "Min R:R (TP1)", step: "0.1" },
  { key: "sl_atr_buffer", label: "SL ATR buffer", step: "0.05" },
  { key: "zone_proximity_atr", label: "Zone proximity (ATR)", step: "0.05" },
  { key: "min_confidence", label: "Min confidence", step: "1" },
  { key: "rsi_oversold", label: "RSI oversold", step: "1" },
  { key: "rsi_overbought", label: "RSI overbought", step: "1" },
];

export default function BacktestPanel({ defaults, timeframe }: Props) {
  const [tf, setTf] = useState<Timeframe>(timeframe);
  const [bars, setBars] = useState(2000);
  const [params, setParams] = useState<Record<string, string>>({});
  const [trend, setTrend] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const eqBox = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (defaults) {
      setParams(Object.fromEntries(TUNABLE.map((t) => [t.key, String(defaults[t.key])])));
      setTrend(Boolean(defaults.require_trend_alignment));
    }
  }, [defaults]);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const overrides: Record<string, number | boolean> = { require_trend_alignment: trend };
      for (const [k, v] of Object.entries(params)) if (v !== "" && Number.isFinite(+v)) overrides[k] = +v;
      setResult(await api.backtest(tf, bars, overrides));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // Equity curve chart.
  useEffect(() => {
    if (!result || !eqBox.current) return;
    const c = createChart(eqBox.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#94a3b8", fontSize: 10 },
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(51,65,85,0.3)" } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      handleScroll: false,
      handleScale: false,
    });
    const up = result.stats.end_balance >= result.stats.start_balance;
    const line = c.addSeries(LineSeries, { color: up ? "#10b981" : "#f43f5e", lineWidth: 2, priceLineVisible: false });
    const seen = new Set<number>();
    line.setData(
      result.equity_curve
        .filter((p) => (seen.has(p.time) ? false : (seen.add(p.time), true)))
        .map((p) => ({ time: p.time as UTCTimestamp, value: p.equity })),
    );
    c.timeScale().fitContent();
    return () => c.remove();
  }, [result]);

  const st = result?.stats;

  return (
    <div className="panel p-4">
      <div className="flex items-center justify-between">
        <div className="panel-title">Backtest · Paper-test the rules</div>
        {st && <span className="text-[11px] text-slate-500">{fmtTime(st.from)} → {fmtTime(st.to)} · {st.bars} bars</span>}
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
        <label className="block">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">Timeframe</span>
          <select className="input mt-0.5" value={tf} onChange={(e) => setTf(e.target.value as Timeframe)}>
            {TIMEFRAMES.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">Bars</span>
          <input className="input num mt-0.5" type="number" min={100} max={5000} step={100} value={bars} onChange={(e) => setBars(+e.target.value)} />
        </label>
        {TUNABLE.map((t) => (
          <label key={t.key} className="block">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">{t.label}</span>
            <input
              className="input num mt-0.5" type="number" step={t.step}
              value={params[t.key] ?? ""}
              onChange={(e) => setParams((p) => ({ ...p, [t.key]: e.target.value }))}
            />
          </label>
        ))}
        <label className="flex items-end gap-2 pb-2 text-xs text-slate-300">
          <input type="checkbox" checked={trend} onChange={(e) => setTrend(e.target.checked)} className="accent-amber-500" />
          Trend-only
        </label>
      </div>

      <div className="mt-3 flex items-center gap-3">
        <button
          onClick={run} disabled={busy}
          className="rounded-md bg-amber-500 px-4 py-1.5 text-sm font-semibold text-slate-950 transition hover:bg-amber-400 disabled:opacity-50"
        >
          {busy ? "Running…" : "Run backtest"}
        </button>
        {error && <span className="text-xs text-rose-400">{error}</span>}
      </div>

      {st && result && (
        <>
          <div className="mt-4 grid grid-cols-3 gap-2 sm:grid-cols-6">
            <Stat label="Trades" value={`${st.trades}`} sub={st.open_trades ? `${st.open_trades} open` : undefined} />
            <Stat label="Win rate" value={`${st.win_rate}%`} sub={`${st.wins}W / ${st.losses}L`} />
            <Stat label="Avg R" value={`${st.avg_r > 0 ? "+" : ""}${st.avg_r}R`} good={st.avg_r > 0} sub={`planned 1:${st.avg_planned_rr}`} />
            <Stat label="Profit factor" value={st.profit_factor == null ? "—" : `${st.profit_factor}`} good={(st.profit_factor ?? 0) > 1} />
            <Stat label="Max drawdown" value={`${st.max_drawdown_pct}%`} sub={`${st.max_drawdown_r}R`} good={false} />
            <Stat label="Return" value={`${st.return_pct > 0 ? "+" : ""}${st.return_pct}%`} good={st.return_pct > 0} sub={`${st.total_r}R total`} />
          </div>
          <div ref={eqBox} className="mt-3 h-36 w-full" />
          <div className="mt-3 max-h-56 overflow-y-auto rounded-lg ring-1 ring-slate-800">
            <table className="w-full text-left text-[11px] num">
              <thead className="sticky top-0 bg-slate-900 text-slate-500">
                <tr>
                  <th className="px-2 py-1.5">Time</th><th>Side</th><th>Entry</th><th>SL</th><th>TP2</th><th>Pattern</th><th>Result</th><th className="pr-2 text-right">R</th>
                </tr>
              </thead>
              <tbody>
                {[...result.trades].reverse().slice(0, 100).map((t, i) => (
                  <tr key={i} className="border-t border-slate-800/70 text-slate-300">
                    <td className="px-2 py-1 text-slate-500">{fmtTime(t.time)}</td>
                    <td className={t.action === "BUY" ? "text-emerald-400" : "text-rose-400"}>{t.action}</td>
                    <td>{fmtPrice(t.entry)}</td>
                    <td>{fmtPrice(t.sl)}</td>
                    <td>{fmtPrice(t.tp2)}</td>
                    <td className="max-w-32 truncate text-slate-500">{t.patterns.join(", ")}</td>
                    <td>{STATUS_LABEL[t.status]?.label}</td>
                    <td className={`pr-2 text-right ${(t.r ?? 0) > 0 ? "text-emerald-400" : "text-rose-400"}`}>{t.r == null ? "open" : t.r.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[10px] text-slate-600">
            Fills at signal-candle close, SL assumed before TP inside the same candle, {String(defaults?.bt_cost_per_oz ?? "")}$/oz costs deducted.
            Results on synthetic (mock) data are meaningless — use real history (CSV / API) to evaluate the rules.
          </p>
        </>
      )}
    </div>
  );
}

function Stat({ label, value, sub, good }: { label: string; value: string; sub?: string; good?: boolean }) {
  const cls = good === undefined ? "text-slate-100" : good ? "text-emerald-400" : "text-rose-400";
  return (
    <div className="rounded-lg bg-slate-950/60 px-3 py-2 ring-1 ring-slate-800">
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`num text-lg font-semibold ${cls}`}>{value}</div>
      {sub && <div className="num text-[10px] text-slate-500">{sub}</div>}
    </div>
  );
}
