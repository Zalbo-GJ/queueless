import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { server } from "../test/server";
import { FakeSocket } from "../test/fakeSocket";
import { AppRoutes } from "../App";
import type { TicketView } from "../api/types";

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

const view = (o: Partial<TicketView> = {}): TicketView => ({
  display_code: "A-042",
  service_name: "Haircut",
  status: "waiting",
  position: 3,
  eta: { position: 3, p10_min: 12, p50_min: 16, p90_min: 20 },
  counter_name: null,
  queue_open: true,
  notifications: [],
  travel_time_min: null,
  leave_at: null,
  still_coming_pending: false,
  ...o,
});

const push = (v: TicketView) =>
  act(() => {
    FakeSocket.last().open();
    FakeSocket.last().send_({ type: "snapshot", event: "tick", data: v });
  });

beforeEach(() => {
  FakeSocket.reset();
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("TicketPage", () => {
  it("shows position, code, ETA and live indicator when waiting", async () => {
    renderAt("/t/tok");
    expect(FakeSocket.last().url).toMatch(/\/ws\/tickets\/tok$/);
    push(view());
    expect(await screen.findByText("A-042")).toBeInTheDocument();
    expect(screen.getByText("You're #3 in line")).toBeInTheDocument();
    expect(screen.getByText("12–20 min")).toBeInTheDocument();
    expect(screen.getByText("live")).toBeInTheDocument();
  });

  it("shows the counter when called", async () => {
    renderAt("/t/tok");
    push(view({ status: "called", counter_name: "Counter 2", position: null, eta: null }));
    expect(await screen.findByText("It's your turn — go to Counter 2")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel/i })).toBeInTheDocument();
  });

  it("shows closed-queue note and hides cancel when serving", async () => {
    renderAt("/t/tok");
    push(view({ queue_open: false }));
    expect(
      await screen.findByText("The queue is closed for new arrivals — you'll still be served."),
    ).toBeInTheDocument();
    push(view({ status: "serving", counter_name: "Counter 1", position: null, eta: null }));
    expect(await screen.findByText(/being served/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
  });

  it("shows reconnecting when the socket drops", async () => {
    renderAt("/t/tok");
    push(view());
    act(() => FakeSocket.last().drop());
    expect(await screen.findByText("reconnecting…")).toBeInTheDocument();
  });

  it("shows not-found when the server closes with 4404", async () => {
    renderAt("/t/nope");
    act(() => FakeSocket.last().drop(4404));
    expect(await screen.findByText("We couldn't find this ticket")).toBeInTheDocument();
  });

  it("cancels after confirm and renders the returned view", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    server.use(
      http.post("/api/public/tickets/tok/cancel", () =>
        HttpResponse.json(view({ status: "cancelled", position: null, eta: null })),
      ),
    );
    const user = userEvent.setup();
    renderAt("/t/tok");
    push(view());
    await user.click(await screen.findByRole("button", { name: /cancel/i }));
    expect(await screen.findByText(/you left the queue/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
  });

  it("shows leave-by time after saving travel time", async () => {
    const leaveAt = new Date(Date.now() + 3600_000);
    let body: unknown;
    server.use(
      http.post("/api/public/tickets/tok/travel", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(view({ travel_time_min: 20, leave_at: leaveAt.toISOString() }));
      }),
    );
    const user = userEvent.setup();
    renderAt("/t/tok");
    push(view());
    await user.type(await screen.findByLabelText("How long does it take you to get here? (minutes)"), "20");
    await user.click(screen.getByRole("button", { name: "Save" }));
    const hhmm = `${String(leaveAt.getHours()).padStart(2, "0")}:${String(leaveAt.getMinutes()).padStart(2, "0")}`;
    expect(await screen.findByText(`Leave by ${hhmm}`)).toBeInTheDocument();
    expect(body).toEqual({ travel_time_min: 20 });
  });

  it("shows Leave now when leave_at is past", async () => {
    renderAt("/t/tok");
    push(view({ travel_time_min: 20, leave_at: new Date(Date.now() - 60_000).toISOString() }));
    expect(await screen.findByText("Leave now")).toBeInTheDocument();
    expect(screen.queryByText(/Leave by/)).not.toBeInTheDocument();
  });

  it("confirms still coming", async () => {
    server.use(
      http.post("/api/public/tickets/tok/still-coming", () => HttpResponse.json(view({ still_coming_pending: false }))),
    );
    const user = userEvent.setup();
    renderAt("/t/tok");
    push(view({ still_coming_pending: true }));
    expect(await screen.findByText("Are you still coming?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Yes, I'm coming" }));
    expect(await screen.findByText("You're #3 in line")).toBeInTheDocument();
    push(view({ still_coming_pending: false }));
    expect(screen.queryByText("Are you still coming?")).not.toBeInTheDocument();
  });

  it("renders the updates feed", async () => {
    renderAt("/t/tok");
    push(
      view({
        notifications: [
          { kind: "almost", text: "You're #2 in line at Salon — get ready.", at: "2026-11-21T10:05:00Z" },
          { kind: "joined", text: "You're in line for Haircut — ticket A-042.", at: "2026-11-21T10:00:00Z" },
        ],
      }),
    );
    expect(await screen.findByRole("heading", { name: "Updates" })).toBeInTheDocument();
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("get ready");
    expect(items[1]).toHaveTextContent("ticket A-042");
  });

  it("hides the updates feed when empty", async () => {
    renderAt("/t/tok");
    push(view());
    await screen.findByText("A-042");
    expect(screen.queryByRole("heading", { name: "Updates" })).not.toBeInTheDocument();
  });

  it("hides push prompt when key is null", async () => {
    vi.stubGlobal("PushManager", class {});
    renderAt("/t/tok");
    push(view());
    await screen.findByText("A-042");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(screen.queryByRole("button", { name: "Turn on notifications" })).not.toBeInTheDocument();
  });

  it("offers push when a key exists and subscribes", async () => {
    vi.stubGlobal("PushManager", class {});
    vi.stubGlobal("Notification", { permission: "default", requestPermission: vi.fn().mockResolvedValue("granted") });
    const subscribe = vi.fn().mockResolvedValue({
      toJSON: () => ({ endpoint: "https://push/x", keys: { p256dh: "p", auth: "a" } }),
    });
    vi.stubGlobal("navigator", {
      ...navigator,
      serviceWorker: { register: vi.fn().mockResolvedValue({ pushManager: { subscribe } }), ready: Promise.resolve({ pushManager: { subscribe } }) },
    });
    let body: unknown;
    server.use(
      http.get("/api/public/push/key", () => HttpResponse.json({ public_key: "AQAB" })),
      http.post("/api/public/tickets/tok/push-subscriptions", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ok: true }, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderAt("/t/tok");
    push(view());
    await user.click(await screen.findByRole("button", { name: "Turn on notifications" }));
    expect(await screen.findByText("Notifications are on")).toBeInTheDocument();
    expect(body).toEqual({ endpoint: "https://push/x", keys: { p256dh: "p", auth: "a" } });
    expect(subscribe).toHaveBeenCalledWith(expect.objectContaining({ userVisibleOnly: true }));
  });
});

describe("TicketPage in a demo sandbox", () => {
  it("shows the demo banner", async () => {
    renderAt("/t/tok");
    push(view({ demo: { sim_now: "2026-11-20T10:00:00Z", scale: 10 } }));
    expect(await screen.findByText("Demo time runs 10× faster")).toBeInTheDocument();
    expect(screen.getByText("Demo clock 10:00")).toBeInTheDocument();
  });

  it("judges Leave by against demo time, not the phone's clock", async () => {
    // demo time is a day behind real time: 10:30 demo is still ahead of 10:00 demo
    renderAt("/t/tok");
    push(
      view({
        travel_time_min: 20,
        leave_at: "2026-11-20T10:30:00Z",
        demo: { sim_now: "2026-11-20T10:00:00Z", scale: 10 },
      }),
    );
    expect(await screen.findByText("Leave by 10:30")).toBeInTheDocument();
    expect(screen.queryByText("Leave now")).not.toBeInTheDocument();
  });

  it("shows no banner for a normal business", async () => {
    renderAt("/t/tok");
    push(view());
    await screen.findByText("A-042");
    expect(screen.queryByText("Demo time runs 10× faster")).not.toBeInTheDocument();
  });
});
