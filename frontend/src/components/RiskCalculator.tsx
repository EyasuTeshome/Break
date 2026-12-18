import { useEffect, useMemo, useState } from "react";
import type { Signal } from "../types";
import { fmtMoney, fmtPrice } from "../lib/format";

interface Props {
  signal: Signal | null;
  contractSize: number; // oz per 1.00 lot
}

function usePersisted(key: string, initial: string) {
  const [v, setV] = useState(() => localStorage.getItem(key) ?? initial);
  useEffect(() => localStorage.setItem(key, v), [key, v]);
  return [v, setV] as const;
}

/**
 * Position sizing: lots = (balance × risk%) / (|entry − SL| × contract size).
 * Rounded DOWN to 0.01 lot so the real risk never exceeds your limit.
 */
export default function RiskCalculator({ signal, contractSize }: Props) {
  const [balance, setBalance] = usePersisted("risk.balance", "10000");
  const [riskPct, setRiskPct] = usePersisted("risk.pct", "1");
  const [entry, setEntry] = useState("");
  const [sl, setSl] = useState("");

  // Prefill from the focused signal.
  useEffect(() => {
    if (signal && signal.action !== "WAIT") {
      setEntry(String(signal.entry ?? ""));
      setSl(String(signal.sl ?? ""));
    }
  }, [signal?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const r = useMemo(() => {
    const b = parseFloat(balance), p = parseFloat(riskPct), e = parseFloat(entry), s = parseFloat(sl);
    if (![b, p, e, s].every(Number.isFinite) || b <= 0 || p <= 0 || e === s) return null;
    const riskAmt = (b * p) / 100;
    const dist = Math.abs(e - s);
    const exact = riskAmt / (dist * contractSize);
    const lots = Math.floor(exact * 100 + 1e-9) / 100;
    const pnl = (tp: number | null) => (tp == null ? null : Math.abs(tp - e) * lots * contractSize);
    return {
      riskAmt, dist, exact, lots, oz: lots * contractSize,
      actual: lots * dist * contractSize,
      tp1: signal?.action !== "WAIT" ? pnl(signal?.tp1 ?? null) : null,
      tp2: signal?.action !== "WAIT" ? pnl(signal?.tp2 ?? null) : null,
    };
  }, [balance, riskPct, entry, sl, contractSize, signal]);

  return (
    <div className="panel p-4">
      <div className="panel-title">Risk Calculator</div>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <Field label="Account balance ($)" value={balance} onChange={setBalance} />
        <Field label="Risk per trade (%)" value={riskPct} onChange={setRiskPct} step="0.1" />
        <Field label="Entry" value={entry} onChange={setEntry} step="0.01" />
        <Field label="Stop loss" value={sl} onChange={setSl} step="0.01" />
      </div>
      {r ? (
        <div className="mt-3 rounded-lg bg-slate-950/60 p-3 ring-1 ring-slate-800">
          <div className="flex items-baseline justify-between">
            <span className="text-xs text-slate-400">Recommended size</span>
            <span className="num text-2xl font-bold text-amber-300">{r.lots.toFixed(2)} lots</span>
          </div>
          <div className="mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5 text-[11px] text-slate-400 num">
            <span>Max risk</span><span className="text-right text-slate-200">{fmtMoney(r.riskAmt)}</span>
            <span>Actual risk at SL</span><span className="text-right text-rose-300">{fmtMoney(r.actual)}</span>
            <span>Stop distance</span><span className="text-right">${fmtPrice(r.dist)}</span>
            <span>Units</span><span className="text-right">{fmtPrice(r.oz)} oz</span>
            {r.tp1 != null && (<><span>Profit at TP1</span><span className="text-right text-emerald-300">{fmtMoney(r.tp1)}</span></>)}
            {r.tp2 != null && (<><span>Profit at TP2</span><span className="text-right text-emerald-300">{fmtMoney(r.tp2)}</span></>)}
          </div>
          {r.lots < 0.01 && (
            <p className="mt-2 text-[11px] text-amber-400">
              Required size ({r.exact.toFixed(4)} lots) is below the 0.01 minimum — skip the trade or reduce the stop distance.
            </p>
          )}
        </div>
      ) : (
        <p className="mt-3 text-xs text-slate-500">Enter balance, risk %, entry and stop loss.</p>
      )}
      <p className="mt-2 text-[10px] text-slate-600">1.00 lot = {contractSize} oz. Check your broker's contract size and margin rules.</p>
    </div>
  );
}

function Field({ label, value, onChange, step = "1" }: { label: string; value: string; onChange: (v: string) => void; step?: string }) {
  return (
    <label className="block">
      <span className="text-[10px] uppercase tracking-wider text-slate-500">{label}</span>
      <input className="input num mt-0.5" type="number" step={step} value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}
