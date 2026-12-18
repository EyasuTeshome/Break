import { useMemo, useState } from "react";
import type { Signal, Timeframe } from "../types";
import { STATUS_LABEL, fmtPrice, fmtTime } from "../lib/format";

interface Props {
  signals: Signal[];
  timeframe: Timeframe;
  selectedId: string | null;
  onSelect: (s: Signal) => void;
}

export default function SignalFeed({ signals, timeframe, selectedId, onSelect }: Props) {
  const [onlyTf, setOnlyTf] = useState(false);
  const list = useMemo(
    () => signals.filter((s) => s.action !== "WAIT" && (!onlyTf || s.timeframe === timeframe)),
    [signals, onlyTf, timeframe],
  );
  const closed = list.filter((s) => s.result_r != null);
  const wins = closed.filter((s) => (s.result_r ?? 0) > 0).length;

  return (
    <div className="panel flex min-h-0 flex-col">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
        <div className="panel-title">Signal Feed</div>
        <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-400">
          <input type="checkbox" checked={onlyTf} onChange={(e) => setOnlyTf(e.target.checked)} className="accent-amber-500" />
          {timeframe} only
        </label>
      </div>
      {closed.length > 0 && (
        <div className="border-b border-slate-800 px-4 py-1.5 text-[11px] text-slate-500 num">
          Paper results: {wins}/{closed.length} winners · net {closed.reduce((a, s) => a + (s.result_r ?? 0), 0).toFixed(1)}R
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {list.length === 0 && <p className="p-4 text-sm text-slate-500">No signals yet.</p>}
        {list.map((s) => {
          const st = STATUS_LABEL[s.status];
          const buy = s.action === "BUY";
          return (
            <button
              key={s.id}
              onClick={() => onSelect(s)}
              className={`block w-full border-b border-slate-800/70 px-4 py-2.5 text-left transition hover:bg-slate-800/40 ${
                selectedId === s.id ? "bg-slate-800/60" : ""
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className={`rounded px-1.5 py-0.5 text-[11px] font-bold ${buy ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300"}`}>
                    {s.action}
                  </span>
                  <span className="text-xs font-medium text-slate-300">{s.timeframe}</span>
                  <span className="num text-xs text-slate-400">@ {fmtPrice(s.entry)}</span>
                </div>
                <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ${st?.cls}`}>
                  {st?.label}
                  {s.result_r != null && ` ${s.result_r > 0 ? "+" : ""}${s.result_r.toFixed(1)}R`}
                </span>
              </div>
              <div className="mt-1 truncate text-[11px] text-slate-500">{s.patterns.join(", ")}</div>
              <div className="mt-0.5 flex justify-between text-[10px] text-slate-600 num">
                <span>
                  SL {fmtPrice(s.sl)} · TP {fmtPrice(s.tp1)} / {fmtPrice(s.tp2)}
                </span>
                <span>
                  {s.confidence.toFixed(0)} · {fmtTime(s.time)}
                  {s.historical ? " · replay" : ""}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
