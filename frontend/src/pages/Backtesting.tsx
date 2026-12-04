import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { TimeSeriesChart, type SeriesSpec } from "../components/charts/TimeSeriesChart";
import {
  Button,
  Checkbox,
  Chip,
  CloseIcon,
  Empty,
  ErrorBox,
  Field,
  Input,
  Loading,
  Metrics,
  Notice,
  Pager,
  Panel,
  Segmented,
  Signed,
  Table,
  Td,
  Th,
  cx,
} from "../components/ui";
import { api } from "../lib/api";
import { money, num, pct, price, qty, ratio, simTime, strategyLabel, titleCase, wallClock } from "../lib/format";
import { useInstruments, useSettings, useStrategies, useStrategyNames } from "../lib/queries";
import type { BacktestResult, BacktestSummary, Metrics as MetricSet } from "../lib/types";

interface StrategyChoice {
  selected: boolean;
  allocation: string;
  sl: string;
  tp: string;
}

export function BacktestingPage() {
  const client = useQueryClient();
  const instruments = useInstruments();
  const strategies = useStrategies();
  const settings = useSettings();
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [symbols, setSymbols] = useState<string[]>([]);
  const [choices, setChoices] = useState<Record<string, StrategyChoice>>({});
  const [form, setForm] = useState({ name: "", start: "", end: "", balance: "10000", commission: "0.05", fixed: "0", spread: "2", slippage: "3", oos: "30", risk: true });
  const [initialized, setInitialized] = useState(false);

  const available = useMemo(() => (instruments.data?.instruments ?? []).filter((i) => i.loaded), [instruments.data]);

  useEffect(() => {
    if (initialized || !available.length || !strategies.data || !settings.data) return;
    const first = Math.min(...available.map((i) => i.first_ts ?? Infinity));
    const last = Math.max(...available.map((i) => i.last_ts ?? 0));
    const start = new Date((first + 60 * 86_400) * 1000).toISOString().slice(0, 10);
    const end = new Date(last * 1000).toISOString().slice(0, 10);
    const s = settings.data.settings;
    setForm((f) => ({
      ...f,
      start,
      end,
      balance: String(s.simulation.initial_balance),
      commission: String(s.costs.commission_pct),
      fixed: String(s.costs.commission_fixed),
      spread: String(s.costs.spread_bps),
      slippage: String(s.costs.slippage_bps),
    }));
    setSymbols(available.filter((i) => i.enabled).slice(0, 2).map((i) => i.symbol));
    setChoices(
      Object.fromEntries(
        strategies.data.strategies.map((st) => [
          st.key,
          {
            selected: st.config.enabled && st.signal_mode === "event",
            allocation: String(st.config.allocation_pct),
            sl: st.config.stop_loss_pct === null ? "" : String(st.config.stop_loss_pct),
            tp: st.config.take_profit_pct === null ? "" : String(st.config.take_profit_pct),
          },
        ]),
      ),
    );
    setInitialized(true);
  }, [available, strategies.data, settings.data, initialized]);

  const run = useMutation({
    mutationFn: (body: unknown) => api.post<BacktestResult>("/api/backtests", body),
    onSuccess: (data) => {
      setResult(data);
      void client.invalidateQueries({ queryKey: ["backtests"] });
    },
  });

  const submit = () => {
    const selected = (strategies.data?.strategies ?? []).filter((s) => choices[s.key]?.selected);
    run.mutate({
      name: form.name.trim() || null,
      symbols,
      strategies: selected.map((s) => ({
        key: s.key,
        params: s.config.params,
        allocation_pct: Number(choices[s.key].allocation),
        stop_loss_pct: choices[s.key].sl === "" ? null : Number(choices[s.key].sl),
        take_profit_pct: choices[s.key].tp === "" ? null : Number(choices[s.key].tp),
      })),
      start_date: form.start,
      end_date: form.end,
      initial_balance: Number(form.balance),
      commission_pct: Number(form.commission),
      commission_fixed: Number(form.fixed),
      spread_bps: Number(form.spread),
      slippage_bps: Number(form.slippage),
      apply_risk_rules: form.risk,
      oos_pct: Number(form.oos),
    });
  };

  if (instruments.isLoading || strategies.isLoading) return <Loading />;
  const selectedCount = Object.values(choices).filter((c) => c.selected).length;

  return (
    <div className="grid gap-1 xl:grid-cols-[19rem_minmax(0,1fr)]">
      <div className="space-y-1">
        <Panel title="Backtest">
          <div className="space-y-3">
            <fieldset>
              <legend className="mb-1 text-2xs text-ink-2">Instruments</legend>
              <div className="flex flex-wrap gap-1">
                {available.map((i) => {
                  const on = symbols.includes(i.symbol);
                  return (
                    <Chip key={i.symbol} on={on} title={i.name} onClick={() => setSymbols(on ? symbols.filter((s) => s !== i.symbol) : [...symbols, i.symbol])}>
                      {i.symbol}
                    </Chip>
                  );
                })}
              </div>
            </fieldset>
            <fieldset>
              <legend className="mb-1 text-2xs text-ink-2" title="Parameters come from the Strategies page">
                Strategies
              </legend>
              <div className="divide-y divide-line border border-line">
                {(strategies.data?.strategies ?? []).map((s) => {
                  const c = choices[s.key];
                  if (!c) return null;
                  const set = (patch: Partial<StrategyChoice>) => setChoices({ ...choices, [s.key]: { ...c, ...patch } });
                  return (
                    <div key={s.key} className="px-2 py-1.5">
                      <Checkbox checked={c.selected} onChange={(v) => set({ selected: v })} label={<span className="text-xs">{s.name}</span>} />
                      {c.selected && (
                        <div className="mt-1.5 grid grid-cols-3 gap-1.5 pl-5">
                          <Field label="Alloc %">
                            <Input type="number" className="h-6 text-xs" min={0.1} max={100} step={0.5} value={c.allocation} onChange={(e) => set({ allocation: e.target.value })} />
                          </Field>
                          <Field label="SL %">
                            <Input type="number" className="h-6 text-xs" min={0} max={95} step={0.5} value={c.sl} placeholder={String(s.effective_stop_loss_pct)} onChange={(e) => set({ sl: e.target.value })} />
                          </Field>
                          <Field label="TP %">
                            <Input type="number" className="h-6 text-xs" min={0} max={1000} step={0.5} value={c.tp} placeholder={String(s.effective_take_profit_pct)} onChange={(e) => set({ tp: e.target.value })} />
                          </Field>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </fieldset>
            <div className="grid grid-cols-2 gap-x-2 gap-y-2">
              <Field label="From (UTC)">
                <Input type="date" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
              </Field>
              <Field label="To (UTC)">
                <Input type="date" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} />
              </Field>
              <Field label="Balance $">
                <Input type="number" min={100} step={100} value={form.balance} onChange={(e) => setForm({ ...form, balance: e.target.value })} />
              </Field>
              <Field label="Out-of-sample %">
                <Input type="number" min={0} max={80} step={5} value={form.oos} onChange={(e) => setForm({ ...form, oos: e.target.value })} title="Final share of the period, held out of sample" />
              </Field>
              <Field label="Commission %">
                <Input type="number" min={0} max={5} step={0.01} value={form.commission} onChange={(e) => setForm({ ...form, commission: e.target.value })} />
              </Field>
              <Field label="Fixed fee $">
                <Input type="number" min={0} step={0.1} value={form.fixed} onChange={(e) => setForm({ ...form, fixed: e.target.value })} />
              </Field>
              <Field label="Spread bps">
                <Input type="number" min={0} max={500} step={0.5} value={form.spread} onChange={(e) => setForm({ ...form, spread: e.target.value })} />
              </Field>
              <Field label="Slippage bps">
                <Input type="number" min={0} max={500} step={0.5} value={form.slippage} onChange={(e) => setForm({ ...form, slippage: e.target.value })} />
              </Field>
            </div>
            <Checkbox checked={form.risk} onChange={(v) => setForm({ ...form, risk: v })} label={<span className="text-xs">Apply risk rules from Settings</span>} />
            <Field label="Name">
              <Input maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="optional" />
            </Field>
            <ErrorBox error={run.error} title="Backtest failed" />
            <Button variant="primary" className="w-full" loading={run.isPending} disabled={!symbols.length || !selectedCount} onClick={submit}>
              Run
            </Button>
          </div>
        </Panel>
        <SavedRuns current={result?.id} onLoad={setResult} />
      </div>

      <div className="min-w-0">
        {result ? (
          <BacktestReport result={result} />
        ) : (
          <Panel title="Results">
            <Empty>Run a backtest or load a saved one.</Empty>
          </Panel>
        )}
      </div>
    </div>
  );
}

function SavedRuns({ current, onLoad }: { current?: string; onLoad: (r: BacktestResult) => void }) {
  const client = useQueryClient();
  const list = useQuery({ queryKey: ["backtests"], queryFn: () => api.get<{ backtests: BacktestSummary[] }>("/api/backtests") });
  const load = useMutation({ mutationFn: (id: string) => api.get<BacktestResult>(`/api/backtests/${id}`), onSuccess: onLoad });
  const remove = useMutation({ mutationFn: (id: string) => api.del(`/api/backtests/${id}`), onSuccess: () => client.invalidateQueries({ queryKey: ["backtests"] }) });
  const rows = list.data?.backtests ?? [];
  return (
    <Panel title="Saved runs" bodyClass="p-0">
      {rows.length === 0 ? (
        <Empty>Nothing saved yet.</Empty>
      ) : (
        <ul className="divide-y divide-line">
          {rows.map((b) => (
            <li key={b.id} className={cx("group flex items-center gap-2 px-3 py-1.5 hover:bg-surface-2", current === b.id && "bg-surface-2")}>
              <button type="button" className="min-w-0 flex-1 text-left" onClick={() => load.mutate(b.id)}>
                <div className="truncate text-xs text-ink">{b.name}</div>
                <div className="num truncate text-2xs text-ink-3">
                  {wallClock(b.created_at)} · {b.config.symbols.join(", ")}
                </div>
              </button>
              <Signed value={b.metrics.total_return_pct} className="text-xs">
                {pct(b.metrics.total_return_pct, { sign: true })}
              </Signed>
              <button type="button" className="grid size-5 place-items-center rounded-sm text-ink-3 hover:bg-surface-3 hover:text-down" aria-label={`Delete ${b.name}`} title="Delete" onClick={() => remove.mutate(b.id)}>
                <CloseIcon />
              </button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

const SEGMENT_ROWS: { key: keyof MetricSet; label: string; kind: "pct" | "ratio" | "money" | "int" }[] = [
  { key: "total_return_pct", label: "Total return", kind: "pct" },
  { key: "cagr_pct", label: "CAGR", kind: "pct" },
  { key: "max_drawdown_pct", label: "Max drawdown", kind: "pct" },
  { key: "volatility_pct", label: "Volatility (ann.)", kind: "pct" },
  { key: "sharpe", label: "Sharpe", kind: "ratio" },
  { key: "sortino", label: "Sortino", kind: "ratio" },
  { key: "trades", label: "Closed trades", kind: "int" },
  { key: "win_rate_pct", label: "Win rate", kind: "pct" },
  { key: "profit_factor", label: "Profit factor", kind: "ratio" },
  { key: "net_pnl", label: "Net P&L", kind: "money" },
];

function fmtMetric(m: MetricSet | null | undefined, key: keyof MetricSet, kind: string): string {
  if (!m) return "—";
  const v = m[key];
  if (key === "profit_factor" && m.profit_factor_infinite) return "∞";
  if (typeof v !== "number") return "—";
  if (kind === "pct") return pct(v, { sign: key === "total_return_pct" || key === "cagr_pct" });
  if (kind === "money") return money(v, { sign: true });
  if (kind === "int") return v.toLocaleString("en-US");
  return num(v);
}

function BacktestReport({ result }: { result: BacktestResult }) {
  const names = useStrategyNames();
  const [view, setView] = useState<"chart" | "table">("chart");
  const [tradeOffset, setTradeOffset] = useState(0);
  const m = result.metrics;
  const equity = useMemo<SeriesSpec[]>(
    () => [
      { key: "equity", label: "Strategy", color: (p) => p.series[0], data: result.curve.map((c) => ({ time: c.time, value: c.equity })) },
      { key: "benchmark", label: "Buy & hold", color: (p) => p.series[1], data: result.curve.map((c) => ({ time: c.time, value: c.benchmark })) },
    ],
    [result],
  );
  const drawdown = useMemo<SeriesSpec[]>(
    () => [
      { key: "dd", label: "Strategy DD", color: (p) => p.series[0], data: result.curve.map((c) => ({ time: c.time, value: c.drawdown })) },
      { key: "bdd", label: "Buy & hold DD", color: (p) => p.series[1], data: result.curve.map((c) => ({ time: c.time, value: c.benchmark_drawdown })) },
    ],
    [result],
  );
  const marker = result.split_time ? { time: nearestCurveTime(result, result.split_time), label: "OOS" } : null;
  const trades = [...result.trades].reverse();
  const pageTrades = trades.slice(tradeOffset, tradeOffset + 25);
  const signalSummary = Object.entries(result.signal_outcomes)
    .map(([k, v]) => `${titleCase(k).toLowerCase()} ${v}`)
    .join(" · ");

  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 border border-line bg-surface px-3 py-1.5">
        <h2 className="text-ui font-medium text-ink">{result.name}</h2>
        <span className="num text-2xs text-ink-3">
          {result.config.start_date} → {result.config.end_date} · {result.symbols_used.join(", ")} · {result.bars_processed.toLocaleString("en-US")} bars · {result.duration_ms} ms
        </span>
        <span className="ml-auto text-2xs text-ink-3">Simulated on past data. Doesn't predict future results.</span>
      </div>
      {result.warnings.map((w) => (
        <Notice key={w} tone="warn">
          {w}
        </Notice>
      ))}

      <Metrics
        items={[
          { label: "Return", value: <Signed value={m.total_return_pct}>{pct(m.total_return_pct, { sign: true })}</Signed>, sub: money(m.end_equity) },
          {
            label: "Buy & hold",
            value: <Signed value={m.benchmark_return_pct}>{pct(m.benchmark_return_pct, { sign: true })}</Signed>,
            sub: <>Excess <Signed value={m.excess_return_pct}>{pct(m.excess_return_pct, { sign: true })}</Signed></>,
            title: "Equal-weight buy-and-hold of the selected instruments over the same period, same costs.",
          },
          { label: "Max drawdown", value: pct(m.max_drawdown_pct), sub: `CAGR ${pct(m.cagr_pct, { sign: true })}` },
          { label: "Sharpe", value: num(m.sharpe), sub: `Sortino ${num(m.sortino)}`, title: "Daily returns, annualized, risk-free rate 0." },
          { label: "Volatility", value: pct(m.volatility_pct) },
          { label: "Trades", value: (m.trades ?? 0).toLocaleString("en-US"), sub: `Win ${pct(m.win_rate_pct, { digits: 1 })}` },
          { label: "Profit factor", value: ratio(m.profit_factor, m.profit_factor_infinite) },
          { label: "Exposure", value: pct(m.exposure_pct, { digits: 1 }), title: "Share of bars with at least one open position." },
          { label: "Commission", value: money(m.total_commission) },
        ]}
      />

      <Panel
        title="Equity vs buy & hold"
        tools={<Segmented value={view} onChange={setView} ariaLabel="Chart or table" options={[{ value: "chart", label: "Chart" }, { value: "table", label: "Table" }]} />}
      >
        <div className="space-y-3">
          <TimeSeriesChart series={equity} format="money" height={280} marker={marker} reference={{ value: result.config.initial_balance, label: "start" }} view={view} />
          <TimeSeriesChart series={drawdown} format="pct" height={110} invert view={view} />
        </div>
      </Panel>

      <div className="grid gap-1 2xl:grid-cols-2">
        <Panel title={result.split_time ? `In vs out of sample · split ${simTime(result.split_time)}` : "In vs out of sample"} bodyClass="p-0">
          <Table>
            <thead>
              <tr>
                <Th>Metric</Th>
                <Th align="right">In sample</Th>
                <Th align="right">Out of sample</Th>
                <Th align="right">B&H in</Th>
                <Th align="right">B&H out</Th>
              </tr>
            </thead>
            <tbody>
              {SEGMENT_ROWS.map((row) => (
                <tr key={row.key} className="hover:bg-surface-2">
                  <Td className="text-ink-2">{row.label}</Td>
                  <Td align="right">{fmtMetric(result.in_sample, row.key, row.kind)}</Td>
                  <Td align="right">{fmtMetric(result.out_of_sample, row.key, row.kind)}</Td>
                  <Td align="right" className="text-ink-2">
                    {fmtMetric(result.benchmark.in_sample, row.key, row.kind)}
                  </Td>
                  <Td align="right" className="text-ink-2">
                    {fmtMetric(result.benchmark.out_of_sample, row.key, row.kind)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Panel>

        <Panel title="By strategy" bodyClass="p-0">
          <Table>
            <thead>
              <tr>
                <Th>Strategy</Th>
                <Th align="right">Trades</Th>
                <Th align="right">Win rate</Th>
                <Th align="right">Net P&L</Th>
                <Th align="right">PF</Th>
                <Th align="right">Expectancy</Th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(result.per_strategy).map(([key, s]) => (
                <tr key={key} className="hover:bg-surface-2">
                  <Td className="whitespace-nowrap font-medium">{s.name}</Td>
                  <Td align="right">{s.trades}</Td>
                  <Td align="right">{pct(s.win_rate_pct, { digits: 1 })}</Td>
                  <Td align="right">
                    <Signed value={s.net_pnl}>{money(s.net_pnl, { sign: true })}</Signed>
                  </Td>
                  <Td align="right">{ratio(s.profit_factor, s.profit_factor_infinite)}</Td>
                  <Td align="right">{money(s.expectancy, { sign: true })}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <div className="space-y-0.5 px-3 py-2 text-2xs text-ink-3">
            <div>
              Signals: {signalSummary || "none"} · orders {result.orders}
            </div>
            {Object.keys(result.rejections.by_rule).length > 0 && (
              <div>
                Rejected by rule:{" "}
                <span className="text-down">
                  {Object.entries(result.rejections.by_rule)
                    .map(([k, v]) => `${k} ${v}`)
                    .join(" · ")}
                </span>
              </div>
            )}
          </div>
        </Panel>
      </div>

      <Panel title={`Trades ${trades.length}`} bodyClass="p-0">
        {trades.length === 0 ? (
          <Empty>No closed trades.</Empty>
        ) : (
          <>
            <Table>
              <thead>
                <tr>
                  <Th>Entry (UTC)</Th>
                  <Th>Exit (UTC)</Th>
                  <Th>Symbol</Th>
                  <Th>Strategy</Th>
                  <Th align="right">Qty</Th>
                  <Th align="right">Entry</Th>
                  <Th align="right">Exit</Th>
                  <Th align="right">Net P&L</Th>
                  <Th align="right">Return</Th>
                  <Th>Exit reason</Th>
                </tr>
              </thead>
              <tbody>
                {pageTrades.map((t) => (
                  <tr key={t.id} className="hover:bg-surface-2">
                    <Td className="num whitespace-nowrap text-ink-2">{simTime(t.entry_ts)}</Td>
                    <Td className="num whitespace-nowrap text-ink-2">{simTime(t.exit_ts)}</Td>
                    <Td className="whitespace-nowrap font-medium">{t.symbol}</Td>
                    <Td className="whitespace-nowrap text-ink-2">{strategyLabel(t.strategy, names)}</Td>
                    <Td align="right">{qty(t.quantity)}</Td>
                    <Td align="right">{price(t.entry_price)}</Td>
                    <Td align="right">{price(t.exit_price)}</Td>
                    <Td align="right">
                      <Signed value={t.net_pnl}>{money(t.net_pnl, { sign: true })}</Signed>
                    </Td>
                    <Td align="right">
                      <Signed value={t.return_pct}>{pct(t.return_pct, { sign: true })}</Signed>
                    </Td>
                    <Td className="text-ink-2">{titleCase(t.exit_reason)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <Pager offset={tradeOffset} limit={25} total={trades.length} onChange={setTradeOffset}>
              <span>Prices include spread and slippage. P&L is net of commission.</span>
            </Pager>
          </>
        )}
      </Panel>
    </div>
  );
}

function nearestCurveTime(result: BacktestResult, t: number): number {
  let best = result.curve[0]?.time ?? t;
  for (const p of result.curve) {
    if (p.time <= t) best = p.time;
    else break;
  }
  return best;
}
