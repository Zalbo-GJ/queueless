import { Navigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, useMe } from "../api/client";
import BusinessSection, { type BusinessSettings } from "./settings/BusinessSection";
import ServicesSection from "./settings/ServicesSection";
import CountersSection from "./settings/CountersSection";
import StaffSection from "./settings/StaffSection";
import QueueSection from "./settings/QueueSection";
import { SECTIONS } from "./settings/shared";
import { FormError, Icon } from "../ui";

export default function SettingsPage() {
  const me = useMe();
  const isOwner = me.data?.role === "owner";
  const business = useQuery({
    queryKey: ["business"],
    queryFn: () => api<BusinessSettings>("/api/business"),
    enabled: isOwner,
  });

  if (me.data && !isOwner) return <Navigate to="/app/console" replace />;

  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
      <h1 className="text-[2rem] font-extrabold leading-tight tracking-[-0.035em] sm:text-4xl">Settings</h1>
      <p className="mt-1 text-base text-muted">Set up how your queue works, who runs it and where customers join.</p>
      <div className="mt-8 grid gap-8 lg:grid-cols-[13rem_minmax(0,1fr)]">
        <nav aria-label="Settings sections" className="hidden lg:block">
          <ul className="sticky top-24 space-y-1">
            {SECTIONS.map((s) => (
              <li key={s.id}>
                <a
                  href={`#${s.id}`}
                  className="flex min-h-10 items-center gap-2.5 rounded-lg px-3 text-sm font-semibold text-muted transition-colors hover:bg-surface hover:text-ink"
                >
                  <Icon name={s.icon} className="h-4 w-4" />
                  {s.title}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="min-w-0 space-y-6">
          {business.isError && <FormError>Could not load settings.</FormError>}
          {business.data && (
            // queue_is_open is left out of the key so toggling the queue never resets unsaved edits
            <BusinessSection key={JSON.stringify({ ...business.data, queue_is_open: undefined })} business={business.data} />
          )}
          <ServicesSection />
          <CountersSection />
          <StaffSection />
          {me.data && <QueueSection slug={me.data.business.slug} initialOpen={business.data?.queue_is_open} />}
        </div>
      </div>
    </main>
  );
}
