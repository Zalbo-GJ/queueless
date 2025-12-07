import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, ME_KEY, post } from "../api/client";
import type { SignupIn } from "../api/types";
import { TryDemo } from "../TryDemo";
import { Field, FormError, SelectField, Shell, SubmitButton, errorMessage } from "../ui";

function timezones(): string[] {
  const own = Intl.DateTimeFormat().resolvedOptions().timeZone;
  let list: string[] = [];
  try {
    list = Intl.supportedValuesOf("timeZone");
  } catch {
    list = [];
  }
  return list.includes(own) ? list : [own, ...list];
}

export default function SignupPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [businessName, setBusinessName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [timezone, setTimezone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    setBusy(true);
    try {
      const body: SignupIn = { email, password, business_name: businessName, timezone };
      await post("/api/auth/signup", body);
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate("/app/settings");
    } catch (err) {
      const detail = err instanceof ApiError ? err.detail : undefined;
      setError(errorMessage(detail, { email_taken: "An account with this email already exists." }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell title="Create your account" subtitle="Set up your queue in a couple of minutes.">
      <form onSubmit={onSubmit} noValidate>
        <FormError>{error}</FormError>
        <Field id="business" label="Business name" value={businessName} onChange={(e) => setBusinessName(e.target.value)} required autoComplete="organization" />
        <Field id="email" label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
        <Field id="password" label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} autoComplete="new-password" hint="At least 8 characters." />
        <SelectField id="timezone" label="Time zone" value={timezone} onChange={(e) => setTimezone(e.target.value)}>
          {timezones().map((tz) => (
            <option key={tz} value={tz}>
              {tz.replace(/_/g, " ")}
            </option>
          ))}
        </SelectField>
        <div className="pt-2">
          <SubmitButton busy={busy}>Create account</SubmitButton>
        </div>
      </form>
      <TryDemo />
      <p className="mt-6 text-center text-sm text-muted">
        Already have an account?{" "}
        <Link to="/login" className="font-semibold text-primary underline-offset-4 hover:text-primary-hover hover:underline">
          Log in
        </Link>
      </p>
    </Shell>
  );
}
