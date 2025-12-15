import { buttonCls } from "../../ui";

export type PresetId = "today" | "7d" | "30d";

export const PRESETS: { id: PresetId; label: string; days: number }[] = [
  { id: "today", label: "Today", days: 1 },
  { id: "7d", label: "Last 7 days", days: 7 },
  { id: "30d", label: "Last 30 days", days: 30 },
];

/** Today's date (YYYY-MM-DD) in the given IANA timezone. */
export function localToday(timeZone: string, at: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone }).format(at);
}

/** Shift a YYYY-MM-DD string by whole days (UTC noon avoids DST/timezone edge cases). */
export function addDays(date: string, days: number): string {
  const d = new Date(`${date}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function presetRange(id: PresetId, today: string): [string, string] {
  const days = PRESETS.find((p) => p.id === id)!.days;
  return [addDays(today, -(days - 1)), today];
}

function short(date: string): string {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" }).format(
    new Date(`${date}T12:00:00Z`),
  );
}

export function rangeText(from: string, to: string): string {
  return from === to ? short(from) : `${short(from)} – ${short(to)}`;
}

export default function RangePicker({
  value,
  onChange,
  from,
  to,
}: {
  value: PresetId;
  onChange: (id: PresetId) => void;
  from: string;
  to: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <div role="group" aria-label="Date range" className="inline-flex gap-1 rounded-xl border border-line bg-surface p-1">
        {PRESETS.map((p) => (
          <button
            key={p.id}
            type="button"
            aria-pressed={value === p.id}
            onClick={() => onChange(p.id)}
            className={buttonCls(value === p.id ? "primary" : "ghost", "md", "px-3 text-sm")}
          >
            {p.label}
          </button>
        ))}
      </div>
      <span className="text-sm font-medium text-muted">{rangeText(from, to)}</span>
    </div>
  );
}
