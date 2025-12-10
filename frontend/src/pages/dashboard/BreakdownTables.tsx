import type { ReactNode } from "react";
import type { Dashboard } from "../../api/types";
import { formatDuration } from "../../lib/formatDuration";

const dur = (v: number | null) => (v === null ? "—" : formatDuration(v));

function TableCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="rounded-[28px] border border-surface bg-surface p-5 shadow-card sm:p-6">
      <h2 className="mb-3 text-lg font-bold">{title}</h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[28rem] text-left text-sm">{children}</table>
      </div>
    </section>
  );
}

const th = "py-2 pr-4 text-xs font-semibold uppercase tracking-wide text-muted";
const td = "border-t border-line py-3 pr-4 tabular-nums";

export default function BreakdownTables({ data }: { data: Pick<Dashboard, "services" | "staff"> }) {
  return (
    <div className="grid gap-6">
      <TableCard title="By service">
        <thead>
          <tr>
            <th className={th}>Service</th>
            <th className={th}>Tickets</th>
            <th className={th}>Served</th>
            <th className={th}>Average wait</th>
            <th className={th}>Average service</th>
          </tr>
        </thead>
        <tbody>
          {data.services.map((s) => (
            <tr key={s.service_id}>
              <td className={`${td} font-semibold`}>{s.name}</td>
              <td className={td}>{s.tickets}</td>
              <td className={td}>{s.served}</td>
              <td className={td}>{dur(s.avg_wait_s)}</td>
              <td className={td}>{dur(s.avg_service_s)}</td>
            </tr>
          ))}
        </tbody>
      </TableCard>
      <TableCard title="By staff member">
        <thead>
          <tr>
            <th className={th}>Staff member</th>
            <th className={th}>Served</th>
            <th className={th}>Average service</th>
          </tr>
        </thead>
        <tbody>
          {data.staff.map((s) => (
            <tr key={s.user_id}>
              <td className={`${td} font-semibold`}>{s.email}</td>
              <td className={td}>{s.served}</td>
              <td className={td}>{dur(s.avg_service_s)}</td>
            </tr>
          ))}
        </tbody>
      </TableCard>
    </div>
  );
}
