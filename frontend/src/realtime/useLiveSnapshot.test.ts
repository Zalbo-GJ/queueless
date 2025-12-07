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
});
