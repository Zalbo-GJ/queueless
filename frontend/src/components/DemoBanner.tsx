import type { DemoClock } from "../api/types";
import { useSimNow, useTicking } from "../demo/clock";
import { Icon } from "../ui";

function hhmm(ms: number): string {
  // sandboxes run in UTC (Demo City Service Center's time zone)
  return new Date(ms).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
}

/** Slim strip on every sandbox page: the speed-up, the ticking demo clock and time left. */
export default function DemoBanner({ clock, expiresAt }: { clock: DemoClock; expiresAt?: string }) {
  const simNow = useTicking(useSimNow(clock));
  const real = useTicking(Date.now, 15_000);
  const minsLeft = expiresAt ? Math.max(0, Math.ceil((new Date(expiresAt).getTime() - real) / 60_000)) : null;
  return (
    <div className="border-b border-primary/20 bg-primary-soft text-primary-ink">
      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 text-sm font-semibold sm:px-6">
        <span className="inline-flex items-center gap-2">
          <Icon name="clock" className="h-4 w-4" />
          Demo time runs {clock.scale}× faster
        </span>
        <span role="status" aria-live="off" className="tabular-nums">
          Demo clock {hhmm(simNow)}
        </span>
        {minsLeft !== null && <span className="text-primary-ink/80 sm:ml-auto">Sandbox ends in {minsLeft} min</span>}
      </div>
    </div>
  );
}
