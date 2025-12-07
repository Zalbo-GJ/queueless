import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { server } from "../test/server";
import { AppRoutes } from "../App";
import { FakeSocket } from "../test/fakeSocket";

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const meBody = {
  user: { id: "u1", email: "a@b.co" },
  business: { id: "b1", slug: "cafe", name: "Cafe", timezone: "UTC" },
  role: "owner",
  must_change_password: false,
};

describe("auth pages", () => {
  it("signup submits and navigates to /app/settings", async () => {
    let body: unknown;
    server.use(
      http.post("/api/auth/signup", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(
          { user: meBody.user, business: meBody.business },
          { status: 201 },
        );
      }),
      http.get("/api/auth/me", () => HttpResponse.json(meBody)),
      http.get("/api/business", () =>
        HttpResponse.json({ ...meBody.business, opening_hours: {}, settings: {}, queue_is_open: true }),
      ),
      http.get("/api/business/services", () => HttpResponse.json([])),
      http.get("/api/business/counters", () => HttpResponse.json([])),
      http.get("/api/business/staff", () => HttpResponse.json([])),
    );
    const user = userEvent.setup();
    renderAt("/signup");
    await user.type(screen.getByLabelText(/business name/i), "Cafe");
    await user.type(screen.getByLabelText(/email/i), "a@b.co");
    await user.type(screen.getByLabelText(/password/i), "password123");
    await user.click(screen.getByRole("button", { name: /create account/i }));
    expect(
      await screen.findByRole("heading", { name: /settings/i }),
    ).toBeInTheDocument();
    expect(body).toMatchObject({
      email: "a@b.co",
      password: "password123",
      business_name: "Cafe",
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    });
  });

  it('login shows "Wrong email or password" on 401', async () => {
    server.use(
      http.post("/api/auth/login", () =>
        HttpResponse.json({ detail: "invalid_credentials" }, { status: 401 }),
      ),
      http.get("/api/auth/me", () =>
        HttpResponse.json({ detail: "not_authenticated" }, { status: 401 }),
      ),
    );
    const user = userEvent.setup();
    renderAt("/login");
    await user.type(screen.getByLabelText(/email/i), "a@b.co");
    await user.type(screen.getByLabelText(/password/i), "nopenope1");
    await user.click(screen.getByRole("button", { name: /log in/i }));
    expect(await screen.findByText("Wrong email or password")).toBeInTheDocument();
  });

  it("app route redirects to /change-password when must_change_password", async () => {
    server.use(
      http.get("/api/auth/me", () =>
        HttpResponse.json({ ...meBody, role: "staff", must_change_password: true }),
      ),
    );
    renderAt("/app/console");
    expect(
      await screen.findByRole("heading", { name: /change your password/i }),
    ).toBeInTheDocument();
  });

  it("app route redirects to /login when logged out", async () => {
    server.use(
      http.get("/api/auth/me", () =>
        HttpResponse.json({ detail: "not_authenticated" }, { status: 401 }),
      ),
    );
    renderAt("/app/console");
    expect(await screen.findByRole("heading", { name: /log in/i })).toBeInTheDocument();
  });

  it("hides Try the demo unless the server enables it", async () => {
    server.use(http.get("/api/auth/me", () => HttpResponse.json({ detail: "not_authenticated" }, { status: 401 })));
    renderAt("/login");
    expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try the demo" })).not.toBeInTheDocument();
  });

  it("Try the demo signs in and opens the console", async () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    let signedIn = false;
    server.use(
      http.get("/api/auth/demo", () => HttpResponse.json({ enabled: true })),
      http.post("/api/auth/demo", () => {
        signedIn = true;
        return HttpResponse.json({ user: meBody.user, business: meBody.business }, { status: 201 });
      }),
      http.get("/api/auth/me", () =>
        signedIn ? HttpResponse.json(meBody) : HttpResponse.json({ detail: "not_authenticated" }, { status: 401 }),
      ),
      http.get("/api/public/businesses/cafe", () => HttpResponse.json({ name: "Cafe", is_open: true, services: [] })),
    );
    const user = userEvent.setup();
    renderAt("/signup");
    await user.click(await screen.findByRole("button", { name: "Try the demo" }));
    expect(await screen.findByRole("heading", { name: "Console" })).toBeInTheDocument();
    expect(signedIn).toBe(true);
    vi.unstubAllGlobals();
  });

  it("logging out and back in reaches the console", async () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    let signedIn = true;
    server.use(
      http.get("/api/auth/me", () =>
        signedIn ? HttpResponse.json(meBody) : HttpResponse.json({ detail: "not_authenticated" }, { status: 401 }),
      ),
      http.post("/api/auth/logout", () => {
        signedIn = false;
        return HttpResponse.json({ ok: true });
      }),
      http.post("/api/auth/login", () => {
        signedIn = true;
        return HttpResponse.json({ user: meBody.user, must_change_password: false });
      }),
      http.get("/api/public/businesses/cafe", () => HttpResponse.json({ name: "Cafe", is_open: true, services: [] })),
    );
    const user = userEvent.setup();
    renderAt("/app/console");
    await user.click(await screen.findByRole("button", { name: "Log out" }));
    await user.type(await screen.findByLabelText(/email/i), "a@b.co");
    await user.type(screen.getByLabelText(/password/i), "password123");
    await user.click(screen.getByRole("button", { name: /log in/i }));
    expect(await screen.findByRole("heading", { name: "Console" })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
