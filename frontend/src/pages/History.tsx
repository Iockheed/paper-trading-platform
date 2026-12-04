import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Drawer, Empty, ErrorBox, Input, KeyValue, Loading, Pager, Panel, Select, Side, Signed, Table, Tabs, Td, Th, Tinted } from "../components/ui";
import { api, query } from "../lib/api";
import { money, pct, price, qty, simTime, strategyLabel, titleCase } from "../lib/format";
import { useInstruments, useStrategies, useStrategyNames } from "../lib/queries";
import type { Order, Trade, Transaction, TransactionDetail } from "../lib/types";

interface Filters {
  search: string;
  symbol: string;
  strategy: string;
  side: string;
  start: string;
  end: string;
}

const EMPTY: Filters = { search: "", symbol: "", strategy: "", side: "", start: "", end: "" };
type Tab = "transactions" | "trades" | "orders";

function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(t);
  }, [value, delay]);
  return debounced;
}

export function HistoryPage() {
  const [tab, setTab] = useState<Tab>("transactions");
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [status, setStatus] = useState("all");
  const debounced = useDebounced(filters);
  const instruments = useInstruments();
  const strategies = useStrategies();
  const set = (patch: Partial<Filters>) => setFilters({ ...filters, ...patch });
  const exportHref = `/api/transactions/export.csv${query({ ...debounced })}`;

  return (
    <Panel
      bodyClass="p-0"
      title={
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "transactions", label: "Fills" },
            { value: "trades", label: "Closed trades" },
            { value: "orders", label: "Orders" },
          ]}
        />
      }
      tools={
        <a
          href={exportHref}
          download
          title="Fills matching the current filters"
          className="inline-flex h-6 items-center rounded-sm border border-line bg-surface-2 px-2 text-xs font-medium text-ink hover:border-line-strong"
        >
          Export CSV
        </a>
      }
    >
      <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
        {tab !== "orders" && (
          <Input aria-label="Search" className="h-6 w-56 text-xs" maxLength={100} value={filters.search} onChange={(e) => set({ search: e.target.value })} placeholder="Search symbol, strategy, reason, id" />
        )}
        <Select aria-label="Instrument" value={filters.symbol} onChange={(e) => set({ symbol: e.target.value })} className="h-6 w-36 text-xs">
          <option value="">All symbols</option>
          {(instruments.data?.instruments ?? []).map((i) => (
            <option key={i.symbol} value={i.symbol}>
              {i.symbol}
            </option>
          ))}
        </Select>
        {tab !== "orders" && (
          <Select aria-label="Strategy" value={filters.strategy} onChange={(e) => set({ strategy: e.target.value })} className="h-6 w-44 text-xs">
            <option value="">All strategies</option>
            <option value="manual">Manual</option>
            {(strategies.data?.strategies ?? []).map((s) => (
              <option key={s.key} value={s.key}>
                {s.name}
              </option>
            ))}
          </Select>
        )}
        {tab === "transactions" && (
          <Select aria-label="Side" value={filters.side} onChange={(e) => set({ side: e.target.value })} className="h-6 w-28 text-xs">
            <option value="">Buys & sells</option>
            <option value="buy">Buys</option>
            <option value="sell">Sells</option>
          </Select>
        )}
        {tab === "orders" && (
          <Select aria-label="Order status" value={status} onChange={(e) => setStatus(e.target.value)} className="h-6 w-32 text-xs">
            <option value="all">All statuses</option>
            <option value="filled">Filled</option>
            <option value="pending">Pending</option>
            <option value="rejected">Rejected</option>
            <option value="cancelled">Cancelled</option>
          </Select>
        )}
        {tab !== "orders" && (
          <span className="flex items-center gap-1 text-2xs text-ink-3">
            <Input aria-label="From (simulated date)" type="date" className="h-6 w-34 text-xs" value={filters.start} onChange={(e) => set({ start: e.target.value })} />
            to
            <Input aria-label="To (simulated date)" type="date" className="h-6 w-34 text-xs" value={filters.end} onChange={(e) => set({ end: e.target.value })} />
          </span>
        )}
      </div>
      {tab === "transactions" && <Transactions filters={debounced} />}
      {tab === "trades" && <Trades filters={debounced} />}
      {tab === "orders" && <Orders filters={debounced} status={status} />}
    </Panel>
  );
}

