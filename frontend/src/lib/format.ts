export const fmtPrice = (p: number | null | undefined, digits = 2) =>
  p == null ? "—" : p.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const fmtMoney = (p: number | null | undefined) =>
  p == null ? "—" : "$" + p.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const fmtTime = (iso: string | number) => {
  const d = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

export const STATUS_LABEL: Record<string, { label: string; cls: string }> = {
  active: { label: "Active", cls: "bg-sky-500/15 text-sky-300 ring-sky-500/30" },
  tp1_hit: { label: "TP1 hit", cls: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30" },
  tp2_hit: { label: "TP2 hit", cls: "bg-emerald-500/25 text-emerald-200 ring-emerald-400/40" },
  stopped: { label: "Stopped", cls: "bg-rose-500/15 text-rose-300 ring-rose-500/30" },
  breakeven: { label: "Breakeven", cls: "bg-slate-500/20 text-slate-300 ring-slate-500/30" },
  expired: { label: "Expired", cls: "bg-slate-500/20 text-slate-400 ring-slate-500/30" },
};
