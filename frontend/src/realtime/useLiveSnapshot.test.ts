import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { FakeSocket } from "../test/fakeSocket";
import { useLiveSnapshot } from "./useLiveSnapshot";

const snap = (n: number) => ({ type: "snapshot", event: "tick", data: { n } });

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.reset();
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useLiveSnapshot", () => {
  it("builds the URL from window.location and applies snapshots", () => {
    const { result } = renderHook(() => useLiveSnapshot<{ n: number }>("/ws/tickets/abc"));
    expect(FakeSocket.last().url).toBe(`ws://${window.location.host}/ws/tickets/abc`);
    expect(result.current.connected).toBe(false);
    act(() => FakeSocket.last().open());
    act(() => FakeSocket.last().send_(snap(1)));
    expect(result.current.connected).toBe(true);
    expect(result.current.data).toEqual({ n: 1 });
  });

  it("reconnects with backoff 1s, 2s, 5s, 10s and the new snapshot wins", () => {
    const { result } = renderHook(() => useLiveSnapshot<{ n: number }>("/ws/tickets/abc"));
    act(() => FakeSocket.last().open());
    act(() => FakeSocket.last().send_(snap(1)));
    act(() => FakeSocket.last().drop());
    expect(result.current.connected).toBe(false);
    expect(result.current.data).toEqual({ n: 1 });
    expect(FakeSocket.instances).toHaveLength(1);
    act(() => void vi.advanceTimersByTime(1000));
    expect(FakeSocket.instances).toHaveLength(2);
    act(() => FakeSocket.last().open());
    act(() => FakeSocket.last().send_(snap(2)));
    expect(result.current.connected).toBe(true);
    expect(result.current.data).toEqual({ n: 2 });

    // failed attempts back off; delays: (reset after connect) 1s, then 2s, 5s, 10s, 10s
    for (const [i, delay] of [1000, 2000, 5000, 10000, 10000].entries()) {
      act(() => FakeSocket.last().drop());
      const before = FakeSocket.instances.length;
      act(() => void vi.advanceTimersByTime(delay - 1));
      expect(FakeSocket.instances).toHaveLength(before);
      act(() => void vi.advanceTimersByTime(1));
      expect(FakeSocket.instances).toHaveLength(before + 1);
      expect(i).toBeGreaterThanOrEqual(0);
    }
  });

  it("stops reconnecting on close code 4404 and exposes closedCode", () => {
    const { result } = renderHook(() => useLiveSnapshot("/ws/tickets/nope"));
    act(() => FakeSocket.last().drop(4404));
    expect(result.current.closedCode).toBe(4404);
    act(() => void vi.advanceTimersByTime(60_000));
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("closes the socket and cancels timers on unmount", () => {
    const { unmount } = renderHook(() => useLiveSnapshot("/ws/tickets/abc"));
    const first = FakeSocket.last();
    act(() => first.drop());
    unmount();
    act(() => void vi.advanceTimersByTime(60_000));
    expect(FakeSocket.instances).toHaveLength(1);
    const { unmount: u2 } = renderHook(() => useLiveSnapshot("/ws/tickets/xyz"));
    const s = FakeSocket.last();
    u2();
    expect(s.closed).toBe(true);
  });
});
