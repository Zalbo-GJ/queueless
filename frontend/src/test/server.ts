import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

// The login and signup pages ask whether the demo is on; it is off unless a test says so.
export const server = setupServer(
  http.get("/api/auth/demo", () => HttpResponse.json({ enabled: false })),
  // Push is off unless a test says so.
  http.get("/api/public/push/key", () => HttpResponse.json({ public_key: null })),
  // Not a sandbox unless a test says so.
  http.get("/api/demo/state", () => HttpResponse.json({ detail: "not_found" }, { status: 404 })),
);
