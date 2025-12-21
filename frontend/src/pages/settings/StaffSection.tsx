import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Badge, FormError } from "../../ui";
import { Card, LabeledInput, apiMessage, btnPrimary } from "./shared";

interface StaffMember {
  user_id: string;
  email: string;
  role: string;
}

const STAFF_KEY = ["business", "staff"] as const;

export default function StaffSection() {
  const qc = useQueryClient();
  const staff = useQuery({ queryKey: STAFF_KEY, queryFn: () => api<StaffMember[]>("/api/business/staff") });
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const add = useMutation({
    mutationFn: () => api("/api/business/staff", { method: "POST", body: JSON.stringify({ email, temp_password: pw }) }),
    onSuccess: () => {
      setEmail("");
      setPw("");
      return qc.invalidateQueries({ queryKey: STAFF_KEY });
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    add.mutate();
  }

  return (
    <Card title="Staff" description="People who can run the console. Each gets a temporary password.">
      <ul className="divide-y divide-line">
        {staff.data?.map((m) => (
          <li key={m.user_id} className="flex items-center gap-3 py-3">
            <span aria-hidden="true" className="grid h-9 w-9 place-items-center rounded-full bg-primary-soft text-sm font-bold uppercase text-primary-ink">
              {m.email.slice(0, 1)}
            </span>
            <span className="min-w-0 flex-1 truncate text-base font-medium text-ink">{m.email}</span>
            <Badge tone={m.role === "owner" ? "blue" : "neutral"}>{m.role}</Badge>
          </li>
        ))}
      </ul>
      <form aria-label="Add staff" onSubmit={onSubmit} className="mt-4 rounded-2xl bg-slate-50 p-4">
        <FormError>{add.isError ? apiMessage(add.error, { email_taken: "That email already has an account" }) : undefined}</FormError>
        <div className="flex flex-wrap items-end gap-3">
          <LabeledInput id="staff-email" label="Staff email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          <LabeledInput id="staff-pw" label="Temporary password" type="password" minLength={8} value={pw} onChange={(e) => setPw(e.target.value)} required autoComplete="new-password" />
          <button type="submit" className={btnPrimary} disabled={add.isPending}>
            Add staff
          </button>
        </div>
        <p className="mt-2 text-sm text-muted">They must choose a new password the first time they log in.</p>
      </form>
    </Card>
  );
}
