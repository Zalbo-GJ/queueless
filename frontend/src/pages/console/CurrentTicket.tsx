import type { CounterRow } from "../../api/types";
import { useNow, useTicking } from "../../demo/clock";
import { Badge, Icon, buttonCls, type IconName } from "../../ui";

export type CounterAction =
  | "call-next"
  | "start"
  | "finish"
  | "no-show"
  | "recall"
  | "skip"
  | "open"
  | "pause"
  | "close";

function formatRemaining(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function GraceCountdown({ calledAt, graceS }: { calledAt: string; graceS: number }) {
  const deadline = new Date(calledAt).getTime() + graceS * 1000;
  // demo time in a sandbox, wall-clock time elsewhere
  const now = useTicking(useNow());
  const left = deadline - now;
  return (
    <p className="mt-3 text-base font-semibold tabular-nums text-muted">
      {left <= 0 ? "Removing…" : `Auto no-show in ${formatRemaining(left)}`}
    </p>
  );
}

const COUNTER_DOT: Record<string, string> = { open: "bg-emerald-500", paused: "bg-amber-500", closed: "bg-slate-400" };

export default function CurrentTicket({
  counter,
  busy,
  graceS,
  onAction,
  hideActions = false,
}: {
  counter: CounterRow;
  graceS: number;
  busy: boolean;
  onAction: (a: CounterAction) => void;
  /** The demo simulator drives this counter: show it, but no buttons. */
  hideActions?: boolean;
}) {
  const t = counter.current;
  const act = (a: CounterAction, label: string, icon: IconName, cls = buttonCls("secondary", "lg")) => (
    <button type="button" className={cls} disabled={busy} onClick={() => onAction(a)}>
      <Icon name={icon} />
      {label}
    </button>
  );
  const big = (variant: "primary" | "success") => buttonCls(variant, "xl", "w-full sm:w-auto sm:min-w-56");

  return (
    <section aria-label="Current customer" className="overflow-hidden rounded-[28px] border border-surface bg-surface shadow-card">
      <div className="p-6 sm:p-8">
        {t ? (
          <div className="mb-8">
            <Badge tone={t.status === "serving" ? "green" : "blue"} dot>
              {t.status === "serving" ? "Serving" : "Called"}
            </Badge>
            <p className="mt-4 text-7xl font-extrabold tabular-nums tracking-tight text-ink sm:text-8xl">{t.display_code}</p>
            <p className="mt-2 text-2xl font-semibold text-muted">{t.customer_name}</p>
            {t.status === "called" && t.called_at && <GraceCountdown calledAt={t.called_at} graceS={graceS} />}
          </div>
        ) : (
          <div className="mb-8 flex items-center gap-4">
            <span className="grid h-14 w-14 place-items-center rounded-2xl bg-slate-100 text-slate-500">
              <Icon name="users" className="h-7 w-7" />
            </span>
            <p className="text-2xl font-semibold text-muted">No customer at this counter</p>
          </div>
        )}
        {hideActions ? (
          <p className="text-base font-medium text-muted">The simulator is serving this counter. Take it over to use the buttons.</p>
        ) : (
        <div className="flex flex-wrap gap-3">
          {!t && act("call-next", "Call next", "bell", big("primary"))}
          {t?.status === "called" && (
            <>
              {act("start", "Start", "play", big("success"))}
              {act("recall", "Recall", "recall")}
              {act("skip", "Skip", "skip")}
              {act("no-show", "No-show", "userX")}
            </>
          )}
          {t?.status === "serving" && act("finish", "Finish", "check", big("primary"))}
        </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3 border-t border-line bg-slate-50/70 px-6 py-4 sm:px-8">
        <span className="inline-flex items-center gap-2 text-sm text-muted">
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${COUNTER_DOT[counter.status] ?? "bg-slate-400"}`} />
          <span>
            Counter is <strong className="font-semibold text-ink">{counter.status}</strong>
          </span>
        </span>
        {!hideActions && (
        <span className="ml-auto flex flex-wrap gap-2">
          {counter.status !== "open" && act("open", "Open counter", "power", buttonCls("secondary", "md"))}
          {counter.status === "open" && act("pause", "Pause counter", "pause", buttonCls("secondary", "md"))}
          {counter.status !== "closed" && act("close", "Close counter", "x", buttonCls("ghost", "md"))}
        </span>
        )}
      </div>
    </section>
  );
}
