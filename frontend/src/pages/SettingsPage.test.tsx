import { describe, expect, it, beforeEach, afterEach, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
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

const me = (role: "owner" | "staff") =>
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
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => vi.unstubAllGlobals());

describe("SettingsPage", () => {
  it("adds a service and lists it", async () => {
    let services = [
      { id: "s1", name: "Haircut", prefix: "H", default_duration_s: 600, is_active: true },
    ];
    let posted: unknown;
    server.use(
      me("owner"),
      http.get("/api/business", () =>
        HttpResponse.json({
          id: "b1",
          slug: "cafe",
          name: "Cafe",
          timezone: "UTC",
          opening_hours: { mon: [["09:00", "17:00"]] },
          settings: { grace_period_s: 120, skip_places: 3 },
          queue_is_open: true,
        }),
      ),
      http.get("/api/business/services", () => HttpResponse.json(services)),
      http.get("/api/business/counters", () => HttpResponse.json([])),
      http.get("/api/business/staff", () => HttpResponse.json([])),
      http.post("/api/business/services", async ({ request }) => {
        posted = await request.json();
        const b = posted as { name: string; prefix: string; default_duration_s: number };
        services = [...services, { id: "s2", is_active: true, ...b }];
        return HttpResponse.json(services[1], { status: 201 });
      }),
    );
    renderAt("/app/settings");
    expect((await screen.findAllByText("Haircut")).length).toBeGreaterThan(0);
    const form = screen.getByRole("form", { name: "Add service" });
    await userEvent.type(within(form).getByLabelText("Name"), "Beard trim");
    await userEvent.type(within(form).getByLabelText("Prefix"), "B");
    await userEvent.clear(within(form).getByLabelText("Minutes per customer"));
    await userEvent.type(within(form).getByLabelText("Minutes per customer"), "8");
    await userEvent.click(within(form).getByRole("button", { name: "Add service" }));
    expect((await screen.findAllByText("Beard trim")).length).toBeGreaterThan(0);
    expect(posted).toEqual({ name: "Beard trim", prefix: "B", default_duration_s: 480 });
  });

  it("shows today's queue state on load and after toggling", async () => {
    server.use(
      me("owner"),
      http.get("/api/business", () =>
        HttpResponse.json({
          id: "b1",
          slug: "cafe",
          name: "Cafe",
          timezone: "UTC",
          opening_hours: {},
          settings: {},
          queue_is_open: false,
        }),
      ),
      http.get("/api/business/services", () => HttpResponse.json([])),
      http.get("/api/business/counters", () => HttpResponse.json([])),
      http.get("/api/business/staff", () => HttpResponse.json([])),
      http.post("/api/business/queue/open", () => HttpResponse.json({ date: "2026-11-23", is_open: true })),
    );
    renderAt("/app/settings");
    expect(await screen.findByText("Queue is closed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open queue" }));
    expect(await screen.findByText("Queue is open")).toBeInTheDocument();
  });

  it("staff role is redirected away from /app/settings to /app/console", async () => {
    server.use(
      me("staff"),
      http.get("/api/public/businesses/cafe", () => HttpResponse.json({ name: "Cafe", is_open: true, services: [] })),
    );
    renderAt("/app/settings");
    expect(await screen.findByRole("heading", { name: "Console" })).toBeInTheDocument();
  });

  it("saves still-coming thresholds", async () => {
    let patched: { settings: Record<string, number> } | undefined;
    server.use(
      me("owner"),
      http.get("/api/business", () =>
        HttpResponse.json({ id: "b1", slug: "cafe", name: "Cafe", timezone: "UTC", opening_hours: {}, settings: {}, queue_is_open: true }),
      ),
      http.get("/api/business/services", () => HttpResponse.json([])),
      http.get("/api/business/counters", () => HttpResponse.json([])),
      http.get("/api/business/staff", () => HttpResponse.json([])),
      http.patch("/api/business", async ({ request }) => {
        patched = (await request.json()) as { settings: Record<string, number> };
        return HttpResponse.json({});
      }),
    );
    renderAt("/app/settings");
    const unseen = await screen.findByLabelText("Ask if not seen for (minutes)");
    expect(unseen).toHaveValue(30);
    expect(screen.getByLabelText("Still-coming check at position")).toHaveValue(2);
    expect(screen.getByLabelText("Reply time (minutes)")).toHaveValue(5);
    expect(screen.getByLabelText("Leave-home buffer (minutes)")).toHaveValue(5);
    await userEvent.click(screen.getByRole("button", { name: "Save business" }));
    await screen.findByText("Saved");
    expect(patched?.settings).toMatchObject({
      grace_period_s: 180,
      still_coming_position: 2,
      still_coming_unseen_s: 1800,
      still_coming_reply_s: 300,
      leave_buffer_min: 5,
    });
    await userEvent.clear(unseen);
    await userEvent.type(unseen, "45");
    await userEvent.click(screen.getByRole("button", { name: "Save business" }));
    await vi.waitFor(() => expect(patched?.settings.still_coming_unseen_s).toBe(2700));
  });

  it("close and cancel reports count", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    server.use(
      me("owner"),
      http.get("/api/business", () =>
        HttpResponse.json({ id: "b1", slug: "cafe", name: "Cafe", timezone: "UTC", opening_hours: {}, settings: {}, queue_is_open: true }),
      ),
      http.get("/api/business/services", () => HttpResponse.json([])),
      http.get("/api/business/counters", () => HttpResponse.json([])),
      http.get("/api/business/staff", () => HttpResponse.json([])),
      http.post("/api/business/queue/close-and-cancel", () => HttpResponse.json({ is_open: false, cancelled: 4 })),
    );
    renderAt("/app/settings");
    await userEvent.click(await screen.findByRole("button", { name: "Close and cancel remaining" }));
    expect(window.confirm).toHaveBeenCalledWith("Close the queue and cancel everyone still waiting? They'll be notified.");
    expect(await screen.findByText("Queue is closed")).toBeInTheDocument();
    expect(screen.getByText("Cancelled 4 tickets")).toBeInTheDocument();
  });
});
