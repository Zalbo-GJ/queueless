import { useEffect, useState } from "react";

const BACKOFF_MS = [1000, 2000, 5000, 10000];
const FINAL_CODES = [4404, 4401];

function wsUrl(path: string): string {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}${path}`;
}

/**
 * Subscribes to a snapshot WebSocket. Every `snapshot` message replaces `data`
 * (including the one the server sends on each (re)connect). Reconnects with
 * backoff 1s, 2s, 5s, then 10s; stops for good on close codes 4404 (not found) and 4401 (unauthenticated).
 */
export function useLiveSnapshot<T>(wsPath: string): {
  data: T | undefined;
  connected: boolean;
  closedCode: number | null;
} {
  const [data, setData] = useState<T | undefined>(undefined);
  const [connected, setConnected] = useState(false);
  const [closedCode, setClosedCode] = useState<number | null>(null);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let disposed = false;

    setData(undefined);
    setConnected(false);
    setClosedCode(null);

    const connect = () => {
      const ws = new WebSocket(wsUrl(wsPath));
      socket = ws;
      ws.onopen = () => {
        attempt = 0;
        setConnected(true);
      };
      ws.onmessage = (e: MessageEvent) => {
        try {
          const msg = JSON.parse(String(e.data)) as { type?: string; data?: T };
          if (msg.type === "snapshot") setData(msg.data);
        } catch {
          // ignore malformed frames
        }
      };
      ws.onclose = (e: CloseEvent) => {
        if (disposed || socket !== ws) return;
        setConnected(false);
        if (FINAL_CODES.includes(e.code)) {
          setClosedCode(e.code);
          return;
        }
        const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
        attempt += 1;
        timer = setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      socket?.close();
    };
  }, [wsPath]);

  return { data, connected, closedCode };
}
