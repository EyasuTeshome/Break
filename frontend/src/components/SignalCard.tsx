import type { Signal } from "../types";
import { STATUS_LABEL, fmtPrice, fmtTime } from "../lib/format";

interface Props {
  signal: Signal | null;
  evaluation: Signal | null;
  highConfidence: number;
}

/** The "what should I do now" panel: active trade idea, or the engine's WAIT reasoning. */
export default function SignalCard({ signal, evaluation, highConfidence }: Props) {
  const s = signal ?? evaluation;
  if (!s) {
    return (
      <div className="panel p-4">
        <div className="panel-title">Current Signal</div>
        <p className="mt-3 text-sm text-slate-500">Waiting for data…</p>
      </div>
    );
  }
  const isTrade = s.action !== "WAIT";
  const buy = s.action === "BUY";
  const color = !isTrade ? "text-slate-300" : buy ? "text-emerald-400" : "text-rose-400";
  const ring = !isTrade ? "ring-slate-700" : buy ? "ring-emerald-500/40" : "ring-rose-500/40";
  const status = STATUS_LABEL[s.status];

  return (
    <div className={`panel p-4 ring-1 ${ring}`}>
      <div className="flex items-center justify-between">
        <div className="panel-title">{isTrade ? "Active Signal" : "Engine Status"} · {s.timeframe}</div>
        <span className="text-[11px] text-slate-500">{fmtTime(s.time)}</span>
      </div>

      <div className="mt-2 flex items-end justify-between gap-2">
        <div className={`text-2xl font-bold tracking-tight ${color}`}>
          {isTrade ? (buy ? "▲ Potential BUY Entry" : "▼ Potential SELL Entry") : "◼ WAIT"}
        </div>
        {isTrade && status && (
          <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${status.cls}`}>{status.label}</span>
        )}
      </div>

      {isTrade && (
        <>
          <ConfidenceBar value={s.confidence} high={highConfidence} />
          <div className="mt-3 grid grid-cols-2 gap-2 text-sm">
            <Level label="Entry" value={fmtPrice(s.entry)} sub={s.entry_zone ? `zone ${fmtPrice(s.entry_zone[0])}–${fmtPrice(s.entry_zone[1])}` : undefined} cls="text-yellow-300" />
            <Level label="Stop Loss" value={fmtPrice(s.sl)} sub={`risk $${fmtPrice(s.risk_per_oz)}/oz`} cls="text-rose-300" />
            <Level label="Take Profit 1" value={fmtPrice(s.tp1)} sub={`R:R 1:${s.rr1?.toFixed(2)}`} cls="text-emerald-300" />
            <Level label="Take Profit 2" value={fmtPrice(s.tp2)} sub={`R:R 1:${s.rr2?.toFixed(2)}`} cls="text-emerald-300" />
          </div>
        </>
      )}

      <p className="mt-3 text-sm leading-relaxed text-slate-200">{s.summary}</p>
      {s.reasons.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs leading-relaxed text-slate-400">
          {s.reasons.map((r, i) => (
            <li key={i} className="flex gap-1.5">
              <span className="text-amber-500">•</span>
              <span>{r}</span>
            </li>
          ))}
        </ul>
      )}
      {!isTrade && s.indicators && (
        <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-slate-500 num">
          <span>RSI {s.indicators.rsi ?? "—"}</span>
          <span>ATR {s.indicators.atr ?? "—"}</span>
          <span>EMA50 {fmtPrice(s.indicators.ema_fast)}</span>
          <span>EMA200 {fmtPrice(s.indicators.ema_slow)}</span>
        </div>
      )}
    </div>
  );
}

function ConfidenceBar({ value, high }: { value: number; high: number }) {
  const cls = value >= high ? "bg-emerald-400" : value >= 60 ? "bg-amber-400" : "bg-slate-400";
  return (
    <div className="mt-3">
      <div className="flex justify-between text-[11px] text-slate-400">
        <span>Confidence</span>
        <span className="num font-semibold text-slate-200">{value.toFixed(0)}/100{value >= high ? " · HIGH" : ""}</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-800">
        <div className={`h-full ${cls}`} style={{ width: `${Math.min(100, value)}%` }} />
      </div>
    </div>
  );
}

function Level({ label, value, sub, cls }: { label: string; value: string; sub?: string; cls: string }) {
  return (
    <div className="rounded-lg bg-slate-950/60 px-3 py-2 ring-1 ring-slate-800">
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`num text-base font-semibold ${cls}`}>{value}</div>
      {sub && <div className="num text-[10px] text-slate-500">{sub}</div>}
    </div>
  );
}
