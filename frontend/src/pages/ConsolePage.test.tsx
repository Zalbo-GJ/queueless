import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { server } from "../test/server";
import { FakeSocket } from "../test/fakeSocket";
import { AppRoutes } from "../App";
import type { CounterRow, StaffSnapshot, TicketRow } from "../api/types";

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

const ticket = (o: Partial<TicketRow> = {}): TicketRow => ({
  id: "t1",
  display_code: "A-001",
  service_id: "s1",
  customer_name: "Dana",
  status: "called",
  position: null,
  eta: null,
  joined_at: "2026-11-21T09:00:00Z",
  skip_count: 0,
  called_at: null,
  ...o,
});

const counter = (o: Partial<CounterRow> = {}): CounterRow => ({
  id: "c1",
  name: "Counter 1",
  status: "open",
  service_ids: ["s1"],
  current: null,
  ...o,
});

const snap = (counters: CounterRow[], waiting: TicketRow[] = []): StaffSnapshot => ({
  queue_id: "q1",
  is_open: true,
  counters,
  waiting,
  generated_at: "2026-11-21T09:00:00Z",
  grace_period_s: 180,
});

const push = (s: StaffSnapshot) =>
  act(() => {
    FakeSocket.last().open();
    FakeSocket.last().send_({ type: "snapshot", event: "tick", data: s });
  });

const me = (role: "owner" | "staff" = "staff") =>
  http.get("/api/auth/me", () =>
    HttpResponse.json({
      user: { id: "u1", email: "a@b.co" },
      business: { id: "b1", slug: "cafe", name: "Cafe", timezone: "UTC" },
      role,
      must_change_password: false,
    }),
  );

