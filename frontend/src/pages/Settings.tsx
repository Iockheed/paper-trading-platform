import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useState, type FormEvent } from "react";
import {
  Button,
  Checkbox,
  Chip,
  ConfirmDialog,
  ErrorBox,
  Field,
  Input,
  KeyValue,
  Loading,
  Notice,
  Panel,
  Select,
  Table,
  Td,
  Th,
  cx,
} from "../components/ui";
import { api } from "../lib/api";
import { bytes, money, simDate, wallClock } from "../lib/format";
import { useInstruments, useMeta, useSettings, useStatus } from "../lib/queries";
import type { AllSettings, DatabaseInfo, Instrument, ValidationReport } from "../lib/types";

type SectionKey = keyof AllSettings;

interface FieldDef {
  key: string;
  label: string;
  type: "number" | "bool" | "date" | "time" | "text" | "select" | "days";
  min?: number;
  max?: number;
  step?: number;
  hint?: string;
  options?: { value: string; label: string }[];
  nullable?: boolean;
  showIf?: (draft: Record<string, unknown>) => boolean;
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const SIMULATION_FIELDS: FieldDef[] = [
  { key: "seconds_per_bar", label: "Seconds per bar", type: "number", min: 0.05, max: 30, step: 0.05, hint: "Replay speed while running" },
  { key: "start_date", label: "Replay start", type: "date", nullable: true, hint: "Blank = 60 days after the first bar. Applies after a reset." },
  { key: "fault_missing_pct", label: "Missing bars %", type: "number", min: 0, max: 50, step: 0.5, hint: "Fault injection, 0 = off" },
  { key: "fault_delayed_pct", label: "Delayed bars %", type: "number", min: 0, max: 50, step: 0.5 },
  { key: "fault_invalid_pct", label: "Invalid bars %", type: "number", min: 0, max: 50, step: 0.5 },
  { key: "fault_seed", label: "Fault seed", type: "number", min: 0, max: 1_000_000, step: 1 },
  { key: "stale_after_bars", label: "Stale after N missing bars", type: "number", min: 1, max: 100, step: 1, hint: "Stale instruments reject new entries" },
];

const COST_FIELDS: FieldDef[] = [
  { key: "commission_pct", label: "Commission % of notional", type: "number", min: 0, max: 5, step: 0.01 },
  { key: "commission_fixed", label: "Fixed fee per fill $", type: "number", min: 0, max: 1000, step: 0.1 },
  { key: "spread_bps", label: "Spread bps", type: "number", min: 0, max: 500, step: 0.5, hint: "Half paid on each market fill" },
  { key: "slippage_bps", label: "Slippage bps", type: "number", min: 0, max: 500, step: 0.5, hint: "Market and stop fills only" },
];

const RISK_FIELDS: FieldDef[] = [
  { key: "max_position_pct", label: "Max position % of equity", type: "number", min: 0.1, max: 100, step: 0.5 },
  { key: "max_position_value", label: "Max position value $", type: "number", min: 0, step: 100, hint: "0 = off" },
  { key: "max_open_positions", label: "Max open positions", type: "number", min: 1, max: 100, step: 1 },
  { key: "default_stop_loss_pct", label: "Default stop-loss %", type: "number", min: 0, max: 95, step: 0.5, hint: "0 = off" },
  { key: "default_take_profit_pct", label: "Default take-profit %", type: "number", min: 0, max: 1000, step: 0.5, hint: "0 = off" },
  { key: "max_daily_loss_pct", label: "Max daily loss %", type: "number", min: 0, max: 100, step: 0.5, hint: "Blocks entries for the day, 0 = off" },
  { key: "max_drawdown_pct", label: "Max drawdown %", type: "number", min: 0, max: 100, step: 0.5, hint: "Triggers the emergency stop, 0 = off" },
  { key: "max_orders_per_day", label: "Max orders per day", type: "number", min: 1, max: 100_000, step: 1 },
  { key: "min_order_value", label: "Min order value $", type: "number", min: 0, step: 1 },
  { key: "max_order_value", label: "Max order value $", type: "number", min: 0, step: 100, hint: "0 = off" },
  { key: "allow_leverage", label: "Allow leverage", type: "bool", hint: "Off by default" },
  { key: "max_leverage", label: "Max leverage ×", type: "number", min: 1, max: 5, step: 0.5, showIf: (d) => Boolean(d.allow_leverage) },
  { key: "session_enabled", label: "Restrict to a trading session", type: "bool" },
  { key: "session_start", label: "Session start", type: "time", showIf: (d) => Boolean(d.session_enabled) },
  { key: "session_end", label: "Session end", type: "time", showIf: (d) => Boolean(d.session_enabled) },
  { key: "session_timezone", label: "Time zone (IANA)", type: "text", showIf: (d) => Boolean(d.session_enabled), hint: "e.g. UTC, America/New_York" },
  { key: "session_days", label: "Session days", type: "days", showIf: (d) => Boolean(d.session_enabled) },
];

const UI_FIELDS: FieldDef[] = [
  {
    key: "theme",
    label: "Theme",
    type: "select",
    options: [
      { value: "charcoal", label: "Charcoal" },
      { value: "midnight", label: "Midnight" },
      { value: "light", label: "Light" },
    ],
  },
  { key: "density", label: "Density", type: "select", options: [{ value: "comfortable", label: "Comfortable" }, { value: "compact", label: "Compact" }] },
  { key: "default_timeframe", label: "Default timeframe", type: "select", options: ["1h", "4h", "1D", "1W"].map((v) => ({ value: v, label: v })) },
  { key: "reduce_motion", label: "Reduce motion", type: "bool" },
];

export function SettingsPage() {
  const settings = useSettings();
  if (settings.isLoading) return <Loading />;
  if (settings.error || !settings.data) return <ErrorBox error={settings.error} />;
  const s = settings.data.settings;
  return (
    <div className="space-y-1">
      <div className="grid gap-1 xl:grid-cols-2">
        <AccountPanel initialBalance={s.simulation.initial_balance} />
        <SettingsForm section="simulation" title="Replay and feed" fields={SIMULATION_FIELDS} values={s.simulation} />
        <SettingsForm section="costs" title="Costs" fields={COST_FIELDS} values={s.costs} />
        <SettingsForm section="ui" title="Appearance" fields={UI_FIELDS} values={s.ui} />
      </div>
      <SettingsForm section="risk" title="Risk" fields={RISK_FIELDS} values={s.risk} columns={4} />
      <MarketData />
      <div className="grid gap-1 xl:grid-cols-2">
        <DatabasePanel />
        <AboutPanel />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ generic section form
function SettingsForm({ section, title, fields, values, columns = 2 }: { section: SectionKey; title: string; fields: FieldDef[]; values: object; columns?: 2 | 4 }) {
  const client = useQueryClient();
  const formId = useId();
  const initial = values as Record<string, unknown>;
  const [draft, setDraft] = useState<Record<string, unknown>>(initial);
  const [saved, setSaved] = useState(false);
  useEffect(() => setDraft(values as Record<string, unknown>), [values]);

  const changed = useMemo(() => {
    const diff: Record<string, unknown> = {};
    for (const f of fields) {
      const a = draft[f.key];
      const b = initial[f.key];
      if (JSON.stringify(a) !== JSON.stringify(b)) diff[f.key] = a;
    }
    return diff;
  }, [draft, initial, fields]);
  const dirty = Object.keys(changed).length > 0;

  const save = useMutation({
    mutationFn: () => api.put(`/api/settings/${section}`, changed),
    onSuccess: () => {
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2000);
      for (const key of ["settings", "status", "overview", "market-status"]) void client.invalidateQueries({ queryKey: [key] });
    },
  });

  const set = (key: string, value: unknown) => setDraft({ ...draft, [key]: value });

  return (
    <Panel
      title={title}
      tools={
        <>
          {saved && <span className="text-2xs text-ink-3">Saved</span>}
          <Button size="sm" variant="ghost" disabled={!dirty} onClick={() => setDraft(initial)}>
            Revert
          </Button>
          <Button size="sm" type="submit" form={formId} variant="primary" disabled={!dirty} loading={save.isPending}>
            Save
          </Button>
        </>
      }
    >
      <form
        id={formId}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
        className="space-y-3"
      >
        <div className={cx("grid gap-x-3 gap-y-2.5", columns === 4 ? "sm:grid-cols-2 lg:grid-cols-4" : "sm:grid-cols-2")}>
          {fields.filter((f) => !f.showIf || f.showIf(draft)).map((f) => (
            <FieldInput key={f.key} def={f} value={draft[f.key]} onChange={(v) => set(f.key, v)} />
          ))}
        </div>
        {section === "risk" && Boolean(draft.allow_leverage) && (
          <Notice tone="warn">Leverage lets positions exceed equity, so losses grow with it. It's here to show that risk.</Notice>
        )}
        <ErrorBox error={save.error} title="Not saved" />
      </form>
    </Panel>
  );
}

function FieldInput({ def, value, onChange }: { def: FieldDef; value: unknown; onChange: (v: unknown) => void }) {
  if (def.type === "bool") {
    return (
      <div className="flex items-end pb-1">
        <Checkbox checked={Boolean(value)} onChange={onChange} label={<span className="text-xs">{def.label}</span>} description={def.hint} />
      </div>
    );
  }
  if (def.type === "days") {
    const days = Array.isArray(value) ? (value as number[]) : [];
    return (
      <Field label={def.label} className="sm:col-span-2">
        <div className="flex flex-wrap gap-1">
          {DAYS.map((d, i) => {
            const on = days.includes(i);
            return (
              <Chip key={d} on={on} onClick={() => onChange(on ? days.filter((x) => x !== i) : [...days, i].sort())}>
                {d}
              </Chip>
            );
          })}
        </div>
      </Field>
    );
  }
  if (def.type === "select") {
    return (
      <Field label={def.label} hint={def.hint}>
        <Select value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
          {def.options?.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      </Field>
    );
  }
  if (def.type === "number") {
    return (
      <Field label={def.label} hint={def.hint}>
        <Input
          type="number"
          min={def.min}
          max={def.max}
          step={def.step ?? "any"}
          value={value === null || value === undefined ? "" : String(value)}
          onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
        />
      </Field>
    );
  }
  return (
    <Field label={def.label} hint={def.hint}>
      <Input
        type={def.type === "date" ? "date" : "text"}
        pattern={def.type === "time" ? "^([01]\\d|2[0-3]):[0-5]\\d$" : undefined}
        placeholder={def.type === "time" ? "HH:MM" : undefined}
        value={value === null || value === undefined ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" && def.nullable ? null : e.target.value)}
      />
    </Field>
  );
}

// ------------------------------------------------------------------------------ account / reset
function AccountPanel({ initialBalance }: { initialBalance: number }) {
  const client = useQueryClient();
  const status = useStatus();
  const [open, setOpen] = useState(false);
  const [balance, setBalance] = useState(String(initialBalance));
  useEffect(() => setBalance(String(initialBalance)), [initialBalance]);
  const reset = useMutation({
    mutationFn: () => api.post("/api/simulation/reset", { confirm: "RESET", initial_balance: Number(balance) }),
    onSuccess: () => {
      setOpen(false);
      void client.invalidateQueries();
    },
  });
  return (
    <Panel
      title="Account"
      tools={
        <Button size="sm" variant="danger" onClick={() => setOpen(true)}>
          Reset…
        </Button>
      }
    >
      <div className="space-y-3">
        <KeyValue
          items={[
            ["Starting balance", money(initialBalance)],
            ["Replay status", status.data?.status ?? "—"],
            ["Bars processed", status.data?.steps_processed.toLocaleString("en-US") ?? "—"],
          ]}
        />
        <Field label="Starting balance after reset $" hint="$100 to $100,000,000">
          <Input type="number" min={100} max={100_000_000} step={100} value={balance} onChange={(e) => setBalance(e.target.value)} />
        </Field>
      </div>
      <ConfirmDialog
        open={open}
        onClose={() => setOpen(false)}
        title="Reset the simulation"
        confirmLabel="Reset"
        requireText="RESET"
        danger
        loading={reset.isPending}
        error={reset.error}
        onConfirm={() => reset.mutate()}
      >
        <p>
          Deletes all simulated orders, fills, trades, signals, positions and equity history, then restarts the replay with{" "}
          <span className="text-ink">{money(Number(balance))}</span>. Settings, strategy config, logs and saved backtests stay. Back up the database first if you want to keep it.
        </p>
      </ConfirmDialog>
    </Panel>
  );
}

// ------------------------------------------------------------------------------ market data
function MarketData() {
  const client = useQueryClient();
  const instruments = useInstruments();
  const [report, setReport] = useState<{ symbol: string; report: ValidationReport } | null>(null);
  const toggle = useMutation({
    mutationFn: ({ symbol, enabled }: { symbol: string; enabled: boolean }) => api.put(`/api/instruments/${symbol}`, { enabled }),
    onSuccess: () => {
      for (const key of ["instruments", "status", "overview", "strategies"]) void client.invalidateQueries({ queryKey: [key] });
    },
  });
  const remove = useMutation({
    mutationFn: (symbol: string) => api.del(`/api/instruments/${symbol}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["instruments"] }),
  });
  const rows = instruments.data?.instruments ?? [];

  return (
    <Panel title="Market data" bodyClass="p-0">
      <ErrorBox error={toggle.error ?? remove.error} title="Instrument change failed" />
      <Table>
        <thead>
          <tr>
            <Th>Symbol</Th>
            <Th>Name</Th>
            <Th>Class</Th>
            <Th>Source</Th>
            <Th align="right">Bars</Th>
            <Th>Range (UTC)</Th>
            <Th align="right">Dropped</Th>
            <Th align="center">On</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {rows.map((i: Instrument) => (
            <tr key={i.symbol} className="hover:bg-surface-2">
              <Td className="whitespace-nowrap font-medium">{i.symbol}</Td>
              <Td className="text-ink-2">{i.name}</Td>
              <Td className="text-ink-2">{i.asset_class}</Td>
              <Td className="text-ink-2">{i.source}</Td>
              <Td align="right">{i.bars.toLocaleString("en-US")}</Td>
              <Td className="num whitespace-nowrap text-ink-2">{i.loaded ? `${simDate(i.first_ts)} → ${simDate(i.last_ts)} · ${i.timeframe}` : <span className="text-down">{i.error ?? "not loaded"}</span>}</Td>
              <Td align="right">
                {i.validation ? (
                  <button type="button" className="underline decoration-line-strong underline-offset-2 hover:text-ink" onClick={() => setReport({ symbol: i.symbol, report: i.validation! })}>
                    {i.validation.dropped_total}
                  </button>
                ) : (
                  "—"
                )}
              </Td>
              <Td align="center" className="py-1">
                <Checkbox checked={i.enabled} disabled={toggle.isPending || !i.loaded} onChange={(enabled) => toggle.mutate({ symbol: i.symbol, enabled })} label={<span className="sr-only">Enable {i.symbol}</span>} />
              </Td>
              <Td align="right" className="py-1">
                {i.source === "user" && !i.enabled && (
                  <Button size="sm" variant="ghost" onClick={() => remove.mutate(i.symbol)}>
                    Delete
                  </Button>
                )}
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <div className="space-y-3 p-3">
        <UploadForm assetClasses={instruments.data?.asset_classes ?? []} onReport={setReport} />
        {report && <ValidationSummary symbol={report.symbol} report={report.report} onClose={() => setReport(null)} />}
      </div>
    </Panel>
  );
}

function UploadForm({ assetClasses, onReport }: { assetClasses: string[]; onReport: (r: { symbol: string; report: ValidationReport }) => void }) {
  const client = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [symbol, setSymbol] = useState("");
  const [name, setName] = useState("");
  const [assetClass, setAssetClass] = useState("equity");
  const [step, setStep] = useState("1");
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file as File);
      form.append("symbol", symbol.trim().toUpperCase());
      form.append("name", name.trim());
      form.append("asset_class", assetClass);
      form.append("qty_step", step);
      return api.upload<{ instrument: Instrument; validation: ValidationReport }>("/api/instruments/upload", form);
    },
    onSuccess: (data) => {
      onReport({ symbol: data.instrument.symbol, report: data.validation });
      setFile(null);
      void client.invalidateQueries({ queryKey: ["instruments"] });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (file && symbol) upload.mutate();
  };
  return (
    <form onSubmit={submit} className="space-y-2">
      <div className="text-2xs text-ink-3">
        Upload a CSV with timestamp, open, high, low, close and optional volume (max 10 MB). Only use data you're licensed to use. Uploads start disabled so you can check the report.
      </div>
      <div className="grid items-end gap-2 sm:grid-cols-2 lg:grid-cols-[minmax(0,2fr)_repeat(4,minmax(0,1fr))_auto]">
        <Field label="CSV file">
          <Input type="file" accept=".csv,text/csv" className="h-auto py-0.5 text-xs file:mr-2 file:rounded-sm file:border-0 file:bg-surface-3 file:px-2 file:py-0.5 file:text-xs file:text-ink" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
        <Field label="Symbol">
          <Input value={symbol} maxLength={20} pattern="^[A-Za-z0-9][A-Za-z0-9._\-]{0,19}$" onChange={(e) => setSymbol(e.target.value)} placeholder="MY-DATA" required />
        </Field>
        <Field label="Name">
          <Input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="optional" />
        </Field>
        <Field label="Asset class">
          <Select value={assetClass} onChange={(e) => setAssetClass(e.target.value)}>
            {assetClasses.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Lot size">
          <Input type="number" min={0.00000001} step="any" value={step} onChange={(e) => setStep(e.target.value)} />
        </Field>
        <Button type="submit" loading={upload.isPending} disabled={!file || !symbol}>
          Upload
        </Button>
      </div>
      <ErrorBox error={upload.error} title="Upload rejected" />
    </form>
  );
}

function ValidationSummary({ symbol, report, onClose }: { symbol: string; report: ValidationReport; onClose: () => void }) {
  return (
    <div className="border border-line bg-surface-2 p-3">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-xs font-medium text-ink">Validation · {symbol}</span>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      <div className="grid gap-x-6 md:grid-cols-2">
        <KeyValue
          items={[
            ["Rows read", report.rows_in.toLocaleString("en-US")],
            ["Rows kept", report.rows_out.toLocaleString("en-US")],
            ["Bad timestamps", report.dropped_bad_timestamp],
            ["Non-numeric values", report.dropped_non_numeric],
            ["Non-positive prices", report.dropped_non_positive],
            ["Inconsistent OHLC", report.dropped_inconsistent_ohlc],
            ["Duplicate timestamps", report.dropped_duplicates],
          ]}
        />
        <KeyValue
          items={[
            ["Re-sorted by time", report.reordered ? "yes" : "no"],
            ["Bar size", report.inferred_timeframe_seconds ? `${report.inferred_timeframe_seconds / 60} min` : "—"],
            ["Gaps (> 1.5 bars)", report.gaps.toLocaleString("en-US")],
            ["Largest gap", `${(report.max_gap_seconds / 3600).toFixed(1)} h`],
            ["First bar", simDate(report.first_ts)],
            ["Last bar", simDate(report.last_ts)],
          ]}
        />
      </div>
      {report.warnings.length > 0 && (
        <ul className="mt-2 list-disc pl-5 text-xs text-warn">
          {report.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <p className="mt-2 text-2xs text-ink-3">Invalid rows are dropped, never repaired. Gaps aren't filled.</p>
    </div>
  );
}

// ------------------------------------------------------------------------------ database / about
function DatabasePanel() {
  const client = useQueryClient();
  const db = useQuery({ queryKey: ["database"], queryFn: () => api.get<DatabaseInfo>("/api/database") });
  const [confirmLogs, setConfirmLogs] = useState(false);
  const refresh = () => client.invalidateQueries({ queryKey: ["database"] });
  const backup = useMutation({ mutationFn: () => api.post("/api/database/backup"), onSuccess: refresh });
  const vacuum = useMutation({ mutationFn: () => api.post("/api/database/vacuum"), onSuccess: refresh });
  const clearLogs = useMutation({
    mutationFn: () => api.post("/api/database/clear-logs", { confirm: "CONFIRM" }),
    onSuccess: () => {
      setConfirmLogs(false);
      void refresh();
      void client.invalidateQueries({ queryKey: ["logs"] });
    },
  });
  const d = db.data;
  return (
    <Panel
      title="Database"
      tools={
        <>
          <Button size="sm" onClick={() => backup.mutate()} loading={backup.isPending}>
            Back up
          </Button>
          <Button size="sm" onClick={() => vacuum.mutate()} loading={vacuum.isPending} title="VACUUM">
            Compact
          </Button>
          <Button size="sm" variant="danger" onClick={() => setConfirmLogs(true)}>
            Clear logs…
          </Button>
        </>
      }
    >
      {!d ? (
        <Loading />
      ) : (
        <div className="space-y-3">
          <ErrorBox error={backup.error ?? vacuum.error} />
          <KeyValue
            items={[
              ["File", <span key="f" className="font-mono text-2xs">{d.file}</span>],
              ["Size", bytes(d.size_bytes)],
              ["Schema version", d.schema_version],
              ...Object.entries(d.tables).map(([k, v]) => [k.replace(/_/g, " "), v.toLocaleString("en-US")] as [string, string]),
            ]}
          />
          {d.backups.length > 0 && (
            <div>
              <h3 className="mb-1 text-2xs text-ink-3">Backups in data/backups</h3>
              <ul className="space-y-0.5 text-2xs">
                {d.backups.slice(0, 8).map((b) => (
                  <li key={b.name} className="flex justify-between gap-2">
                    <span className="truncate font-mono text-ink">{b.name}</span>
                    <span className="num shrink-0 text-ink-3">
                      {bytes(b.size_bytes)} · {wallClock(b.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirmLogs}
        onClose={() => setConfirmLogs(false)}
        title="Clear logs"
        confirmLabel="Clear logs"
        danger
        loading={clearLogs.isPending}
        error={clearLogs.error}
        onConfirm={() => clearLogs.mutate()}
      >
        <p>Deletes all stored log entries. Orders and fills aren't affected.</p>
      </ConfirmDialog>
    </Panel>
  );
}

function AboutPanel() {
  const meta = useMeta();
  const settings = useSettings();
  const info = settings.data?.info;
  return (
    <Panel title="About">
      <div className="space-y-3 text-xs text-ink-2">
        <KeyValue
          items={[
            ["Version", meta.data?.version ?? "—"],
            ["Mode", meta.data?.mode ?? "—"],
            ["Listening on", info ? `${info.bind_host}:${info.port}` : "—"],
            ["Allowed origins", info?.cors_origins.join(", ") ?? "—"],
          ]}
        />
        <p>{meta.data?.disclaimer}</p>
        <p>
          The Pine scripts in <span className="font-mono">pine/</span> run inside TradingView, not here. This app never connects to TradingView or asks for an account.
        </p>
        <p>
          Charts:{" "}
          <a className="text-ink underline underline-offset-2" href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer noopener">
            TradingView Lightweight Charts™
          </a>{" "}
          (Apache-2.0), © TradingView, Inc.
        </p>
      </div>
    </Panel>
  );
}
