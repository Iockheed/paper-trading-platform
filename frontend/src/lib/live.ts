// Real-time updates over the backend WebSocket (/ws): simulation steps, status changes,
// order events and log entries. Query caches are refreshed in a throttled way so a fast
// replay cannot flood the local API.
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";
import type { LiveStep, LogEntry, SimStatus } from "./types";

export type ConnectionState = "connecting" | "open" | "closed";

interface LiveState {
  connection: ConnectionState;
  lastStep: LiveStep | null;
  logs: LogEntry[];
  logSeq: number;
}

let state: LiveState = { connection: "connecting", lastStep: null, logs: [], logSeq: 0 };
const listeners = new Set<() => void>();
const MAX_LIVE_LOGS = 300;

function setState(patch: Partial<LiveState>) {
  state = { ...state, ...patch };
  for (const listener of listeners) listener();
}

export function useLive(): LiveState {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    () => state,
    () => state,
  );
}

// Query keys refreshed after a simulation step (only active queries refetch).
const STEP_KEYS = ["overview", "equity", "positions", "orders", "transactions", "trades", "signals", "candles", "indicators", "markers", "strategy-performance", "market-status"];

function createThrottle(client: QueryClient, intervalMs: number) {
  let pending = new Set<string>();
  let timer: number | null = null;
  return (keys: string[]) => {
    for (const key of keys) pending.add(key);
    if (timer !== null) return;
    timer = window.setTimeout(() => {
      const batch = pending;
      pending = new Set();
      timer = null;
      for (const key of batch) void client.invalidateQueries({ queryKey: [key] });
    }, intervalMs);
  };
}

export function useLiveConnection() {
  const client = useQueryClient();

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry = 0;
    let closed = false;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    const refresh = createThrottle(client, 900);

    const connect = () => {
      const scheme = window.location.protocol === "https:" ? "wss" : "ws";
      setState({ connection: "connecting" });
      socket = new WebSocket(`${scheme}://${window.location.host}/ws`);

      socket.onopen = () => {
        retry = 0;
        setState({ connection: "open" });
        refresh(["status", ...STEP_KEYS]);
        pingTimer = window.setInterval(() => socket?.readyState === WebSocket.OPEN && socket.send("ping"), 25_000);
      };

      socket.onmessage = (event) => {
        let message: { type: string; data: unknown };
        try {
          message = JSON.parse(String(event.data));
        } catch {
          return;
        }
        switch (message.type) {
          case "step": {
            const step = message.data as LiveStep;
            setState({ lastStep: step });
            const changed = step.changes.orders + step.changes.fills + step.changes.trades + step.changes.signals > 0;
            refresh(changed ? ["status", ...STEP_KEYS] : ["status", "overview", "equity", "positions", "candles", "indicators", "market-status"]);
            break;
          }
          case "status":
            client.setQueryData(["status"], message.data as SimStatus);
            refresh(["overview", "market-status"]);
            break;
          case "orders":
            refresh(["orders", "overview", "positions", "transactions"]);
            break;
          case "reset":
            setState({ lastStep: null });
            void client.invalidateQueries();
            break;
          case "log": {
            const entry = message.data as LogEntry;
            const logs = [entry, ...state.logs].slice(0, MAX_LIVE_LOGS);
            setState({ logs, logSeq: state.logSeq + 1 });
            break;
          }
          default:
            break;
        }
      };

      socket.onclose = () => {
        if (pingTimer !== null) window.clearInterval(pingTimer);
        pingTimer = null;
        setState({ connection: "closed" });
        if (closed) return;
        const delay = Math.min(10_000, 500 * 2 ** retry);
        retry += 1;
        reconnectTimer = window.setTimeout(connect, delay);
      };

      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (pingTimer !== null) window.clearInterval(pingTimer);
      socket?.close();
    };
  }, [client]);
}

export function clearLiveLogs() {
  setState({ logs: [], logSeq: state.logSeq + 1 });
}
