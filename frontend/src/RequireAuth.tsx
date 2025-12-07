import { Navigate, Outlet } from "react-router-dom";
import { useMe } from "./api/client";

/** Guards /app/*: 401 -> /login, must_change_password -> /change-password. */
export default function RequireAuth() {
  const me = useMe();
  if (me.isLoading) return <p className="p-6 text-muted">Loading...</p>;
  if (me.isError) return <p role="alert" className="p-6 text-red-800">Could not load your session.</p>;
  if (!me.data) return <Navigate to="/login" replace />;
  if (me.data.must_change_password) return <Navigate to="/change-password" replace />;
  return <Outlet />;
}
