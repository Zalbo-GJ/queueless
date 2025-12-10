import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, useMe } from "../api/client";
import type { Dashboard } from "../api/types";
import { FormError, Spinner } from "../ui";
import { apiMessage } from "./settings/shared";
import { useNow } from "../demo/clock";
import { useDemoState } from "../demo/useDemoState";
import RangePicker, { localToday, presetRange, type PresetId } from "./dashboard/RangePicker";
import KpiTiles from "./dashboard/KpiTiles";
import BreakdownTables from "./dashboard/BreakdownTables";
import QueueLengthChart from "./dashboard/QueueLengthChart";
import ThroughputChart from "./dashboard/ThroughputChart";
import AccuracyChart from "./dashboard/AccuracyChart";

const ERRORS = {
  owner_required: "Only the business owner can view the dashboard.",
  invalid_range: "That date range is not valid.",
  range_too_long: "Please choose a range of 31 days or fewer.",
};

export default function DashboardPage() {
  const me = useMe();
  const tz = me.data?.business.timezone;
  const [preset, setPreset] = useState<PresetId>("today");
  const now = useNow(); // a sandbox's "today" is its demo date
  // wait to learn whether this is a sandbox, or "today" would first be the real date
  const demoKnown = !useDemoState().isPending;
  const ready = !!tz && demoKnown;
  const [from, to] = useMemo(
    () => (ready && tz ? presetRange(preset, localToday(tz, new Date(now()))) : ["", ""]),
    [preset, tz, now, ready],
  );

  const q = useQuery<Dashboard>({
    queryKey: ["dashboard", from, to],
    queryFn: () => api<Dashboard>(`/api/dashboard?from=${from}&to=${to}`),
    enabled: ready,
    retry: false,
    placeholderData: keepPreviousData,
  });
  // keepPreviousData shows the old range's numbers under the new range's label until the new
  // response lands: say so, and dim them, instead of passing them off as the new period.
  const stale = q.isPlaceholderData;

  return (
    <main className="mx-auto w-full max-w-6xl space-y-6 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-[2rem] font-extrabold leading-tight tracking-[-0.035em] sm:text-4xl">Dashboard</h1>
        <div className="flex flex-wrap items-center gap-3">
          {/* Always mounted, so screen readers announce the text when it appears. */}
          <p role="status" aria-live="polite" className="text-sm text-muted">
            {stale ? "Updating…" : ""}
          </p>
          {ready && <RangePicker value={preset} onChange={setPreset} from={from} to={to} />}
        </div>
      </div>
      {q.isError && <FormError>{apiMessage(q.error, ERRORS)}</FormError>}
      {(me.isLoading || q.isLoading) && (
        <div role="status" aria-label="Loading" className="grid gap-3">
          <div className="flex items-center gap-2 text-muted">
            <Spinner /> Loading…
          </div>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 8 }, (_, i) => (
              <div key={i} className="h-20 animate-pulse rounded-2xl bg-slate-100" />
            ))}
          </div>
        </div>
      )}
      {q.data && (
        <section
          aria-label="Dashboard results"
          aria-busy={stale}
          className={`space-y-6 transition-opacity${stale ? " opacity-50" : ""}`}
        >
          {q.data.kpis.tickets === 0 ? (
            <p className="rounded-[28px] border border-surface bg-surface p-8 text-center text-muted shadow-card">
              No tickets in this period yet.
            </p>
          ) : (
            <>
              <KpiTiles kpis={q.data.kpis} />
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="lg:col-span-2">
                  <QueueLengthChart slots={q.data.queue_length} />
                </div>
                <ThroughputChart perHour={q.data.served_per_hour} />
                <AccuracyChart accuracy={q.data.accuracy} />
              </div>
              <BreakdownTables data={q.data} />
            </>
          )}
        </section>
      )}
    </main>
  );
}