function Transactions({ filters }: { filters: Filters }) {
  const names = useStrategyNames();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const limit = 50;
  useEffect(() => setOffset(0), [filters]);
  const data = useQuery({
    queryKey: ["transactions", filters, offset],
    queryFn: () => api.get<{ transactions: Transaction[]; total: number }>(`/api/transactions${query({ ...filters, limit, offset })}`),
  });
  const rows = data.data?.transactions ?? [];
  return (
    <>
      <ErrorBox error={data.error} />
      {data.isLoading ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty>No fills match these filters.</Empty>
      ) : (
        <>
          <Table>
            <thead>
              <tr>
                <Th>Time (UTC)</Th>
                <Th>Symbol</Th>
                <Th>Side</Th>
                <Th>Strategy</Th>
                <Th>Type</Th>
                <Th align="right">Qty</Th>
                <Th align="right">Price</Th>
                <Th align="right">Notional</Th>
                <Th align="right">Costs</Th>
                <Th align="right">Realized</Th>
                <Th align="right">Cash after</Th>
                <Th>Reason</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} className="cursor-pointer hover:bg-surface-2" onClick={() => setSelected(t.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setSelected(t.id)}>
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(t.ts)}</Td>
                  <Td className="whitespace-nowrap font-medium">{t.symbol}</Td>
                  <Td>
                    <Side side={t.side} />
                  </Td>
                  <Td className="whitespace-nowrap text-ink-2">{strategyLabel(t.strategy, names)}</Td>
                  <Td className="text-ink-2">{t.order_type}</Td>
                  <Td align="right">{qty(t.quantity)}</Td>
                  <Td align="right">{price(t.price)}</Td>
                  <Td align="right">{money(t.notional)}</Td>
                  <Td align="right" title={`Commission ${money(t.commission)} · spread ${money(t.spread_cost)} · slippage ${money(t.slippage_cost)}`}>
                    {money(t.commission + t.spread_cost + t.slippage_cost)}
                  </Td>
                  <Td align="right">{t.side === "sell" ? <Signed value={t.realized_pnl}>{money(t.realized_pnl, { sign: true })}</Signed> : <span className="text-ink-3">—</span>}</Td>
                  <Td align="right">{money(t.cash_after)}</Td>
                  <Td className="max-w-[22rem] truncate text-ink-2" title={t.reason}>
                    {t.reason}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pager offset={offset} limit={limit} total={data.data?.total ?? 0} onChange={setOffset} />
        </>
      )}
      <TransactionDrawer id={selected} onClose={() => setSelected(null)} />
    </>
  );
}

const Heading = ({ children }: { children: string }) => <h3 className="mb-1 text-2xs text-ink-3">{children}</h3>;

function TransactionDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const names = useStrategyNames();
  const detail = useQuery({ queryKey: ["transaction", id], queryFn: () => api.get<TransactionDetail>(`/api/transactions/${id}`), enabled: Boolean(id) });
  const d = detail.data;
  return (
    <Drawer open={Boolean(id)} onClose={onClose} title="Fill">
      {detail.isLoading && <Loading />}
      <ErrorBox error={detail.error} />
      {d && (
        <div className="space-y-4">
          <section>
            <KeyValue
              items={[
                ["Simulated time", `${simTime(d.transaction.ts)} UTC`],
                ["Symbol", d.transaction.symbol],
                ["Side", <Side key="s" side={d.transaction.side} />],
                ["Strategy", strategyLabel(d.transaction.strategy, names)],
                ["Quantity", qty(d.transaction.quantity)],
                ["Fill price", price(d.transaction.price)],
                ["Notional", money(d.transaction.notional)],
                ["Commission", money(d.transaction.commission)],
                ["Spread cost", money(d.transaction.spread_cost)],
                ["Slippage cost", money(d.transaction.slippage_cost)],
                ["Realized P&L (gross)", d.transaction.side === "sell" ? money(d.transaction.realized_pnl, { sign: true }) : "—"],
                ["Cash after", money(d.transaction.cash_after)],
                ["Position after", qty(d.transaction.position_after)],
                ["Reason", d.transaction.reason],
                ["Transaction id", <span key="id" className="font-mono text-2xs">{d.transaction.id}</span>],
                ["Recorded (wall clock)", d.transaction.created_at],
              ]}
            />
          </section>
          {d.order && <OrderDetail order={d.order} />}
          <section>
            <Heading>Signal</Heading>
            {d.signal ? (
              <div className="space-y-1 border-l-2 border-line-strong pl-2.5 text-xs">
                <div className="num text-ink-2">
                  <Side side={d.signal.action} /> · {simTime(d.signal.ts)} UTC · close {price(d.signal.price)}
                </div>
                <p className="text-ink">{d.signal.explanation}</p>
              </div>
            ) : (
              <p className="text-xs text-ink-3">None. Manual order or risk exit.</p>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}

function OrderDetail({ order }: { order: Order }) {
  return (
    <section>
      <Heading>Order</Heading>
      <KeyValue
        items={[
          ["Type", order.order_type],
          ["Source", order.source],
          ["Created (sim.)", `${simTime(order.created_ts)} UTC`],
          ["Filled (sim.)", order.filled_ts ? `${simTime(order.filled_ts)} UTC` : "—"],
          ["Limit / stop", price(order.limit_price ?? order.stop_price)],
          ["SL / TP", `${order.stop_loss_pct ?? "—"}% / ${order.take_profit_pct ?? "—"}%`],
          ["Status", <Tinted key="st" tone={order.status === "rejected" ? "down" : "neutral"}>{order.status}</Tinted>],
          ["Reason", order.reason],
          ["Client order id", <span key="c" className="font-mono text-2xs">{order.client_order_id}</span>],
        ]}
      />
    </section>
  );
}

function Trades({ filters }: { filters: Filters }) {
  const names = useStrategyNames();
  const [offset, setOffset] = useState(0);
  const limit = 50;
  useEffect(() => setOffset(0), [filters]);
  const data = useQuery({
    queryKey: ["trades", filters.symbol, filters.strategy],
    queryFn: () => api.get<{ trades: Trade[] }>(`/api/trades${query({ symbol: filters.symbol, strategy: filters.strategy, limit: 5000 })}`),
  });
  const rows = (data.data?.trades ?? []).filter((t) => {
    const s = filters.search.trim().toLowerCase();
    if (s && !`${t.symbol} ${t.strategy} ${t.exit_reason}`.toLowerCase().includes(s)) return false;
    if (filters.start && simTime(t.exit_ts).slice(0, 10) < filters.start) return false;
    if (filters.end && simTime(t.exit_ts).slice(0, 10) > filters.end) return false;
    return true;
  });
  const page = rows.slice(offset, offset + limit);
  const net = rows.reduce((sum, t) => sum + t.net_pnl, 0);
  return (
    <>
      <ErrorBox error={data.error} />
      {data.isLoading ? (
        <Loading />
      ) : page.length === 0 ? (
        <Empty>No closed trades match these filters.</Empty>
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
                <Th align="right">Commission</Th>
                <Th align="right">Net P&L</Th>
                <Th align="right">Return</Th>
                <Th>Exit reason</Th>
              </tr>
            </thead>
            <tbody>
              {page.map((t) => (
                <tr key={t.id} className="hover:bg-surface-2">
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(t.entry_ts)}</Td>
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(t.exit_ts)}</Td>
                  <Td className="whitespace-nowrap font-medium">{t.symbol}</Td>
                  <Td className="whitespace-nowrap text-ink-2">{strategyLabel(t.strategy, names)}</Td>
                  <Td align="right">{qty(t.quantity)}</Td>
                  <Td align="right">{price(t.entry_price)}</Td>
                  <Td align="right">{price(t.exit_price)}</Td>
                  <Td align="right">{money(t.commission)}</Td>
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
          <Pager offset={offset} limit={limit} total={rows.length} onChange={setOffset}>
            <span className="num">
              Net P&L <Signed value={net}>{money(net, { sign: true })}</Signed>
            </span>
          </Pager>
        </>
      )}
    </>
  );
}

const STATUS_TONE = { filled: "neutral", rejected: "down", cancelled: "muted", pending: "warn" } as const;

function Orders({ filters, status }: { filters: Filters; status: string }) {
  const names = useStrategyNames();
  const [offset, setOffset] = useState(0);
  const limit = 50;
  useEffect(() => setOffset(0), [filters, status]);
  const data = useQuery({
    queryKey: ["orders", "history", status, filters.symbol, offset],
    queryFn: () => api.get<{ orders: Order[]; total: number }>(`/api/orders${query({ status, symbol: filters.symbol, limit, offset })}`),
  });
  const rows = data.data?.orders ?? [];
  return (
    <>
      <ErrorBox error={data.error} />
      {rows.length === 0 ? (
        <Empty>{data.isLoading ? "Loading…" : "No orders match."}</Empty>
      ) : (
        <>
          <Table>
            <thead>
              <tr>
                <Th>Created (UTC)</Th>
                <Th>Symbol</Th>
                <Th>Side</Th>
                <Th>Type</Th>
                <Th>Strategy</Th>
                <Th align="right">Qty</Th>
                <Th>Status</Th>
                <Th>Rule</Th>
                <Th>Reason</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => (
                <tr key={o.id} className="hover:bg-surface-2">
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(o.created_ts)}</Td>
                  <Td className="whitespace-nowrap font-medium">{o.symbol}</Td>
                  <Td>
                    <Side side={o.side} />
                  </Td>
                  <Td className="text-ink-2">{o.order_type}</Td>
                  <Td className="whitespace-nowrap text-ink-2">{strategyLabel(o.strategy, names)}</Td>
                  <Td align="right">{qty(o.quantity)}</Td>
                  <Td>
                    <Tinted tone={STATUS_TONE[o.status]}>{o.status}</Tinted>
                  </Td>
                  <Td className="font-mono text-2xs text-ink-2">{o.reject_rule ?? ""}</Td>
                  <Td className="min-w-[18rem] text-ink-2">{o.status === "rejected" ? o.reject_reason : o.reason}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pager offset={offset} limit={limit} total={data.data?.total ?? 0} onChange={setOffset} />
        </>
      )}
    </>
  );
}
