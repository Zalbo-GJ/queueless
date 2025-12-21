import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ME_KEY, api, post } from "./api/client";
import { DEMO_KEY } from "./demo/useDemoState";
import { FormError, Icon, Spinner, buttonCls } from "./ui";

/** Whether the server offers the one-click demo, and a way to start it (new sandbox → console). */
export function useStartDemo() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const status = useQuery({
    queryKey: ["demo-status"],
    queryFn: () => api<{ enabled: boolean }>("/api/auth/demo"),
    retry: false,
    staleTime: Infinity,
  });

  async function start() {
    setBusy(true);
    setFailed(false);
    try {
      await post("/api/auth/demo", {});
      // a fresh sandbox: forget any earlier user and demo state
      qc.removeQueries({ queryKey: DEMO_KEY });
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate("/app/console");
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }

  return { enabled: !!status.data?.enabled, busy, failed, start };
}

/** "Try the demo": one click into a ready-made sandbox business. Hidden unless the server enables it. */
export function TryDemo() {
  const { enabled, busy, failed, start } = useStartDemo();
  if (!enabled) return null;

  return (
    <div className="mt-6">
      <div className="mb-6 flex items-center gap-3 text-xs font-semibold uppercase tracking-[0.2em] text-muted">
        <span className="h-px flex-1 bg-line" />
        or
        <span className="h-px flex-1 bg-line" />
      </div>
      <FormError>{failed ? "Couldn't start the demo. Please try again." : undefined}</FormError>
      <button type="button" onClick={start} disabled={busy} className={buttonCls("secondary", "lg", "w-full")}>
        {busy ? <Spinner /> : <Icon name="play" className="h-4 w-4 text-primary" />}
        Try the demo
      </button>
      <p className="mt-2 text-center text-sm text-muted">No sign-up — opens a sample service center with customers waiting.</p>
    </div>
  );
}
