import { useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { post } from "../api/client";
import type { TicketView } from "../api/types";
import { useLiveSnapshot } from "../realtime/useLiveSnapshot";
import DemoBanner from "../components/DemoBanner";
import { DemoNowProvider } from "../demo/clock";
import { formatEta } from "../lib/formatEta";
import { TravelTime } from "./ticket/TravelTime";
import { StillComing } from "./ticket/StillComing";
import { Feed } from "./ticket/Feed";
import { EnablePush } from "./ticket/EnablePush";
import { FormError, Icon, Shell, buttonCls, type IconName } from "../ui";

interface Tone {
  band: string;
  border: string;
  label: string;
  code: string;
  icon: IconName;
  iconBg: string;
  iconFg: string;
}

const WAITING: Tone = { band: "bg-primary-soft", border: "border-primary/20", label: "text-primary-ink/70", code: "text-primary-ink", icon: "clock", iconBg: "bg-primary-soft", iconFg: "text-primary" };
const ENDED: Tone = { band: "bg-slate-100", border: "border-line", label: "text-muted", code: "text-slate-500", icon: "x", iconBg: "bg-slate-100", iconFg: "text-slate-500" };

const TONES: Record<TicketView["status"], Tone> = {
  waiting: WAITING,
  called: { band: "bg-emerald-600", border: "border-emerald-600", label: "text-emerald-50/80", code: "text-on-primary", icon: "bell", iconBg: "bg-emerald-100", iconFg: "text-emerald-700" },
  serving: { band: "bg-emerald-50", border: "border-emerald-200", label: "text-emerald-800/70", code: "text-emerald-800", icon: "users", iconBg: "bg-emerald-100", iconFg: "text-emerald-700" },
  done: { ...ENDED, icon: "check", iconBg: "bg-emerald-100", iconFg: "text-emerald-700" },
  cancelled: ENDED,
  no_show: ENDED,
  expired: ENDED,
};

function statusLine(t: TicketView): string {
  switch (t.status) {
    case "waiting":
      return t.position !== null ? `You're #${t.position} in line` : "You're in line";
    case "called":
      return t.counter_name
        ? `It's your turn — go to ${t.counter_name}`
        : "It's your turn — please go to the counter";
    case "serving":
      return t.counter_name ? `You're being served at ${t.counter_name}` : "You're being served";
    case "done":
      return "All done — thanks for waiting";
    case "cancelled":
      return "You left the queue";
    case "no_show":
      return "You were marked as not present";
    case "expired":
      return "This ticket has expired";
  }
}

export default function TicketPage() {
  const { token = "" } = useParams();
  const { data, connected, closedCode } = useLiveSnapshot<TicketView>(
    `/ws/tickets/${encodeURIComponent(token)}`,
  );
  const [cancelled, setCancelled] = useState<TicketView | null>(null);
  // The latest POST response, shown until the next socket snapshot replaces it.
  const [local, setLocal] = useState<{ base: TicketView | undefined; view: TicketView } | null>(null);
  const applyView = (view: TicketView) => setLocal({ base: data, view });
  const cancel = useMutation({
    mutationFn: () => post<TicketView>(`/api/public/tickets/${encodeURIComponent(token)}/cancel`, {}),
    onSuccess: setCancelled,
  });

  if (closedCode === 4404) {
    return (
      <Shell title="We couldn't find this ticket">
        <p className="text-base text-muted">Check the link and try again.</p>
      </Shell>
    );
  }

  const ticket = cancelled ?? (local && local.base === data ? local.view : data);
  if (!ticket) {
    return (
      <Shell title="Your ticket">
        <p className="sr-only">Loading…</p>
        <div aria-hidden="true" className="space-y-3">
          <div className="h-40 animate-pulse rounded-2xl bg-slate-100" />
          <div className="h-16 animate-pulse rounded-2xl bg-slate-100" />
        </div>
      </Shell>
    );
  }

  const canCancel = ticket.status === "waiting" || ticket.status === "called";
  const onCancel = () => {
    if (window.confirm("Leave the queue? You will lose your place.")) cancel.mutate();
  };
  const tone = TONES[ticket.status];

  return (
    <Shell title="Your ticket" subtitle={ticket.service_name} banner={ticket.demo && <DemoBanner clock={ticket.demo} />}>
      <div className={`overflow-hidden rounded-2xl border ${tone.border}`}>
        <div className={`relative px-6 pb-7 pt-6 text-center ${tone.band}`}>
          <p className={`text-xs font-bold uppercase tracking-[0.2em] ${tone.label}`}>Ticket number</p>
          <p
            className={`mt-1 text-7xl font-extrabold tabular-nums tracking-tight ${tone.code}`}
            aria-label={`Ticket ${ticket.display_code}`}
          >
            {ticket.display_code}
          </p>
        </div>
        {/* perforation */}
        <div aria-hidden="true" className="relative h-0 border-t-2 border-dashed border-line">
          <span className="absolute -left-3 -top-3 h-6 w-6 rounded-full border border-line bg-surface" />
          <span className="absolute -right-3 -top-3 h-6 w-6 rounded-full border border-line bg-surface" />
        </div>
        <div aria-live="polite" className="px-6 py-6 text-center">
          <span className={`mx-auto grid h-10 w-10 place-items-center rounded-full ${tone.iconBg}`}>
            <Icon name={tone.icon} className={`h-5 w-5 ${tone.iconFg}`} />
          </span>
          <p className="mt-3 text-balance text-xl font-bold text-ink">{statusLine(ticket)}</p>
          {ticket.status === "waiting" && (
            <>
              <div className="mt-5 rounded-2xl bg-slate-50 px-4 py-4">
                <p className="text-xs font-bold uppercase tracking-[0.2em] text-muted">Estimated wait</p>
                <p className="mt-1 text-4xl font-extrabold tabular-nums tracking-tight text-primary">{formatEta(ticket.eta)}</p>
              </div>
              {ticket.still_coming_pending && <StillComing token={token} onUpdate={applyView} />}
              <DemoNowProvider clock={ticket.demo}>
                <TravelTime key={ticket.travel_time_min ?? "unset"} ticket={ticket} token={token} onUpdate={applyView} />
              </DemoNowProvider>
              {!ticket.queue_open && (
                <p className="mt-4 text-sm text-muted">
                  The queue is closed for new arrivals — you'll still be served.
                </p>
              )}
            </>
          )}
          {ticket.status === "called" && (
            <p className="mt-3 text-sm text-muted">Please head over now so you don't lose your turn.</p>
          )}
        </div>
      </div>
      {(ticket.status === "waiting" || ticket.status === "called") && <EnablePush token={token} />}
      <Feed items={ticket.notifications} />
      <div className="mt-6">
        <FormError>{cancel.isError ? "Couldn't cancel. Please try again." : null}</FormError>
        {canCancel && (
          <button type="button" onClick={onCancel} disabled={cancel.isPending} className={buttonCls("danger", "lg", "w-full")}>
            <Icon name="x" />
            Cancel my place
          </button>
        )}
      </div>
      <p className="mt-6 flex items-center justify-center gap-2 text-sm font-medium text-muted">
        <span aria-hidden="true" className="relative flex h-2.5 w-2.5">
          {connected && <span className="absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-60 motion-safe:animate-ping" />}
          <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${connected ? "bg-emerald-500" : "bg-amber-500"}`} />
        </span>
        {connected ? "live" : "reconnecting…"}
      </p>
      {connected && <p className="mt-1 text-center text-xs text-muted">This page updates by itself — no need to refresh.</p>}
    </Shell>
  );
}
