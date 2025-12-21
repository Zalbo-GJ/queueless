import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Badge, FormError } from "../../ui";
import { Card, LabeledInput, apiMessage, btnPrimary, btnSecondary } from "./shared";

export interface Service {
  id: string;
  name: string;
  prefix: string;
  default_duration_s: number;
  is_active: boolean;
}

export const SERVICES_KEY = ["business", "services"] as const;
const ERRORS = { prefix_taken: "That prefix is already used by another service" };

export function useServices() {
  return useQuery({ queryKey: SERVICES_KEY, queryFn: () => api<Service[]>("/api/business/services") });
}

function ServiceRow({ s }: { s: Service }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(s.name);
  const [prefix, setPrefix] = useState(s.prefix);
  const [mins, setMins] = useState(String(s.default_duration_s / 60));
  const patch = useMutation({
    mutationFn: (body: object) => api(`/api/business/services/${s.id}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => {
      setEditing(false);
      return qc.invalidateQueries({ queryKey: SERVICES_KEY });
    },
  });
  const deactivate = useMutation({
    mutationFn: () => api(`/api/business/services/${s.id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: SERVICES_KEY }),
  });

  if (editing) {
    return (
      <li className="py-3">
        <FormError>{patch.isError ? apiMessage(patch.error, ERRORS) : undefined}</FormError>
        <div className="flex flex-wrap items-end gap-3">
          <LabeledInput id={`n-${s.id}`} label="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <LabeledInput id={`p-${s.id}`} label="Prefix" value={prefix} maxLength={2} onChange={(e) => setPrefix(e.target.value.toUpperCase())} />
          <LabeledInput id={`m-${s.id}`} label="Minutes per customer" type="number" min={1} value={mins} onChange={(e) => setMins(e.target.value)} />
          <button type="button" className={btnPrimary} disabled={patch.isPending} onClick={() => patch.mutate({ name, prefix, default_duration_s: Math.round(Number(mins) * 60) })}>
            Save
          </button>
          <button type="button" className={btnSecondary} onClick={() => setEditing(false)}>
            Cancel
          </button>
        </div>
      </li>
    );
  }
  return (
    <li className="flex flex-wrap items-center gap-3 py-3">
      <span className="grid h-10 w-10 place-items-center rounded-xl bg-slate-100 text-sm font-bold tabular-nums text-ink">{s.prefix}</span>
      <span className="min-w-0">
        <span className={`block text-base font-semibold ${s.is_active ? "text-ink" : "text-slate-500 line-through"}`}>{s.name}</span>
        <span className="block text-sm text-muted">{Math.round(s.default_duration_s / 60)} min per customer</span>
      </span>
      {!s.is_active && <Badge>inactive</Badge>}
      <span className="ml-auto flex gap-2">
        <button type="button" className={btnSecondary} onClick={() => setEditing(true)} aria-label={`Edit ${s.name}`}>
          Edit
        </button>
        {s.is_active ? (
          <button type="button" className={btnSecondary} disabled={deactivate.isPending} onClick={() => deactivate.mutate()} aria-label={`Deactivate ${s.name}`}>
            Deactivate
          </button>
        ) : (
          <button type="button" className={btnSecondary} disabled={patch.isPending} onClick={() => patch.mutate({ is_active: true })} aria-label={`Reactivate ${s.name}`}>
            Reactivate
          </button>
        )}
      </span>
    </li>
  );
}

export default function ServicesSection() {
  const qc = useQueryClient();
  const services = useServices();
  const [name, setName] = useState("");
  const [prefix, setPrefix] = useState("");
  const [mins, setMins] = useState("10");
  const add = useMutation({
    mutationFn: () =>
      api("/api/business/services", {
        method: "POST",
        body: JSON.stringify({ name, prefix, default_duration_s: Math.round(Number(mins) * 60) }),
      }),
    onSuccess: () => {
      setName("");
      setPrefix("");
      return qc.invalidateQueries({ queryKey: SERVICES_KEY });
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    add.mutate();
  }

  return (
    <Card title="Services" description="What customers can line up for. The prefix starts each ticket number, e.g. H-001.">
      {services.isError && <FormError>Could not load services.</FormError>}
      <ul className="divide-y divide-line">{services.data?.map((s) => <ServiceRow key={s.id} s={s} />)}</ul>
      <form aria-label="Add service" onSubmit={onSubmit} className="mt-4 rounded-2xl bg-slate-50 p-4">
        <FormError>{add.isError ? apiMessage(add.error, ERRORS) : undefined}</FormError>
        <div className="flex flex-wrap items-end gap-3">
          <LabeledInput id="svc-name" label="Name" value={name} onChange={(e) => setName(e.target.value)} required />
          <LabeledInput id="svc-prefix" label="Prefix" value={prefix} maxLength={2} onChange={(e) => setPrefix(e.target.value.toUpperCase())} required />
          <LabeledInput id="svc-mins" label="Minutes per customer" type="number" min={1} value={mins} onChange={(e) => setMins(e.target.value)} required />
          <button type="submit" className={btnPrimary} disabled={add.isPending}>
            Add service
          </button>
        </div>
      </form>
    </Card>
  );
}
