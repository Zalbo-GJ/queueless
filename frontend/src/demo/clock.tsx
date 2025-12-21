import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { DemoClock } from "../api/types";

/** Returns "now" in ms: simulated time in a sandbox, wall-clock time elsewhere. */
export type NowFn = () => number;

const realNow: NowFn = () => Date.now();
const NowContext = createContext<NowFn>(realNow);

/**
 * A ticking simulated clock built from the server's last reading: sim time when it was
 * received plus the real time since then, times the scale. Re-anchors on every new reading.
 */
export function useSimNow(clock: DemoClock | null | undefined): NowFn {
  const simNow = clock?.sim_now;
  const scale = clock?.scale ?? 1;
  return useMemo(() => {
    if (!simNow) return realNow;
    const simAt = new Date(simNow).getTime();
    const realAt = Date.now();
    return () => simAt + (Date.now() - realAt) * scale;
  }, [simNow, scale]);
}

/** Makes `useNow()` below return simulated time for everything inside (e.g. grace countdowns). */
export function DemoNowProvider({ clock, children }: { clock: DemoClock | null | undefined; children: ReactNode }) {
  const now = useSimNow(clock);
  return <NowContext.Provider value={now}>{children}</NowContext.Provider>;
}

export function useNow(): NowFn {
  return useContext(NowContext);
}

/** Re-renders every `ms` and returns the current value of `now()`. */
export function useTicking(now: NowFn, ms = 1000): number {
  const [value, setValue] = useState(now);
  useEffect(() => {
    setValue(now());
    const id = setInterval(() => setValue(now()), ms);
    return () => clearInterval(id);
  }, [now, ms]);
  return value;
}
