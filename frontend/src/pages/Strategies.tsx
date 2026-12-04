import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useState } from "react";
import { PnlBars } from "../components/charts/PnlBars";
import {
  Button,
  Checkbox,
  Chevron,
  Chip,
  CopyButton,
  Empty,
  ErrorBox,
  Field,
  Input,
  Loading,
  Modal,
  Pager,
  Panel,
  Select,
  Side,
  Signed,
  Table,
  Td,
  Th,
  Tinted,
} from "../components/ui";
import { api, query } from "../lib/api";
import { money, pct, price, ratio, simTime, strategyLabel } from "../lib/format";
import { useInstruments, useStrategies, useStrategyNames } from "../lib/queries";
import type { Signal, StrategyInfo, StrategyPerformance } from "../lib/types";

export function StrategiesPage() {
  const strategies = useStrategies();
  const [pine, setPine] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  if (strategies.isLoading) return <Loading />;
  if (strategies.error) return <ErrorBox error={strategies.error} />;
  const list = strategies.data?.strategies ?? [];

  return (
    <div className="space-y-1">
      <Panel title="Strategies" bodyClass="p-0">
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Rule</Th>
              <Th>Instruments</Th>
              <Th align="right">Alloc</Th>
              <Th align="right">SL / TP</Th>
              <Th align="center">On</Th>
            </tr>
          </thead>
          <tbody>
            {list.map((s) => (
              <StrategyRow key={s.key} strategy={s} open={open === s.key} onToggleOpen={() => setOpen(open === s.key ? null : s.key)} onPine={setPine} />
            ))}
          </tbody>
        </Table>
      </Panel>
      <PerformanceComparison />
      <SignalFeed />
      <PineViewer path={pine} onClose={() => setPine(null)} />
    </div>
  );
}

