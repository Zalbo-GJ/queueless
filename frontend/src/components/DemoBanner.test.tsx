import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import DemoBanner from "./DemoBanner";

describe("DemoBanner", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-21T12:00:00Z"));
  });
  afterEach(() => vi.useRealTimers());

  it("shows the speed-up and a demo clock that runs 10x faster", () => {
    render(<DemoBanner clock={{ sim_now: "2026-11-20T10:00:00Z", scale: 10 }} />);
    expect(screen.getByText("Demo time runs 10× faster")).toBeInTheDocument();
    expect(screen.getByText("Demo clock 10:00")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(6000));
    expect(screen.getByText("Demo clock 10:01")).toBeInTheDocument();
  });

  it("counts down the minutes until the sandbox ends", () => {
    render(
      <DemoBanner clock={{ sim_now: "2026-11-20T10:00:00Z", scale: 10 }} expiresAt="2026-11-21T12:42:00Z" />,
    );
    expect(screen.getByText("Sandbox ends in 42 min")).toBeInTheDocument();
  });

  it("leaves out the countdown when there is no expiry", () => {
    render(<DemoBanner clock={{ sim_now: "2026-11-20T10:00:00Z", scale: 10 }} />);
    expect(screen.queryByText(/Sandbox ends in/)).not.toBeInTheDocument();
  });
});