beforeEach(() => {
  FakeSocket.reset();
  localStorage.clear();
  vi.stubGlobal("WebSocket", FakeSocket);
  server.use(
    me(),
    http.get("/api/public/businesses/cafe", () =>
      HttpResponse.json({ name: "Cafe", is_open: true, services: [{ id: "s1", name: "Haircut", waiting: 0, typical_wait: null }] }),
    ),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("ConsolePage", () => {
  it("shows only Call next when counter idle", async () => {
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter()]));
    expect(await screen.findByRole("button", { name: "Call next" })).toBeEnabled();
    for (const n of ["Start", "Recall", "Skip", "No-show", "Finish"]) {
      expect(screen.queryByRole("button", { name: n })).not.toBeInTheDocument();
    }
  });

  it("shows Start/Recall/Skip/No-show when called", async () => {
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter({ current: ticket() })]));
    for (const n of ["Start", "Recall", "Skip", "No-show"]) {
      expect(await screen.findByRole("button", { name: n })).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: "Call next" })).not.toBeInTheDocument();
    expect(screen.getByText("A-001")).toBeInTheDocument();
  });

  it("shows Finish when serving and applies the returned snapshot", async () => {
    server.use(
      http.post("/api/console/counters/c1/finish", () => HttpResponse.json(snap([counter()]))),
    );
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter({ current: ticket({ status: "serving" }) })]));
    await userEvent.click(await screen.findByRole("button", { name: "Finish" }));
    expect(await screen.findByRole("button", { name: "Call next" })).toBeInTheDocument();
  });

  it("409 counter_busy shows friendly toast", async () => {
    server.use(
      http.post("/api/console/counters/c1/call-next", () =>
        HttpResponse.json({ detail: "counter_busy" }, { status: 409 }),
      ),
    );
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter()]));
    await userEvent.click(await screen.findByRole("button", { name: "Call next" }));
    expect(await screen.findByRole("status")).toHaveTextContent("This counter already has a customer");
  });

  it("lists the waiting queue and remembers the chosen counter", async () => {
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(
      snap(
        [counter(), counter({ id: "c2", name: "Counter 2" })],
        [
          ticket({
            id: "t9",
            display_code: "B-007",
            customer_name: "Eli",
            status: "waiting",
            position: 1,
            eta: { position: 1, p10_min: 2, p50_min: 3, p90_min: 4 },
          }),
        ],
      ),
    );
    expect(await screen.findByText("B-007")).toBeInTheDocument();
    expect(screen.getByText("Eli")).toBeInTheDocument();
    expect(await screen.findByText("Haircut")).toBeInTheDocument();
    expect(screen.getByText("< 5 min")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Counter"), "c2");
    expect(localStorage.getItem("ql.console.counter")).toBe("c2");
  });

  it("redirects to login when the socket closes with 4401", async () => {
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    act(() => FakeSocket.last().drop(4401));
    expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
  });

  it("shows grace countdown", async () => {
    const now = new Date("2026-11-21T09:10:00Z");
    vi.useFakeTimers({ shouldAdvanceTime: true, now });
    try {
      renderAt("/app/console");
      await screen.findByRole("heading", { name: "Console" });
      push(snap([counter({ current: ticket({ called_at: "2026-11-21T09:09:00Z" }) })]));
      expect(await screen.findByText("Auto no-show in 2:00")).toBeInTheDocument();
      act(() => {
        vi.advanceTimersByTime(1000);
      });
      expect(screen.getByText("Auto no-show in 1:59")).toBeInTheDocument();
      act(() => {
        vi.advanceTimersByTime(130_000);
      });
      expect(screen.getByText("Removing…")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("ConsolePage in a demo sandbox", () => {
  const state = (o: Record<string, unknown> = {}) => ({
    sim_now: "2026-11-20T10:00:00Z",
    scale: 10,
    running: false,
    taken_over: [] as string[],
    expires_at: "2099-01-01T00:00:00Z",
    counters: [
      { id: "c1", name: "Counter 1" },
      { id: "c2", name: "Counter 2" },
    ],
    ...o,
  });

  it("shows the banner and runs, then pauses, the simulation", async () => {
    let posted: unknown;
    server.use(
      http.get("/api/demo/state", () => HttpResponse.json(state())),
      http.post("/api/demo/simulation", async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(state({ running: true }));
      }),
    );
    renderAt("/app/console");
    expect(await screen.findByText("Demo time runs 10× faster")).toBeInTheDocument();
    push(snap([counter()]));
    await userEvent.click(await screen.findByRole("button", { name: "Run a busy day" }));
    expect(posted).toEqual({ running: true });
    expect(await screen.findByRole("button", { name: "Pause simulation" })).toBeInTheDocument();
  });

  it("marks a simulator-driven counter Simulated and hides its buttons", async () => {
    server.use(http.get("/api/demo/state", () => HttpResponse.json(state({ running: true }))));
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter()]));
    expect(await screen.findByText("Simulated")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Call next" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause counter" })).not.toBeInTheDocument();
  });

  it("taking over a counter brings back its buttons and offers Hand back", async () => {
    let url = "";
    server.use(
      http.get("/api/demo/state", () => HttpResponse.json(state({ running: true }))),
      http.post("/api/demo/counters/c1/takeover", ({ request }) => {
        url = new URL(request.url).pathname;
        return HttpResponse.json(state({ running: true, taken_over: ["c1"] }));
      }),
    );
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter()]));
    await userEvent.click(await screen.findByRole("button", { name: "Take over Counter 1" }));
    expect(url).toBe("/api/demo/counters/c1/takeover");
    expect(await screen.findByRole("button", { name: "Hand back" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Call next" })).toBeInTheDocument();
    expect(screen.queryByText("Simulated")).not.toBeInTheDocument();
  });

  it("shows no demo controls for a normal business", async () => {
    renderAt("/app/console");
    await screen.findByRole("heading", { name: "Console" });
    push(snap([counter()]));
    await screen.findByRole("button", { name: "Call next" });
    expect(screen.queryByRole("button", { name: "Run a busy day" })).not.toBeInTheDocument();
    expect(screen.queryByText("Demo time runs 10× faster")).not.toBeInTheDocument();
  });
});
