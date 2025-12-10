import type { ServiceName } from "./types";
import type { TicketRow } from "../../api/types";
import { formatEta } from "../../lib/formatEta";
import { Icon } from "../../ui";

export default function WaitingList({ waiting, services }: { waiting: TicketRow[]; services: ServiceName }) {
  return (
    <section aria-label="Waiting" className="rounded-[28px] border border-surface bg-surface shadow-card">
      <div className="flex items-center justify-between border-b border-line px-5 py-4">
        <h2 className="text-lg font-bold">Waiting ({waiting.length})</h2>
        <Icon name="users" className="h-5 w-5 text-muted" />
      </div>
      {waiting.length === 0 ? (
        <div className="flex flex-col items-center px-5 py-12 text-center">
          <span className="grid h-12 w-12 place-items-center rounded-2xl bg-emerald-50 text-emerald-600">
            <Icon name="check" className="h-6 w-6" />
          </span>
          <p className="mt-3 text-base font-medium text-muted">Nobody is waiting.</p>
        </div>
      ) : (
        <table className="w-full text-left">
          <thead className="sr-only">
            <tr>
              <th>#</th>
              <th>Code</th>
              <th>Customer</th>
              <th>ETA</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {waiting.map((t, i) => (
              <tr key={t.id} className={`align-middle ${i === 0 ? "bg-primary-soft/50" : ""}`}>
                <td className="w-12 py-3 pl-5 pr-2">
                  <span
                    className={`grid h-8 w-8 place-items-center rounded-full text-sm font-bold tabular-nums ${
                      i === 0 ? "bg-primary text-on-primary" : "bg-slate-100 text-muted"
                    }`}
                  >
                    {t.position ?? "–"}
                  </span>
                </td>
                <td className="py-3 pr-3 text-lg font-bold tabular-nums">{t.display_code}</td>
                <td className="py-3 pr-3">
                  <span className="block truncate font-medium text-ink">{t.customer_name}</span>
                  <span className="block truncate text-sm text-muted">{services[t.service_id] ?? ""}</span>
                </td>
                <td className="whitespace-nowrap py-3 pr-5 text-right text-sm font-semibold tabular-nums text-muted">
                  {formatEta(t.eta)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
