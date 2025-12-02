import { useEffect } from "react";
import { Icon } from "./ui";

const TOAST_MS = 4000;

export function Toast({ message, onDone }: { message: string; onDone: () => void }) {
  useEffect(() => {
    const t = setTimeout(onDone, TOAST_MS);
    return () => clearTimeout(t);
  }, [message, onDone]);
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-6 z-50 flex justify-center px-4">
      <p
        role="status"
        className="flex animate-fade-up items-center gap-3 rounded-2xl bg-ink px-5 py-3.5 text-base font-medium text-on-primary shadow-lift"
      >
        <Icon name="alert" className="h-5 w-5 text-amber-300" />
        {message}
      </p>
    </div>
  );
}

const CODES: Record<string, string> = {
  counter_busy: "This counter already has a customer",
  counter_not_open: "Open this counter first",
  no_active_ticket: "There's no customer at this counter",
  invalid_transition: "That action isn't available right now",
  simulated_counter: "The simulator is running this counter. Take it over first.",
};

export function friendlyError(detail: unknown, extra: Record<string, string> = {}): string {
  if (typeof detail === "string") return extra[detail] ?? CODES[detail] ?? "Something went wrong";
  return "Something went wrong";
}
