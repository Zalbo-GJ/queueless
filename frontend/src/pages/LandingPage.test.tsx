import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { server } from "../test/server";
import { FakeSocket } from "../test/fakeSocket";
import { AppRoutes } from "../App";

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

const me = {
  user: { id: "u1", email: "demo@demo.queueless.invalid" },
  business: { id: "b1", slug: "demo", name: "Demo City Service Center", timezone: "UTC" },
  role: "owner",
  must_change_password: false,
};

describe("LandingPage", () => {
  it("shows the pitch and links to sign up and log in", async () => {
    renderAt("/");
    expect(
      await screen.findByRole("heading", { name: "Know when to leave home, not just where you are in line." }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "QueueLess runs a live queue for walk-in services: customers join from their phone, watch a predicted wait range, and get told when to set off.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/signup");
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
  });

  it("hides Open live demo unless the server enables it", async () => {
    renderAt("/");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("button", { name: "Open live demo" })).not.toBeInTheDocument();
  });

  it("Open live demo starts a sandbox and opens the console", async () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    let signedIn = false;
    server.use(
      http.get("/api/auth/demo", () => HttpResponse.json({ enabled: true })),
      http.post("/api/auth/demo", () => {
        signedIn = true;
        return HttpResponse.json({ user: me.user, business: me.business }, { status: 201 });
      }),
      http.get("/api/auth/me", () =>
        signedIn ? HttpResponse.json(me) : HttpResponse.json({ detail: "not_authenticated" }, { status: 401 }),
      ),
      http.get("/api/public/businesses/demo", () => HttpResponse.json({ name: "Demo", is_open: true, services: [] })),
    );
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Open live demo" }));
    expect(await screen.findByRole("heading", { name: "Console" })).toBeInTheDocument();
    expect(signedIn).toBe(true);
    vi.unstubAllGlobals();
  });
});
