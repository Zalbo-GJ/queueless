import { useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import DemoBanner from "../components/DemoBanner";
import { ApiError, api, post } from "../api/client";
import type { BusinessPublic, JoinIn, JoinOut } from "../api/types";
import { formatEta } from "../lib/formatEta";
import { Badge, Field, FormError, Icon, Shell, Spinner, SubmitButton, errorMessage } from "../ui";

const NAME_MAX = 60; // matches the backend's JoinIn.customer_name limit

const JOIN_ERRORS = {
  queue_closed: "This queue is closed right now",
  not_found: "We couldn't find this place",
};

export default function JoinPage() {
  const { slug = "" } = useParams();
  const navigate = useNavigate();
  const [serviceId, setServiceId] = useState("");
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");

  const business = useQuery({
    queryKey: ["business", slug],
    queryFn: () => api<BusinessPublic>(`/api/public/businesses/${encodeURIComponent(slug)}`),
    retry: false,
  });

  const join = useMutation({
    mutationFn: (body: JoinIn) =>
      post<JoinOut>(`/api/public/businesses/${encodeURIComponent(slug)}/tickets`, body),
    onSuccess: (out) => navigate(`/t/${out.token}`),
  });

  if (business.isPending) {
    return <Shell title="Loading…">
        <div className="space-y-3" aria-hidden="true">
          <div className="h-20 animate-pulse rounded-2xl bg-slate-100" />
          <div className="h-20 animate-pulse rounded-2xl bg-slate-100" />
        </div>
      </Shell>;
  }
  if (business.isError) {
    const notFound = business.error instanceof ApiError && business.error.status === 404;
    return (
      <Shell title={notFound ? "We couldn't find this place" : "Something went wrong"}>
        <p className="text-base text-muted">
          {notFound ? "Check the link or QR code and try again." : "Please try again in a moment."}
        </p>
      </Shell>
    );
  }

  const b = business.data;
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!serviceId) return;
    join.mutate({ service_id: serviceId, customer_name: name.trim(), phone: phone.trim() || null });
  };

  return (
    <Shell
      banner={b.demo && <DemoBanner clock={b.demo} />}
      title={b.name}
      subtitle="Join the line from your phone — we'll keep your place."
      eyebrow={
        <Badge tone={b.is_open ? "green" : "neutral"} dot>
          {b.is_open ? "Open now" : "Closed now"}
        </Badge>
      }
    >
      <form onSubmit={onSubmit}>
        <fieldset className="mb-6">
          <legend className="mb-2 text-sm font-semibold text-ink">Choose a service</legend>
          <div className="space-y-2.5">
            {b.services.map((s) => {
              const selected = serviceId === s.id;
              return (
                <label
                  key={s.id}
                  htmlFor={`svc-${s.id}`}
                  className={`group flex cursor-pointer items-center gap-4 rounded-2xl border p-4 transition-all duration-150 ${
                    selected
                      ? "border-primary bg-primary-soft/60 ring-4 ring-primary/15"
                      : "border-line bg-surface hover:border-slate-300 hover:bg-slate-50"
                  }`}
                >
                  <input
                    id={`svc-${s.id}`}
                    type="radio"
                    name="service"
                    value={s.id}
                    checked={selected}
                    onChange={() => setServiceId(s.id)}
                    className="h-5 w-5 cursor-pointer accent-primary"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block text-base font-semibold text-ink">{s.name}</span>
                    <span className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
                      <span className="inline-flex items-center gap-1.5">
                        <Icon name="users" className="h-4 w-4" />
                        <span>{s.waiting} waiting</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <Icon name="clock" className="h-4 w-4" />
                        <span>{s.typical_wait === null ? "No counter open" : formatEta(s.typical_wait)}</span>
                      </span>
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>
        <Field
          id="name"
          label="Your name"
          required
          maxLength={NAME_MAX}
          autoComplete="given-name"
          hint="Staff will call you by this name."
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Field
          id="phone"
          label="Phone (optional)"
          type="tel"
          autoComplete="tel"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
        />
        <FormError>
          {join.isError ? errorMessage(join.error instanceof ApiError ? join.error.detail : null, JOIN_ERRORS) : null}
        </FormError>
        <div className="pt-2">
          <SubmitButton busy={join.isPending || !serviceId}>
            {join.isPending ? <><Spinner /> Joining…</> : <>Join the queue <Icon name="arrowRight" /></>}
          </SubmitButton>
        </div>
        {!serviceId && <p className="mt-3 text-center text-sm text-muted">Pick a service to continue.</p>}
      </form>
    </Shell>
  );
}