// ------------------------------------------------------------------------------ configuration
function StrategyRow({ strategy, open, onToggleOpen, onPine }: { strategy: StrategyInfo; open: boolean; onToggleOpen: () => void; onPine: (path: string) => void }) {
  const client = useQueryClient();
  const instruments = useInstruments();
  const cfg = strategy.config;
  const [params, setParams] = useState<Record<string, string>>({});
  const [symbols, setSymbols] = useState<string[]>(cfg.symbols);
  const [allocation, setAllocation] = useState(String(cfg.allocation_pct));
  const [sl, setSl] = useState(cfg.stop_loss_pct === null ? "" : String(cfg.stop_loss_pct));
  const [tp, setTp] = useState(cfg.take_profit_pct === null ? "" : String(cfg.take_profit_pct));
  const [saved, setSaved] = useState(false);

  const reset = () => {
    setParams(Object.fromEntries(strategy.params_spec.map((p) => [p.name, String(cfg.params[p.name] ?? p.default)])));
    setSymbols(cfg.symbols);
    setAllocation(String(cfg.allocation_pct));
    setSl(cfg.stop_loss_pct === null ? "" : String(cfg.stop_loss_pct));
    setTp(cfg.take_profit_pct === null ? "" : String(cfg.take_profit_pct));
  };
  useEffect(reset, [strategy]);

  const update = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.put(`/api/strategies/${strategy.key}`, body),
    onSuccess: () => {
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2000);
      for (const key of ["strategies", "status", "overview", "indicators"]) void client.invalidateQueries({ queryKey: [key] });
    },
  });

  const save = () => {
    update.mutate({
      params: Object.fromEntries(Object.entries(params).map(([k, v]) => [k, Number(v)])),
      symbols,
      allocation_pct: Number(allocation),
      stop_loss_pct: sl === "" ? null : Number(sl),
      take_profit_pct: tp === "" ? null : Number(tp),
    });
  };
  const allInstruments = instruments.data?.instruments ?? [];
  const pctOrOff = (v: number) => (v ? `${v}%` : "off");

  return (
    <Fragment>
      <tr className="cursor-pointer hover:bg-surface-2" onClick={onToggleOpen}>
        <Td className="whitespace-nowrap">
          <button type="button" className="inline-flex items-center gap-1.5 font-medium text-ink" aria-expanded={open} onClick={(e) => (e.stopPropagation(), onToggleOpen())}>
            <Chevron open={open} />
            {strategy.name}
          </button>
          {strategy.signal_mode === "level" && <span className="ml-2 text-2xs text-ink-3">benchmark</span>}
        </Td>
        <Td className="max-w-[28rem] truncate text-ink-2" title={strategy.summary}>
          {strategy.summary}
        </Td>
        <Td className="whitespace-nowrap text-ink-2">{cfg.symbols.length ? cfg.symbols.join(", ") : "none"}</Td>
        <Td align="right">{cfg.allocation_pct}%</Td>
        <Td align="right" className="text-ink-2">
          {pctOrOff(strategy.effective_stop_loss_pct)} / {pctOrOff(strategy.effective_take_profit_pct)}
        </Td>
        <Td align="center" className="py-1">
          <span onClick={(e) => e.stopPropagation()}>
            <Checkbox checked={cfg.enabled} onChange={(enabled) => update.mutate({ enabled })} disabled={update.isPending} label={<span className="sr-only">Enable {strategy.name}</span>} />
          </span>
        </Td>
      </tr>
      {open && (
        <tr>
          <td colSpan={6} className="border-b border-line bg-bg/40 px-3 py-3">
            <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-x-3 gap-y-2 sm:grid-cols-4">
                  {strategy.params_spec.map((p) => (
                    <Field key={p.name} label={p.label}>
                      <Input
                        type="number"
                        min={p.minimum}
                        max={p.maximum}
                        step={p.step}
                        value={params[p.name] ?? ""}
                        title={`${p.description} (${p.minimum}–${p.maximum})`}
                        onChange={(e) => setParams({ ...params, [p.name]: e.target.value })}
                      />
                    </Field>
                  ))}
                  <Field label="Allocation %">
                    <Input type="number" min={0.1} max={100} step={0.5} value={allocation} onChange={(e) => setAllocation(e.target.value)} title="Per entry, capped by the max position size" />
                  </Field>
                  <Field label="Stop-loss %">
                    <Input type="number" min={0} max={95} step={0.5} value={sl} onChange={(e) => setSl(e.target.value)} placeholder={`${strategy.effective_stop_loss_pct}`} title="Blank uses the default, 0 turns it off" />
                  </Field>
                  <Field label="Take-profit %">
                    <Input type="number" min={0} max={1000} step={0.5} value={tp} onChange={(e) => setTp(e.target.value)} placeholder={`${strategy.effective_take_profit_pct}`} title="Blank uses the default, 0 turns it off" />
                  </Field>
                </div>
                <fieldset>
                  <legend className="mb-1 text-2xs text-ink-2">Instruments</legend>
                  <div className="flex flex-wrap gap-1">
                    {allInstruments.map((i) => {
                      const on = symbols.includes(i.symbol);
                      return (
                        <Chip key={i.symbol} on={on} dim={!i.enabled} title={i.enabled ? i.name : `${i.name} (disabled)`} onClick={() => setSymbols(on ? symbols.filter((s) => s !== i.symbol) : [...symbols, i.symbol])}>
                          {i.symbol}
                        </Chip>
                      );
                    })}
                  </div>
                </fieldset>
                <ErrorBox error={update.error} title="Not saved" />
                <div className="flex items-center gap-1.5">
                  <Button variant="primary" onClick={save} loading={update.isPending}>
                    Save
                  </Button>
                  <Button variant="ghost" onClick={reset}>
                    Revert
                  </Button>
                  {saved && <span className="text-xs text-ink-2">Saved, applies from the next bar.</span>}
                </div>
              </div>
              <div className="space-y-3 text-xs">
                <p className="leading-relaxed text-ink-2">{strategy.methodology}</p>
                {(strategy.pine_strategy_file || strategy.pine_indicator_file) && (
                  <div className="flex flex-wrap gap-1.5">
                    {strategy.pine_strategy_file && (
                      <Button size="sm" onClick={() => onPine(strategy.pine_strategy_file!)}>
                        Pine strategy
                      </Button>
                    )}
                    {strategy.pine_indicator_file && (
                      <Button size="sm" onClick={() => onPine(strategy.pine_indicator_file!)}>
                        Pine indicator
                      </Button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  );
}

// ------------------------------------------------------------------------------ comparison
function PerformanceComparison() {
  const perf = useQuery({ queryKey: ["strategy-performance"], queryFn: () => api.get<{ strategies: StrategyPerformance[] }>("/api/strategies/performance") });
  const rows = perf.data?.strategies ?? [];
  return (
    <Panel title="Performance" bodyClass="p-0">
      {perf.isLoading ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty>No data yet.</Empty>
      ) : (
        <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Table>
            <thead>
              <tr>
                <Th>Strategy</Th>
                <Th align="right">Trades</Th>
                <Th align="right">Win rate</Th>
                <Th align="right">Net P&L</Th>
                <Th align="right">Unrealized</Th>
                <Th align="right">PF</Th>
                <Th align="right">Avg trade</Th>
                <Th align="right">Best / worst</Th>
                <Th align="right">
                  <span title="Signals total (order created / rejected / ignored)">Signals</span>
                </Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.key} className="hover:bg-surface-2">
                  <Td className="whitespace-nowrap font-medium">{s.name}</Td>
                  <Td align="right">{s.trades}</Td>
                  <Td align="right">{pct(s.win_rate_pct, { digits: 1 })}</Td>
                  <Td align="right">
                    <Signed value={s.net_pnl}>{money(s.net_pnl, { sign: true })}</Signed>
                  </Td>
                  <Td align="right">
                    <Signed value={s.unrealized_pnl}>{money(s.unrealized_pnl, { sign: true })}</Signed>
                  </Td>
                  <Td align="right">{ratio(s.profit_factor, s.profit_factor_infinite)}</Td>
                  <Td align="right">{money(s.avg_trade, { sign: true })}</Td>
                  <Td align="right" className="text-ink-2">
                    {money(s.best_trade, { sign: true })} / {money(s.worst_trade, { sign: true })}
                  </Td>
                  <Td align="right" className="text-ink-2">
                    {s.signals_total} <span className="text-ink-3">({s.signals_order_created}/{s.signals_rejected}/{s.signals_ignored})</span>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <div className="border-t border-line p-3 xl:border-l xl:border-t-0">
            <div className="mb-2 text-2xs text-ink-3">Total P&L, net + unrealized</div>
            <PnlBars items={rows.map((s) => ({ key: s.key, label: s.name, value: s.total_pnl }))} format={(v) => money(v, { sign: true })} />
          </div>
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------ signals
const OUTCOME_TONE: Record<string, "neutral" | "down" | "muted"> = { order_created: "neutral", rejected: "down", ignored: "muted" };

function SignalFeed() {
  const names = useStrategyNames();
  const strategies = useStrategies();
  const [strategy, setStrategy] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const signals = useQuery({
    queryKey: ["signals", strategy, offset],
    queryFn: () => api.get<{ signals: Signal[]; total: number }>(`/api/signals${query({ strategy, limit, offset })}`),
  });
  const rows = signals.data?.signals ?? [];
  return (
    <Panel
      title="Signals"
      bodyClass="p-0"
      tools={
        <Select aria-label="Filter by strategy" value={strategy} onChange={(e) => (setStrategy(e.target.value), setOffset(0))} className="h-6 w-44 text-xs">
          <option value="">All strategies</option>
          {(strategies.data?.strategies ?? []).map((s) => (
            <option key={s.key} value={s.key}>
              {s.name}
            </option>
          ))}
        </Select>
      }
    >
      {rows.length === 0 ? (
        <Empty>{signals.isLoading ? "Loading…" : "No signals yet."}</Empty>
      ) : (
        <>
          <Table>
            <thead>
              <tr>
                <Th>Bar (UTC)</Th>
                <Th>Symbol</Th>
                <Th>Strategy</Th>
                <Th>Signal</Th>
                <Th align="right">Close</Th>
                <Th>Why</Th>
                <Th>Outcome</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} className="hover:bg-surface-2">
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(s.ts)}</Td>
                  <Td className="whitespace-nowrap font-medium">{s.symbol}</Td>
                  <Td className="whitespace-nowrap text-ink-2">{strategyLabel(s.strategy, names)}</Td>
                  <Td>
                    <Side side={s.action} />
                  </Td>
                  <Td align="right">{price(s.price)}</Td>
                  <Td className="min-w-[18rem] text-ink-2">{s.explanation}</Td>
                  <Td title={s.outcome_detail ?? undefined}>
                    <Tinted tone={OUTCOME_TONE[s.outcome] ?? "muted"} className="whitespace-nowrap">
                      {s.outcome.replace("_", " ")}
                    </Tinted>
                    {s.outcome_detail && <div className="max-w-[16rem] text-2xs text-ink-3">{s.outcome_detail}</div>}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pager offset={offset} limit={limit} total={signals.data?.total ?? 0} onChange={setOffset} />
        </>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------ pine viewer
function PineViewer({ path, onClose }: { path: string | null; onClose: () => void }) {
  const script = useQuery({
    queryKey: ["pine", path],
    queryFn: () => api.get<{ path: string; content: string }>(`/api/pine/${path}`),
    enabled: Boolean(path),
    staleTime: Infinity,
  });
  const isStrategy = path?.startsWith("strategies/");
  return (
    <Modal open={Boolean(path)} onClose={onClose} title={path ?? ""} wide footer={script.data && <CopyButton text={script.data.content} label="Copy script" />}>
      <div className="space-y-2">
        <p className="text-xs text-ink-3">
          {isStrategy
            ? "Paste into TradingView's Pine Editor to run it in their Strategy Tester. Their data and fill model differ, so numbers won't match this app."
            : "Draws the same signals on a TradingView chart. It doesn't place orders."}{" "}
          Not connected to this app.
        </p>
        {script.isLoading && <Loading />}
        <ErrorBox error={script.error} />
        {script.data && <pre className="max-h-[60vh] overflow-auto border border-line bg-bg p-3 font-mono text-xs leading-relaxed text-ink">{script.data.content}</pre>}
      </div>
    </Modal>
  );
}
