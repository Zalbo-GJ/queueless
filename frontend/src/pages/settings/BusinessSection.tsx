import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { FormError, Icon } from "../../ui";
import { Card, LabeledInput, apiMessage, btnPrimary, inputCls } from "./shared";

export interface BusinessSettings {
  name: string;
  timezone: string;
  opening_hours: Record<string, string[][]>;
  settings: {
    grace_period_s?: number;
    skip_places?: number;
    still_coming_position?: number;
    still_coming_unseen_s?: number;
    still_coming_reply_s?: number;
    leave_buffer_min?: number;
  };
  /** Whether today's (business-local) queue is open. */
  queue_is_open: boolean;
}

const DAYS: [string, string][] = [
  ["mon", "Monday"],
  ["tue", "Tuesday"],
  ["wed", "Wednesday"],
  ["thu", "Thursday"],
  ["fri", "Friday"],
  ["sat", "Saturday"],
  ["sun", "Sunday"],
];

interface DayState {
  closed: boolean;
  start: string;
  end: string;
  rest: string[][]; // extra intervals are kept untouched
}

function toDays(hours: BusinessSettings["opening_hours"]): Record<string, DayState> {
  return Object.fromEntries(
    DAYS.map(([k]) => {
      const iv = hours[k] ?? [];
      return [k, { closed: iv.length === 0, start: iv[0]?.[0] ?? "09:00", end: iv[0]?.[1] ?? "17:00", rest: iv.slice(1) }];
    }),
  );
}

function fromDays(days: Record<string, DayState>): BusinessSettings["opening_hours"] {
  return Object.fromEntries(
    DAYS.map(([k]) => {
      const d = days[k];
      return [k, d.closed ? [] : [[d.start, d.end], ...d.rest]];
    }),
  );
}

export default function BusinessSection({ business }: { business: BusinessSettings }) {
  const qc = useQueryClient();
  const [name, setName] = useState(business.name);
  const [timezone, setTimezone] = useState(business.timezone);
  const [days, setDays] = useState(() => toDays(business.opening_hours));
  const st = business.settings;
  const [grace, setGrace] = useState(String(st.grace_period_s ?? 180));
  const [skip, setSkip] = useState(String(st.skip_places ?? 3));
  const [stillPos, setStillPos] = useState(String(st.still_coming_position ?? 2));
  const [unseenMin, setUnseenMin] = useState(String(Math.round((st.still_coming_unseen_s ?? 1800) / 60)));
  const [replyMin, setReplyMin] = useState(String(Math.round((st.still_coming_reply_s ?? 300) / 60)));
  const [bufferMin, setBufferMin] = useState(String(st.leave_buffer_min ?? 5));
  const [invalid, setInvalid] = useState(false);
  const [saved, setSaved] = useState(false);

  const save = useMutation({
    mutationFn: () =>
      api("/api/business", {
        method: "PATCH",
        body: JSON.stringify({
          name,
          timezone,
          opening_hours: fromDays(days),
          settings: {
            grace_period_s: Number(grace),
            skip_places: Number(skip),
            still_coming_position: Number(stillPos),
            still_coming_unseen_s: Number(unseenMin) * 60,
            still_coming_reply_s: Number(replyMin) * 60,
            leave_buffer_min: Number(bufferMin),
          },
        }),
      }),
    onSuccess: () => {
      setSaved(true);
      return qc.invalidateQueries({ queryKey: ["business"] });
    },
  });

  const setDay = (k: string, patch: Partial<DayState>) => setDays((d) => ({ ...d, [k]: { ...d[k], ...patch } }));

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSaved(false);
    const ok = [grace, skip, stillPos, unseenMin, replyMin, bufferMin].every((v) => Number.isInteger(Number(v)) && Number(v) >= 1);
    setInvalid(!ok);
    if (ok) save.mutate();
  }

  return (
    <Card title="Business" description="Your public name, time zone and how long a called customer has to show up.">
      <form aria-label="Business settings" onSubmit={onSubmit}>
        <FormError>{invalid ? "Timing values must be whole numbers of at least 1." : save.isError ? apiMessage(save.error) : undefined}</FormError>
        <div className="grid gap-4 sm:grid-cols-2">
          <LabeledInput id="biz-name" label="Business name" value={name} onChange={(e) => setName(e.target.value)} required />
          <LabeledInput id="biz-tz" label="Timezone" value={timezone} onChange={(e) => setTimezone(e.target.value)} required />
          <LabeledInput id="grace" label="Grace period (seconds)" type="number" min={1} value={grace} onChange={(e) => setGrace(e.target.value)} />
          <LabeledInput id="skip" label="Skip places" type="number" min={1} value={skip} onChange={(e) => setSkip(e.target.value)} />
          <LabeledInput id="still-pos" label="Still-coming check at position" type="number" min={1} value={stillPos} onChange={(e) => setStillPos(e.target.value)} />
          <LabeledInput id="still-unseen" label="Ask if not seen for (minutes)" type="number" min={1} value={unseenMin} onChange={(e) => setUnseenMin(e.target.value)} />
          <LabeledInput id="still-reply" label="Reply time (minutes)" type="number" min={1} value={replyMin} onChange={(e) => setReplyMin(e.target.value)} />
          <LabeledInput id="leave-buffer" label="Leave-home buffer (minutes)" type="number" min={1} value={bufferMin} onChange={(e) => setBufferMin(e.target.value)} />
        </div>
        <fieldset className="mt-7">
          <legend className="mb-3 text-sm font-semibold text-ink">Opening hours</legend>
          <div className="divide-y divide-line overflow-hidden rounded-2xl border border-line">
            {DAYS.map(([k, label]) => (
              <div key={k} className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
                <span className="w-24 text-sm font-semibold text-ink">{label}</span>
                {!days[k].closed ? (
                  <span className="flex items-center gap-2">
                    <input aria-label={`${label} opens`} type="time" className={inputCls.replace("w-full", "w-auto")} value={days[k].start} onChange={(e) => setDay(k, { start: e.target.value })} />
                    <span className="text-sm text-muted">to</span>
                    <input aria-label={`${label} closes`} type="time" className={inputCls.replace("w-full", "w-auto")} value={days[k].end} onChange={(e) => setDay(k, { end: e.target.value })} />
                  </span>
                ) : (
                  <span className="text-sm text-muted">Closed all day</span>
                )}
                <label className="ml-auto flex min-h-11 cursor-pointer items-center gap-2 rounded-full px-2 text-sm text-muted hover:bg-canvas">
                  <input type="checkbox" className="h-4 w-4 cursor-pointer accent-primary" checked={days[k].closed} onChange={(e) => setDay(k, { closed: e.target.checked })} />
                  {label} closed
                </label>
              </div>
            ))}
          </div>
        </fieldset>
        <div className="mt-6 flex items-center gap-4">
          <button type="submit" className={btnPrimary} disabled={save.isPending}>
            Save business
          </button>
          {saved && (
            <span role="status" className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700">
              <Icon name="check" className="h-4 w-4" />
              Saved
            </span>
          )}
        </div>
      </form>
    </Card>
  );
}
