import { describe, expect, it, beforeEach, afterEach, vi } from "vitest";
import { render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { server } from "../test/server";
import { AppRoutes } from "../App";
import { localToday, addDays, presetRange } from "./dashboard/RangePicker";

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

const TZ = "Pacific/Auckland";
const me = (role: "owner" | "staff") =>
  http.get("/api/auth/me", () =>
    HttpResponse.json({
      user: { id: "u1", email: "a@b.co" },
      business: { id: "b1", slug: "cafe", name: "Cafe", timezone: TZ },
      role,
      must_change_password: false,
    }),
  );

const kpis = {
  tickets: 40,
  served: 34,
  avg_wait_s: 750,
  p90_wait_s: 1200,
  no_show_rate: 0.25,
  cancel_rate: 0.1,
  mae_s: 125,
  within_range_pct: 75,
};

const dash = (over: Record<string, unknown> = {}) => ({
  from: "2026-11-22",
  to: "2026-11-22",
  timezone: TZ,
  kpis,
  services: [{ service_id: "s1", name: "Haircut", tickets: 30, served: 25, avg_wait_s: 600, avg_service_s: 1500 }],
  staff: [{ user_id: "u1", email: "ann@cafe.co", served: 21, avg_service_s: 900 }],
  queue_length: [],
  served_per_hour: Array(24).fill(0),
  accuracy: { points: [], mae_s: null, within_range_pct: null },
  ...over,
});

beforeEach(() => {
  vi.stubGlobal("WebSocket", class { close() {} });
});
afterEach(() => vi.unstubAllGlobals());

function tile(label: string) {
  const el = Array.from(document.querySelectorAll<HTMLElement>("[data-tile]")).find((t) => t.querySelector("dt")?.textContent === label);
  if (!el) throw new Error(`no tile ${label}`);
  return el;
}

describe("DashboardPage", () => {
  it("shows KPI tiles", async () => {
    server.use(me("owner"), http.get("/api/dashboard", () => HttpResponse.json(dash())));
    renderAt("/app/dashboard");
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    await waitFor(() => expect(tile("Tickets")).toHaveTextContent("40"));
    const expected: [string, string][] = [
      ["Tickets", "40"],
      ["Served", "34"],
      ["Average wait", "13 min"],
      ["90% waited less than", "20 min"],
      ["No-shows", "25%"],
      ["Cancelled", "10%"],
      ["Prediction error", "2 min"],
      ["Within predicted range", "75%"],
    ];
    for (const [l, v] of expected) expect(within(tile(l)).getByText(v)).toBeInTheDocument();
  });

  it("null values render a dash", async () => {
    const nulls = { tickets: 3, served: 0, avg_wait_s: null, p90_wait_s: null, no_show_rate: null, cancel_rate: null, mae_s: null, within_range_pct: null };
    server.use(me("owner"), http.get("/api/dashboard", () => HttpResponse.json(dash({ kpis: nulls }))));
    renderAt("/app/dashboard");
    await waitFor(() => expect(tile("Tickets")).toHaveTextContent("3"));
    for (const l of ["Average wait", "90% waited less than", "No-shows", "Cancelled", "Prediction error", "Within predicted range"]) {
      expect(within(tile(l)).getByText("—")).toBeInTheDocument();
    }
  });

  it("empty period", async () => {
    const empty = { ...kpis, tickets: 0, served: 0 };
    server.use(me("owner"), http.get("/api/dashboard", () => HttpResponse.json(dash({ kpis: empty, services: [], staff: [] }))));
    renderAt("/app/dashboard");
    expect(await screen.findByText("No tickets in this period yet.")).toBeInTheDocument();
    expect(screen.queryByText("By service")).not.toBeInTheDocument();
    expect(screen.queryByText("By staff member")).not.toBeInTheDocument();
  });

  it("preset changes the range", async () => {
    const urls: URL[] = [];
    server.use(
      me("owner"),
      http.get("/api/dashboard", ({ request }) => {
        urls.push(new URL(request.url));
        return HttpResponse.json(dash());
      }),
    );
    renderAt("/app/dashboard");
    const today = localToday(TZ);
    await screen.findByRole("button", { name: "Today", pressed: true });
    await userEvent.click(screen.getByRole("button", { name: "Last 7 days" }));
    expect(screen.getByRole("button", { name: "Last 7 days" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(urls.length).toBeGreaterThanOrEqual(2));
    const last = urls[urls.length - 1];
    const d = new Date(`${today}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() - 6);
    expect(last.searchParams.get("from")).toBe(d.toISOString().slice(0, 10));
    expect(last.searchParams.get("to")).toBe(today);
  });

  it("tables", async () => {
    server.use(me("owner"), http.get("/api/dashboard", () => HttpResponse.json(dash())));
    renderAt("/app/dashboard");
    const svc = await screen.findByRole("region", { name: "By service" });
    const row = within(svc).getByText("Haircut").closest("tr") as HTMLElement;
    for (const t of ["30", "25", "10 min", "25 min"]) expect(within(row).getByText(t)).toBeInTheDocument();
    const staff = screen.getByRole("region", { name: "By staff member" });
    const srow = within(staff).getByText("ann@cafe.co").closest("tr") as HTMLElement;
    expect(within(srow).getByText("21")).toBeInTheDocument();
  });

  it("staff cannot see the tab", async () => {
    server.use(
      me("staff"),
      http.get("/api/dashboard", () => HttpResponse.json({ detail: "owner_required" }, { status: 403 })),
      http.get("/api/queue", () => HttpResponse.json({}, { status: 500 })),
    );
    renderAt("/app/dashboard");
    expect(await screen.findByRole("alert")).toHaveTextContent("Only the business owner can view the dashboard.");
    expect(screen.queryByRole("link", { name: "Dashboard" })).not.toBeInTheDocument();
  });

  it("renders the three charts with captions", async () => {
    const perHour = Array(24).fill(0);
    perHour[9] = 2;
    perHour[11] = 1;
    server.use(
      me("owner"),
      http.get("/api/dashboard", () =>
        HttpResponse.json(
          dash({
            queue_length: [
              { time: "09:15", waiting: 1 },
              { time: "09:30", waiting: 2.0 },
              { time: "09:45", waiting: 0.5 },
            ],
            served_per_hour: perHour,
            accuracy: {
              points: [
                { predicted_s: 300, actual_s: 360, within: true },
                { predicted_s: 600, actual_s: 900, within: false },
              ],
              mae_s: 125,
              within_range_pct: 75,
            },
          }),
        ),
      ),
    );
    renderAt("/app/dashboard");
    for (const h of ["Queue length through the day", "Served per hour", "Predicted vs actual wait"]) {
      expect(await screen.findByRole("heading", { name: h })).toBeInTheDocument();
    }
    expect(screen.getByText("Busiest at 09:30 with 2 waiting")).toBeInTheDocument();
    expect(screen.getByText("3 served")).toBeInTheDocument();
    expect(screen.getByText("Average error 2 min · 75% within the predicted range")).toBeInTheDocument();
    expect(screen.queryByText("Not enough data yet.")).not.toBeInTheDocument();
    for (const h of ["Queue length through the day", "Served per hour", "Predicted vs actual wait"]) {
      expect(screen.getByRole("figure", { name: h })).toBeInTheDocument();
    }
    expect(screen.getByText(/Within predicted range$/, { selector: "li" })).toBeInTheDocument();
    expect(screen.getByText(/Outside predicted range$/, { selector: "li" })).toBeInTheDocument();
  });

  it("rounds the busiest caption to one decimal and shows a dash for a missing percentage", async () => {
    server.use(
      me("owner"),
      http.get("/api/dashboard", () =>
        HttpResponse.json(
          dash({
            queue_length: [{ time: "10:00", waiting: 1.26 }],
            accuracy: { points: [{ predicted_s: 300, actual_s: 360, within: true }], mae_s: 125, within_range_pct: null },
          }),
        ),
      ),
    );
    renderAt("/app/dashboard");
    expect(await screen.findByText("Busiest at 10:00 with 1.3 waiting")).toBeInTheDocument();
    expect(screen.getByText("Average error 2 min · — within the predicted range")).toBeInTheDocument();
  });

  it("charts show not enough data", async () => {
    server.use(me("owner"), http.get("/api/dashboard", () => HttpResponse.json(dash())));
    renderAt("/app/dashboard");
    await screen.findByRole("heading", { name: "Queue length through the day" });
    expect(screen.getAllByText("Not enough data yet.")).toHaveLength(3);
  });

  it("charts are hidden in the empty period", async () => {
    const empty = { ...kpis, tickets: 0, served: 0 };
    server.use(me("owner"), http.get("/api/dashboard", () => HttpResponse.json(dash({ kpis: empty }))));
    renderAt("/app/dashboard");
    await screen.findByText("No tickets in this period yet.");
    expect(screen.queryByRole("heading", { name: "Served per hour" })).not.toBeInTheDocument();
  });

  it("keeps the previous data while a new range loads", async () => {
    server.use(
      me("owner"),
      http.get("/api/dashboard", async ({ request }) => {
        const from = new URL(request.url).searchParams.get("from");
        const t = new URL(request.url).searchParams.get("to");
        if (from !== t) await new Promise((r) => setTimeout(r, 200));
        return HttpResponse.json(dash());
      }),
    );
    renderAt("/app/dashboard");
    await waitFor(() => expect(tile("Tickets")).toHaveTextContent("40"));
    await userEvent.click(screen.getByRole("button", { name: "Last 7 days" }));
    expect(screen.queryByRole("status", { name: "Loading" })).not.toBeInTheDocument();
    expect(tile("Tickets")).toHaveTextContent("40");
  });
});

describe("DashboardPage while a new range loads", () => {
  it("marks the previous numbers as updating until the new range arrives", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => (release = r));
    server.use(
      me("owner"),
      http.get("/api/dashboard", async ({ request }) => {
        const from = new URL(request.url).searchParams.get("from");
        const t = new URL(request.url).searchParams.get("to");
        if (from === t) return HttpResponse.json(dash());
        await gate;
        return HttpResponse.json(dash({ kpis: { ...kpis, tickets: 280 } }));
      }),
    );
    renderAt("/app/dashboard");
    await waitFor(() => expect(tile("Tickets")).toHaveTextContent("40"));
    const region = screen.getByRole("region", { name: "Dashboard results" });
    expect(region).toHaveAttribute("aria-busy", "false");
    expect(screen.queryByText("Updating…")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Last 7 days" }));
    const status = await screen.findByText("Updating…");
    expect(status).toHaveAttribute("role", "status");
    expect(status).toHaveAttribute("aria-live", "polite");
    expect(region).toHaveAttribute("aria-busy", "true");
    expect(region.className).toMatch(/opacity-/);
    expect(tile("Tickets")).toHaveTextContent("40");

    release();
    await waitFor(() => expect(tile("Tickets")).toHaveTextContent("280"));
    expect(screen.queryByText("Updating…")).not.toBeInTheDocument();
    expect(region).toHaveAttribute("aria-busy", "false");
    expect(region.className).not.toMatch(/opacity-/);
  });
});

describe("date helpers", () => {
  afterEach(() => vi.useRealTimers());

  it("addDays crosses month, year and leap-day boundaries", () => {
    expect(addDays("2028-03-01", -1)).toBe("2028-02-29");
    expect(addDays("2027-03-01", -1)).toBe("2027-02-28");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-01-01", -1)).toBe("2025-12-31");
  });

  it("presetRange spans the right days", () => {
    expect(presetRange("today", "2028-03-01")).toEqual(["2028-03-01", "2028-03-01"]);
    expect(presetRange("7d", "2028-03-03")).toEqual(["2028-02-26", "2028-03-03"]);
    expect(presetRange("30d", "2027-01-10")).toEqual(["2026-12-12", "2027-01-10"]);
  });

  it("localToday uses the given timezone", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-22T20:00:00Z"));
    expect(localToday("Pacific/Auckland")).toBe("2026-11-23");
    expect(localToday("America/Los_Angeles")).toBe("2026-11-22");
    expect(localToday("UTC")).toBe("2026-11-22");
  });
});
