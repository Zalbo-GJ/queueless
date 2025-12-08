import { useCallback, useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api, post, useMe } from "../api/client";
import type { BusinessPublic, StaffSnapshot } from "../api/types";
import { useLiveSnapshot } from "../realtime/useLiveSnapshot";
import { Toast, friendlyError } from "../Toast";
import CurrentTicket, { type CounterAction } from "./console/CurrentTicket";
import WaitingList from "./console/WaitingList";
import DemoControls from "./console/DemoControls";
import { useDemoState } from "../demo/useDemoState";
import { Badge, Icon, inputBase } from "../ui";

const STORAGE_KEY = "ql.console.counter";

function readStored(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStored(id: string) {
  try {
    localStorage.setItem(STORAGE_KEY, id);
  } catch {
    // remembering the counter is a convenience only
  }
}

export default function ConsolePage() {
  const me = useMe();
  const { data, closedCode } = useLiveSnapshot<StaffSnapshot>("/ws/console");
  const [posted, setPosted] = useState<StaffSnapshot>();
  const [chosen, setChosen] = useState<string | null>(readStored);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string>();
  const dismiss = useCallback(() => setToast(undefined), []);

  // A socket frame is newer than the snapshot an action returned.
  useEffect(() => setPosted(undefined), [data]);

  const demo = useDemoState().data;
  const slug = me.data?.business.slug;
  const services = useQuery({
    queryKey: ["console-services", slug],
    queryFn: () => api<BusinessPublic>(`/api/public/businesses/${encodeURIComponent(slug ?? "")}`),
    enabled: !!slug,
    retry: false,
  });
  const serviceNames = Object.fromEntries((services.data?.services ?? []).map((s) => [s.id, s.name]));

  if (closedCode === 4401) return <Navigate to="/login" replace />;

  const snap = posted ?? data;
  const counter = snap?.counters.find((c) => c.id === chosen) ?? snap?.counters[0];
  const simulated = !!demo?.running && !!counter && !demo.taken_over.includes(counter.id);

  async function run(action: CounterAction) {
    if (!counter) return;
    setBusy(true);
    try {
      setPosted(await post<StaffSnapshot>(`/api/console/counters/${counter.id}/${action}`, {}));
    } catch (e) {
      setToast(friendlyError(e instanceof ApiError ? e.detail : undefined));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[2rem] font-extrabold leading-tight tracking-[-0.035em] sm:text-4xl">Console</h1>
          <p className="mt-1 text-base text-muted">Call, serve and finish customers at your counter.</p>
        </div>
        {snap && counter && (
          <div className="flex flex-wrap items-center gap-3">
            {!snap.is_open && <Badge tone="amber" dot>Queue closed</Badge>}
            {simulated && <Badge tone="blue" dot>Simulated</Badge>}
            <label htmlFor="counter" className="text-sm font-semibold text-ink">
              Counter
            </label>
            <select
              id="counter"
              value={counter.id}
              onChange={(e) => {
                setChosen(e.target.value);
                writeStored(e.target.value);
              }}
              className={`${inputBase} h-11 min-w-44 cursor-pointer font-semibold`}
            >
              {snap.counters.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
      {demo && counter && (
        <DemoControls state={demo} counter={counter} onError={() => setToast("Something went wrong. Please try again.")} />
      )}
      {!snap ? (
        <div aria-hidden="true" className="mt-8 grid gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <div className="h-80 animate-pulse rounded-3xl bg-slate-100" />
          <div className="h-80 animate-pulse rounded-3xl bg-slate-100" />
        </div>
      ) : snap.counters.length === 0 || !counter ? (
        <div className="mt-8 flex flex-col items-center rounded-3xl border border-dashed border-slate-300 bg-surface px-6 py-16 text-center">
          <span className="grid h-14 w-14 place-items-center rounded-2xl bg-primary-soft text-primary">
            <Icon name="monitor" className="h-7 w-7" />
          </span>
          <p className="mt-4 max-w-sm text-lg font-medium text-muted">No counters yet. Ask the owner to add one in Settings.</p>
        </div>
      ) : (
        <div className="mt-6 grid items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <CurrentTicket counter={counter} busy={busy} graceS={snap.grace_period_s} onAction={run} hideActions={simulated} />
          <WaitingList waiting={snap.waiting} services={serviceNames} />
        </div>
      )}
      {!snap && <p className="sr-only">Loading...</p>}
      {toast && <Toast message={toast} onDone={dismiss} />}
    </main>
  );
}
