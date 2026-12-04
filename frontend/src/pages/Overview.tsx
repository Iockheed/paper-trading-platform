import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { PnlBars } from "../components/charts/PnlBars";
import { TimeSeriesChart, type SeriesSpec } from "../components/charts/TimeSeriesChart";
import { Empty, ErrorBox, KeyValue, Loading, Metrics, Panel, Segmented, Side, Signed, Table, Td, Th, Tinted } from "../components/ui";
import { api } from "../lib/api";
import { money, num, pct, price, qty, ratio, simTime, strategyLabel } from "../lib/format";
import { useOverview, useStrategyNames } from "../lib/queries";
import { Link } from "../lib/router";
import type { EquityPoint, StrategyPerformance } from "../lib/types";

export function OverviewPage() {
  const overview = useOverview();
  const names = useStrategyNames();
  const equity = useQuery({ queryKey: ["equity"], queryFn: () => api.get<{ initial_balance: number; points: EquityPoint[] }>("/api/equity?max_points=1500") });
  const perf = useQuery({ queryKey: ["strategy-performance"], queryFn: () => api.get<{ strategies: StrategyPerformance[] }>("/api/strategies/performance") });
  const [view, setView] = useState<"chart" | "table">("chart");

  const equitySeries = useMemo<SeriesSpec[]>(
    () => [{ key: "equity", label: "Equity", color: (p) => p.series[0], data: (equity.data?.points ?? []).map((p) => ({ time: p.time, value: p.equity })) }],
    [equity.data],
  );
  const drawdownSeries = useMemo<SeriesSpec[]>(
    () => [{ key: "dd", label: "Drawdown", color: (p) => p.down, data: (equity.data?.points ?? []).map((p) => ({ time: p.time, value: p.drawdown })), kind: "area" }],
    [equity.data],
  );

  if (overview.isLoading) return <Loading />;
  if (overview.error || !overview.data) return <ErrorBox error={overview.error} title="Could not load the overview" />;
  const { account, performance, positions, simulation, recent_transactions } = overview.data;
  const points = equity.data?.points ?? [];
  const strategies = (perf.data?.strategies ?? []).filter((s) => s.trades > 0 || s.open_positions > 0 || s.signals_total > 0);

  return (
    <div className="space-y-1">
      <Metrics
        items={[
          { label: "Equity", value: <span className="text-sm">{money(account.equity)}</span>, sub: `Start ${money(account.initial_balance, { digits: 0 })}` },
          {
            label: "Total P&L",
            value: <Signed value={account.total_pnl}>{money(account.total_pnl, { sign: true })}</Signed>,
            sub: <Signed value={account.total_return_pct}>{pct(account.total_return_pct, { sign: true })}</Signed>,
          },
          { label: "Cash", value: money(account.cash), sub: `Buying power ${money(account.buying_power)}` },
          {
            label: "Unrealized",
            value: <Signed value={account.unrealized_pnl}>{money(account.unrealized_pnl, { sign: true })}</Signed>,
            sub: `${positions.length} open`,
          },
          {
            label: "Realized",
            value: <Signed value={account.realized_pnl}>{money(account.realized_pnl, { sign: true })}</Signed>,
            sub: `After ${money(account.total_commission)} fees`,
          },
          {
            label: "Max drawdown",
            value: pct(performance.max_drawdown_pct),
            sub: `Now ${pct(performance.current_drawdown_pct)}`,
            title: "Largest peak-to-trough fall in equity. The starting balance counts as the first peak.",
          },
          {
            label: "Win rate",
            value: pct(performance.win_rate_pct, { digits: 1 }),
            sub: `${performance.wins}W / ${performance.losses}L`,
            title: "Share of closed trades with positive net P&L after commission.",
          },
          {
            label: "Profit factor",
            value: ratio(performance.profit_factor, performance.profit_factor_infinite),
            title: "Gross profit / gross loss of closed trades.",
          },
          {
            label: "Sharpe",
            value: num(performance.sharpe),
            title: "Daily equity returns, annualized, risk-free rate 0. Blank until there is enough data.",
          },
        ]}
      />

      <div className="grid gap-1 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel
          title="Equity"
          tools={<Segmented value={view} onChange={setView} ariaLabel="Chart or table" options={[{ value: "chart", label: "Chart" }, { value: "table", label: "Table" }]} />}
        >
          {points.length < 2 ? (
            <Empty>No equity history yet. Start or step the replay.</Empty>
          ) : (
            <div className="space-y-3">
              <TimeSeriesChart series={equitySeries} format="money" height={240} reference={{ value: account.initial_balance, label: "start" }} view={view} />
              <TimeSeriesChart series={drawdownSeries} format="pct" height={96} invert view={view} />
            </div>
          )}
        </Panel>

        <Panel title="Replay">
          <KeyValue
            items={[
              ["Status", <Tinted key="s" tone={simulation.status === "running" ? "up" : simulation.status === "halted" ? "down" : "neutral"} className="capitalize">{simulation.status}</Tinted>],
              ["Simulated time", simulation.cursor_iso ? `${simTime(simulation.cursor_ts)} UTC` : "not started"],
              ["Window", `${simTime(simulation.start_ts).slice(0, 10)} → ${simulation.end_ts ? simTime(simulation.end_ts).slice(0, 10) : "—"}`],
              ["Progress", `${simulation.progress_pct.toFixed(1)}%`],
              ["Bars left", simulation.remaining_steps.toLocaleString("en-US")],
              ["Speed", `${simulation.seconds_per_bar}s/bar`],
              ["Instruments", simulation.symbols.length],
              ["Strategies", simulation.active_strategies.map((k) => strategyLabel(k, names)).join(", ") || "none"],
              ["Pending orders", overview.data.pending_orders_count],
              ["Orders today", simulation.day_order_count],
              ["Feed", simulation.feed.stale_symbols.length ? `stale: ${simulation.feed.stale_symbols.join(", ")}` : simulation.feed.faults_active ? "ok, faults on" : "ok"],
            ]}
          />
          {simulation.halted && <p className="mt-2 text-xs text-down">Halted: {simulation.halt_reason}</p>}
          {simulation.daily_halt && !simulation.halted && <p className="mt-2 text-xs text-warn">Daily loss limit reached. New entries blocked until the next session day.</p>}
        </Panel>
      </div>

      <div className="grid gap-1 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel
          title={`Positions ${positions.length}`}
          bodyClass="p-0"
          tools={
            <Link to="/terminal" className="text-2xs text-ink-3 hover:text-ink">
              Open in Trade
            </Link>
          }
        >
          {positions.length === 0 ? (
            <Empty>No open positions.</Empty>
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>Symbol</Th>
                  <Th>Strategy</Th>
                  <Th align="right">Qty</Th>
                  <Th align="right">Avg</Th>
                  <Th align="right">Last</Th>
                  <Th align="right">Value</Th>
                  <Th align="right">Unrealized</Th>
                  <Th align="right">SL / TP</Th>
                </tr>
              </thead>
              <tbody>
                {positions.map((p) => (
                  <tr key={`${p.symbol}-${p.strategy}`} className="hover:bg-surface-2">
                    <Td className="whitespace-nowrap font-medium">{p.symbol}</Td>
                    <Td className="whitespace-nowrap text-ink-2">{p.strategy_name}</Td>
                    <Td align="right">{qty(p.quantity)}</Td>
                    <Td align="right">{price(p.avg_price)}</Td>
                    <Td align="right">{price(p.last_price)}</Td>
                    <Td align="right">{money(p.market_value)}</Td>
                    <Td align="right">
                      <Signed value={p.unrealized_pnl}>
                        {money(p.unrealized_pnl, { sign: true })} <span className="text-2xs">{pct(p.unrealized_pct, { sign: true })}</span>
                      </Signed>
                    </Td>
                    <Td align="right" className="text-ink-2">
                      {price(p.stop_loss)} / {price(p.take_profit)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Panel>

        <Panel title="P&L by strategy">
          {strategies.length === 0 ? (
            <Empty>No strategy activity yet.</Empty>
          ) : (
            <PnlBars
              items={strategies.map((s) => ({ key: s.key, label: s.name, value: s.total_pnl, detail: `${s.trades} closed, ${s.open_positions} open, after costs` }))}
              format={(v) => money(v, { sign: true })}
            />
          )}
        </Panel>
      </div>

      <Panel
        title="Recent fills"
        bodyClass="p-0"
        tools={
          <Link to="/history" className="text-2xs text-ink-3 hover:text-ink">
            All history
          </Link>
        }
      >
        {recent_transactions.length === 0 ? (
          <Empty>No fills yet.</Empty>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Time (UTC)</Th>
                <Th>Symbol</Th>
                <Th>Side</Th>
                <Th>Strategy</Th>
                <Th align="right">Qty</Th>
                <Th align="right">Price</Th>
                <Th align="right">Realized</Th>
                <Th>Reason</Th>
              </tr>
            </thead>
            <tbody>
              {recent_transactions.map((t) => (
                <tr key={t.id} className="hover:bg-surface-2">
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(t.ts)}</Td>
                  <Td className="whitespace-nowrap font-medium">{t.symbol}</Td>
                  <Td>
                    <Side side={t.side} />
                  </Td>
                  <Td className="whitespace-nowrap text-ink-2">{strategyLabel(t.strategy, names)}</Td>
                  <Td align="right">{qty(t.quantity)}</Td>
                  <Td align="right">{price(t.price)}</Td>
                  <Td align="right">{t.side === "sell" ? <Signed value={t.realized_pnl}>{money(t.realized_pnl, { sign: true })}</Signed> : <span className="text-ink-3">—</span>}</Td>
                  <Td className="max-w-[28rem] truncate text-ink-2" title={t.reason}>
                    {t.reason}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
    </div>
  );
}
