import type { TicketNotification } from "../../api/types";

const pad = (n: number) => String(n).padStart(2, "0");

export function Feed({ items }: { items: TicketNotification[] }) {
  if (items.length === 0) return null;
  return (
    <section className="mt-6">
      <h2 className="mb-2 text-xs font-bold uppercase tracking-[0.2em] text-muted">Updates</h2>
      <ul className="divide-y divide-line rounded-2xl border border-line bg-surface">
        {items.map((n, i) => {
          const d = new Date(n.at);
          return (
            <li key={`${n.at}-${n.kind}-${i}`} className="flex items-start gap-3 px-4 py-3">
              <time dateTime={n.at} className="mt-px shrink-0 text-sm font-semibold tabular-nums text-muted">
                {pad(d.getHours())}:{pad(d.getMinutes())}
              </time>
              <span className="min-w-0 text-sm text-ink [overflow-wrap:anywhere]">{n.text}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
