import { useEffect, useRef, useState, type ReactNode } from "react";
import { simTime } from "../lib/format";
import { useLive } from "../lib/live";
import { useEmergencyStop, useMeta, useSimulationAction, useStatus } from "../lib/queries";
import { Link, usePath } from "../lib/router";
import type { SimStatusValue } from "../lib/types";
import { Button, ConfirmDialog, Dot, ErrorBox, Field, Input, Modal, cx, type Tone } from "./ui";

export const NAV = [
  { to: "/", label: "Overview" },
  { to: "/terminal", label: "Trade" },
  { to: "/strategies", label: "Strategies" },
  { to: "/backtesting", label: "Backtest" },
  { to: "/history", label: "History" },
  { to: "/logs", label: "Logs" },
  { to: "/settings", label: "Settings" },
] as const;

const STATUS_TONE: Record<SimStatusValue, Tone> = {
  running: "up",
  paused: "neutral",
  idle: "muted",
  halted: "down",
  completed: "muted",
};

function SimulationControls() {
  const { data: status } = useStatus();
  const action = useSimulationAction();
  const emergency = useEmergencyStop();
  const [confirmStop, setConfirmStop] = useState(false);
  const [reason, setReason] = useState("");
  const live = useLive();
  if (!status) return null;
  const s = status.status;
  const cursor = live.lastStep && s === "running" ? live.lastStep.cursor_ts : status.cursor_ts;

  return (
    <div className="flex shrink-0 items-center gap-3">
      <div className="flex items-center gap-2 text-xs">
        <span className="inline-flex items-center gap-1.5 capitalize text-ink-2" title={status.halt_reason ?? undefined}>
          <Dot tone={STATUS_TONE[s]} />
          {s}
        </span>
        <span className="num hidden text-ink sm:inline">{cursor ? `${simTime(cursor)} UTC` : "not started"}</span>
      </div>
      <div className="flex items-center gap-1">
        {s === "running" ? (
          <Button size="sm" loading={action.isPending} onClick={() => action.mutate("pause")}>
            Pause
          </Button>
        ) : (
          <Button
            size="sm"
            variant="primary"
            disabled={s === "halted" || s === "completed"}
            loading={action.isPending}
            onClick={() => action.mutate(s === "idle" ? "start" : "resume")}
            title={s === "halted" ? "Clear the halt first" : undefined}
          >
            {s === "idle" ? "Start" : "Resume"}
          </Button>
        )}
        <Button size="sm" disabled={s === "running" || s === "halted" || s === "completed"} onClick={() => action.mutate("step")} title="Process one bar">
          Step
        </Button>
        {status.halted ? (
          <Button size="sm" variant="danger" onClick={() => action.mutate("clear-emergency")} title={status.halt_reason ?? undefined}>
            Clear halt
          </Button>
        ) : (
          <Button size="sm" variant="danger" onClick={() => setConfirmStop(true)} title="Emergency stop">
            Halt
          </Button>
        )}
      </div>
      <Modal open={Boolean(action.error)} onClose={() => action.reset()} title="Simulation control">
        <ErrorBox error={action.error} title="Request failed" />
      </Modal>
      <ConfirmDialog
        open={confirmStop}
        onClose={() => setConfirmStop(false)}
        title="Emergency stop"
        confirmLabel="Halt trading"
        danger
        loading={emergency.isPending}
        error={emergency.error}
        onConfirm={() =>
          emergency.mutate(reason.trim() || "manual emergency stop", {
            onSuccess: () => {
              setConfirmStop(false);
              setReason("");
            },
          })
        }
      >
        <p>Stops the replay, cancels pending orders and rejects new entries until cleared. Open positions are kept and can still be closed.</p>
        <Field label="Reason (logged)">
          <Input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="optional" />
        </Field>
      </ConfirmDialog>
    </div>
  );
}

function StatusBar() {
  const live = useLive();
  const { data: status } = useStatus();
  const { data: meta } = useMeta();
  const connection = live.connection === "open" ? "Connected" : live.connection === "connecting" ? "Connecting" : "Offline";
  const connectionTone: Tone = live.connection === "open" ? "up" : live.connection === "connecting" ? "warn" : "down";
  const progress = live.lastStep && status?.status === "running" ? live.lastStep.progress_pct : status?.progress_pct;
  const feed = status?.feed;

  return (
    <footer className="flex h-6 shrink-0 items-center gap-4 overflow-hidden whitespace-nowrap border-t border-line bg-surface px-3 text-2xs text-ink-3">
      <span className="inline-flex items-center gap-1.5" title="WebSocket connection to the local server">
        <Dot tone={connectionTone} />
        {connection}
      </span>
      {status && (
        <>
          <span className="num" title={`${status.steps_processed.toLocaleString("en-US")} bars processed`}>
            Replay {progress?.toFixed(1)}% · {status.remaining_steps.toLocaleString("en-US")} bars left
          </span>
          <span className="num hidden sm:inline">{status.seconds_per_bar}s/bar</span>
          <span className={cx("hidden md:inline", feed?.stale_symbols.length ? "text-warn" : undefined)}>
            Feed {feed?.stale_symbols.length ? `stale: ${feed.stale_symbols.join(", ")}` : feed?.faults_active ? "ok · faults on" : "ok"}
          </span>
          {status.halted && <span className="truncate text-down">Halted: {status.halt_reason}</span>}
          {status.daily_halt && !status.halted && <span className="text-warn">Daily loss limit hit, entries blocked</span>}
        </>
      )}
      <span className="ml-auto hidden lg:inline">Virtual funds only. Not investment advice.</span>
      {meta && <span className="num">v{meta.version}</span>}
    </footer>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const path = usePath();
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    main.current?.scrollTo({ top: 0 });
  }, [path]);

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-10 shrink-0 items-center gap-4 border-b border-line bg-surface pl-3 pr-2">
        <div className="flex shrink-0 items-center gap-2">
          <Link to="/" className="text-ui font-semibold text-ink">
            Paper Trading Lab
          </Link>
          <span
            className="rounded-sm border border-warn/40 px-1 text-[10px] font-medium uppercase leading-4 tracking-wide text-warn"
            title="Paper trading: every order is simulated with virtual funds. No real money and no broker connection."
          >
            Paper
          </span>
        </div>
        <nav className="flex h-full min-w-0 flex-1 items-stretch overflow-x-auto" aria-label="Main">
          {NAV.map(({ to, label }) => {
            const active = to === "/" ? path === "/" : path.startsWith(to);
            return (
              <Link
                key={to}
                to={to}
                aria-current={active ? "page" : undefined}
                className={cx(
                  "flex shrink-0 items-center border-b-2 px-2.5 text-ui transition-colors",
                  active ? "border-accent text-ink" : "border-transparent text-ink-2 hover:text-ink",
                )}
              >
                {label}
              </Link>
            );
          })}
        </nav>
        <SimulationControls />
      </header>
      <main ref={main} className="min-h-0 flex-1 overflow-auto p-1">
        {children}
      </main>
      <StatusBar />
    </div>
  );
}
