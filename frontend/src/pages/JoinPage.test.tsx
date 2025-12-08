import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

const biz = {
  name: "Corner Cafe",
  is_open: true,
  services: [
    { id: "s1", name: "Haircut", waiting: 4, typical_wait: { position: 5, p10_min: 10, p50_min: 15, p90_min: 22 } },
    { id: "s2", name: "Beard trim", waiting: 0, typical_wait: null },
    { id: "s3", name: "Wash", waiting: 0, typical_wait: { position: 1, p10_min: 0, p50_min: 0, p90_min: 2 } },
  ],
};

describe("JoinPage", () => {
  beforeEach(() => {
    FakeSocket.reset();
    vi.stubGlobal("WebSocket", FakeSocket);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("lists services and joins, navigating to the ticket", async () => {
    let body: unknown;
    server.use(
      http.get("/api/public/businesses/cafe", () => HttpResponse.json(biz)),
      http.post("/api/public/businesses/cafe/tickets", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ token: "tok123", display_code: "A-001" }, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderAt("/b/cafe");
    expect(await screen.findByRole("heading", { name: "Corner Cafe" })).toBeInTheDocument();
    expect(screen.getByText("Open now")).toBeInTheDocument();
    expect(screen.getByText("No counter open")).toBeInTheDocument();
    expect(screen.getByText("10–22 min")).toBeInTheDocument();
    expect(screen.getByText("< 5 min")).toBeInTheDocument();
    await user.click(screen.getByLabelText(/haircut/i));
    await user.type(screen.getByLabelText(/your name/i), "Sam");
    await user.click(screen.getByRole("button", { name: /join the queue/i }));
    expect(await screen.findByText(/your ticket/i)).toBeInTheDocument();
    expect(body).toMatchObject({ service_id: "s1", customer_name: "Sam" });
  });

  it("limits the name to 60 characters like the backend", async () => {
    server.use(http.get("/api/public/businesses/cafe", () => HttpResponse.json(biz)));
    renderAt("/b/cafe");
    const input = await screen.findByLabelText(/your name/i);
    expect(input).toHaveAttribute("maxLength", "60");
  });

  it("shows closed message on 409 queue_closed", async () => {
    server.use(
      http.get("/api/public/businesses/cafe", () => HttpResponse.json(biz)),
      http.post("/api/public/businesses/cafe/tickets", () =>
        HttpResponse.json({ detail: "queue_closed" }, { status: 409 }),
      ),
    );
    const user = userEvent.setup();
    renderAt("/b/cafe");
    await user.click(await screen.findByLabelText(/haircut/i));
    await user.type(screen.getByLabelText(/your name/i), "Sam");
    await user.click(screen.getByRole("button", { name: /join the queue/i }));
    expect(await screen.findByText("This queue is closed right now")).toBeInTheDocument();
  });

  it("shows not-found on 404", async () => {
    server.use(
      http.get("/api/public/businesses/nope", () =>
        HttpResponse.json({ detail: "not_found" }, { status: 404 }),
      ),
    );
    renderAt("/b/nope");
    expect(await screen.findByText("We couldn't find this place")).toBeInTheDocument();
  });
});
