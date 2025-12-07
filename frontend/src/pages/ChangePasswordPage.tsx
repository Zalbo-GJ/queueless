import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, ME_KEY, post, useMe } from "../api/client";
import { Field, FormError, Shell, SubmitButton, errorMessage } from "../ui";

export default function ChangePasswordPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const me = useMe();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  if (me.isLoading) return null;
  if (!me.data) return <Navigate to="/login" replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    setBusy(true);
    try {
      await post("/api/auth/change-password", { current_password: current, new_password: next });
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate("/app/console");
    } catch (err) {
      const detail = err instanceof ApiError ? err.detail : undefined;
      setError(errorMessage(detail, { invalid_credentials: "Your current password is incorrect." }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell title="Change your password" subtitle="Choose a new password to continue.">
      <form onSubmit={onSubmit} noValidate>
        <FormError>{error}</FormError>
        <Field id="current" label="Current password" type="password" value={current} onChange={(e) => setCurrent(e.target.value)} required autoComplete="current-password" />
        <Field id="new" label="New password" type="password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={8} autoComplete="new-password" />
        <div className="pt-2">
          <SubmitButton busy={busy}>Update password</SubmitButton>
        </div>
      </form>
    </Shell>
  );
}
