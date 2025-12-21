import type { DemoState } from "../../api/types";
import { useDemoAction } from "../../demo/useDemoState";
import { Icon, buttonCls } from "../../ui";

/** Sandbox-only bar: run or pause the simulated day, and take over or hand back this counter. */
export default function DemoControls({
  state,
  counter,
  onError,
}: {
  state: DemoState;
  counter: { id: string; name: string };
  onError: () => void;
}) {
  const action = useDemoAction();
  const takenOver = state.taken_over.includes(counter.id);
  const send = (path: string, body?: unknown) => action.mutate({ path, body }, { onError });
  const busy = action.isPending;

  return (
    <section
      aria-label="Demo simulation"
      className="mt-6 flex flex-wrap items-center gap-3 rounded-2xl border border-primary/20 bg-primary-soft/60 p-4"
    >
      <p className="mr-auto text-sm font-semibold text-primary-ink">
        {state.running
          ? "The simulator is serving customers at every counter you haven't taken over."
          : "Press Run to watch a busy day play out at 10× speed."}
      </p>
      <button
        type="button"
        disabled={busy}
        className={buttonCls(state.running ? "secondary" : "primary", "md")}
        onClick={() => send("/api/demo/simulation", { running: !state.running })}
      >
        <Icon name={state.running ? "pause" : "play"} className="h-4 w-4" />
        {state.running ? "Pause simulation" : "Run a busy day"}
      </button>
      <button
        type="button"
        disabled={busy}
        className={buttonCls("secondary", "md")}
        onClick={() => send(`/api/demo/counters/${counter.id}/${takenOver ? "handback" : "takeover"}`)}
      >
        <Icon name={takenOver ? "recall" : "users"} className="h-4 w-4" />
        {takenOver ? "Hand back" : `Take over ${counter.name}`}
      </button>
    </section>
  );
}
