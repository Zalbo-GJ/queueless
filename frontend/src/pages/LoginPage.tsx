import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, ME_KEY, post } from "../api/client";
import { TryDemo } from "../TryDemo";
import { Field, FormError, Shell, SubmitButton, errorMessage } from "../ui";

interface LoginOut {
  must_change_password: boolean;
}

export default function LoginPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    setBusy(true);
    try {
      const out = await post<LoginOut>("/api/auth/login", { email, password });
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate(out.must_change_password ? "/change-password" : "/app/console");
    } catch (err) {
      const detail = err instanceof ApiError ? err.detail : undefined;
      setError(errorMessage(detail, { invalid_credentials: "Wrong email or password" }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell title="Log in" subtitle="Welcome back.">
      <form onSubmit={onSubmit} noValidate>
        <FormError>{error}</FormError>
        <Field id="email" label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
        <Field id="password" label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        <div className="pt-2">
          <SubmitButton busy={busy}>Log in</SubmitButton>
        </div>
      </form>
      <TryDemo />
      <p className="mt-6 text-center text-sm text-muted">
        New here?{" "}
        <Link to="/signup" className="font-semibold text-primary underline-offset-4 hover:text-primary-hover hover:underline">
          Create an account
        </Link>
      </p>
    </Shell>
  );
}
