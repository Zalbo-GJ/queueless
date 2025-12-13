import type { DashboardKpis } from "../../api/types";
import { formatDuration } from "../../lib/formatDuration";

const DASH = "—";
const dur = (v: number | null) => (v === null ? DASH : formatDuration(v));
const pct = (v: number | null) => (v === null ? DASH : `${Math.round(v)}%`);
const rate = (v: number | null) => (v === null ? DASH : pct(v * 100));

export default function KpiTiles({ kpis }: { kpis: DashboardKpis }) {
  const tiles: [string, string][] = [
    ["Tickets", String(kpis.tickets)],
    ["Served", String(kpis.served)],
    ["Average wait", dur(kpis.avg_wait_s)],
    ["90% waited less than", dur(kpis.p90_wait_s)],
    ["No-shows", rate(kpis.no_show_rate)],
    ["Cancelled", rate(kpis.cancel_rate)],
    ["Prediction error", dur(kpis.mae_s)],
    ["Within predicted range", pct(kpis.within_range_pct)],
  ];
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {tiles.map(([label, value]) => (
        <div key={label} data-tile className="rounded-3xl border border-surface bg-surface p-5 shadow-card">
          <dt className="text-sm font-medium text-muted">{label}</dt>
          <dd className="mt-1 text-2xl font-bold tabular-nums text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
