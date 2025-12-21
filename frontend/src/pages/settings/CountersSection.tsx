import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { FormError } from "../../ui";
import { Card, LabeledInput, apiMessage, btnPrimary } from "./shared";
import { useServices, type Service } from "./ServicesSection";

interface CounterCfg {
  id: string;
  name: string;
  status: string;
  service_ids: string[];
}

const COUNTERS_KEY = ["business", "counters"] as const;

function ServiceChecks({ services, value, onChange, label }: { services: Service[]; value: string[]; onChange: (v: string[]) => void; label: string }) {
  return (
    <fieldset className="flex flex-wrap gap-2">
      <legend className="sr-only">{label}</legend>
      {services
        .filter((s) => s.is_active || value.includes(s.id))
        .map((s) => (
          <label key={s.id} className="flex min-h-11 cursor-pointer items-center gap-2 rounded-full border border-line bg-surface px-4 text-sm font-medium transition-colors duration-150 hover:border-slate-300 has-[:checked]:border-primary has-[:checked]:bg-primary-soft has-[:checked]:text-primary-ink">
            <input
              type="checkbox"
              className="h-4 w-4 cursor-pointer accent-primary"
              checked={value.includes(s.id)}
              onChange={(e) => onChange(e.target.checked ? [...value, s.id] : value.filter((x) => x !== s.id))}
            />
            {s.name}
          </label>
        ))}
    </fieldset>
  );
}

function CounterRowEditor({ c, services }: { c: CounterCfg; services: Service[] }) {
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (service_ids: string[]) => api(`/api/business/counters/${c.id}`, { method: "PATCH", body: JSON.stringify({ service_ids }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: COUNTERS_KEY }),
  });
  return (
    <li className="py-3">
      <p className="mb-2.5 text-base font-semibold text-ink">{c.name}</p>
      <FormError>{save.isError ? apiMessage(save.error) : undefined}</FormError>
      <ServiceChecks services={services} value={c.service_ids} onChange={(v) => save.mutate(v)} label={`Services for ${c.name}`} />
    </li>
  );
}

export default function CountersSection() {
  const qc = useQueryClient();
  const services = useServices().data ?? [];
  const counters = useQuery({ queryKey: COUNTERS_KEY, queryFn: () => api<CounterCfg[]>("/api/business/counters") });
  const [name, setName] = useState("");
  const [ids, setIds] = useState<string[]>([]);
  const add = useMutation({
    mutationFn: () => api("/api/business/counters", { method: "POST", body: JSON.stringify({ name, service_ids: ids }) }),
    onSuccess: () => {
      setName("");
      setIds([]);
      return qc.invalidateQueries({ queryKey: COUNTERS_KEY });
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    add.mutate();
  }

  return (
    <Card title="Counters" description="Desks or chairs where staff serve people, and which services each one handles.">
      <ul className="divide-y divide-line">{counters.data?.map((c) => <CounterRowEditor key={c.id} c={c} services={services} />)}</ul>
      <form aria-label="Add counter" onSubmit={onSubmit} className="mt-4 rounded-2xl bg-slate-50 p-4">
        <FormError>{add.isError ? apiMessage(add.error) : undefined}</FormError>
        <div className="flex flex-wrap items-end gap-3">
          <LabeledInput id="ctr-name" label="Counter name" value={name} onChange={(e) => setName(e.target.value)} required />
          <button type="submit" className={btnPrimary} disabled={add.isPending}>
            Add counter
          </button>
        </div>
        <div className="mt-3">
          <ServiceChecks services={services.filter((s) => s.is_active)} value={ids} onChange={setIds} label="Services for the new counter" />
        </div>
      </form>
    </Card>
  );
}
