import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { post } from "../../api/client";
import type { TicketView } from "../../api/types";
import { useNow } from "../../demo/clock";
import { FormError, Icon, buttonCls, errorMessage, inputBase } from "../../ui";

const pad = (n: number) => String(n).padStart(2, "0");

export function TravelTime({ ticket, token, onUpdate }: { ticket: TicketView; token: string; onUpdate: (t: TicketView) => void }) {
  const [minutes, setMinutes] = useState(ticket.travel_time_min !== null ? String(ticket.travel_time_min) : "");
  const save = useMutation({
    mutationFn: (m: number) => post<TicketView>(`/api/public/tickets/${encodeURIComponent(token)}/travel`, { travel_time_min: m }),
    onSuccess: onUpdate,
  });

  const valid = /^\d+$/.test(minutes) && Number(minutes) <= 240;
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (valid) save.mutate(Number(minutes));
  };

  const leaveAt = ticket.leave_at ? new Date(ticket.leave_at) : null;
  const now = useNow(); // demo time in a sandbox
  const leaveNow = leaveAt !== null && leaveAt.getTime() <= now();
  // sandboxes run in UTC; a real ticket shows the phone's local time
  const hh = (d: Date) => (ticket.demo ? d.getUTCHours() : d.getHours());
  const mm = (d: Date) => (ticket.demo ? d.getUTCMinutes() : d.getMinutes());

  return (
    <div className="mt-5 rounded-2xl border border-line bg-surface px-4 py-4 text-left">
      {leaveAt && (
        <p
          className={`mb-4 flex items-center justify-center gap-2 rounded-xl px-3 py-3 text-xl font-extrabold tabular-nums ${
            leaveNow ? "bg-emerald-50 text-emerald-800" : "bg-primary-soft text-primary-ink"
          }`}
        >
          <Icon name={leaveNow ? "check" : "clock"} className="h-5 w-5" />
          {leaveNow ? "Leave now" : `Leave by ${pad(hh(leaveAt))}:${pad(mm(leaveAt))}`}
        </p>
      )}
      <form onSubmit={onSubmit}>
        <FormError>
          {save.isError ? errorMessage((save.error as { detail?: unknown }).detail, { invalid_transition: "This ticket is no longer waiting." }) : null}
        </FormError>
        <label htmlFor="travel-time" className="mb-1.5 block text-sm font-semibold text-ink">
          How long does it take you to get here? (minutes)
        </label>
        <div className="flex gap-2">
          <input
            id="travel-time"
            type="number"
            inputMode="numeric"
            min={0}
            max={240}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
            className={`${inputBase} h-12 min-w-0 flex-1`}
          />
          <button type="submit" disabled={!valid || save.isPending} className={buttonCls("primary", "md", "h-12 shrink-0")}>
            Save
          </button>
        </div>
      </form>
    </div>
  );
}
