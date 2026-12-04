import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { PriceChart } from "../components/charts/PriceChart";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  Empty,
  ErrorBox,
  Field,
  Input,
  Loading,
  Notice,
  Panel,
  Segmented,
  Select,
  Side,
  Signed,
  Table,
  Tabs,
  Td,
  Th,
  Tinted,
  cx,
} from "../components/ui";
import { api, newClientOrderId, query } from "../lib/api";
import { decimalsForStep, money, pct, price, qty, simTime, strategyLabel } from "../lib/format";
import { useInstruments, useSettings, useStatus, useStrategies, useStrategyNames } from "../lib/queries";
import type { CandleResponse, FillMarker, IndicatorResponse, Order, OrderType, Position, Side as OrderSide } from "../lib/types";

const TIMEFRAMES = ["1h", "4h", "1D", "1W"] as const;
type Timeframe = (typeof TIMEFRAMES)[number];

function loadPrefs(): { symbol?: string; timeframe?: Timeframe; overlay?: string } {
  try {
    return JSON.parse(localStorage.getItem("ptl-terminal") ?? "{}");
  } catch {
    return {};
  }
}

const Divider = () => <span aria-hidden className="hidden h-4 w-px bg-line sm:block" />;

export function TerminalPage() {
  const instruments = useInstruments();
  const strategies = useStrategies();
  const settings = useSettings();
  const status = useStatus();
  const prefs = useMemo(loadPrefs, []);
  const enabled = useMemo(() => (instruments.data?.instruments ?? []).filter((i) => i.enabled && i.loaded), [instruments.data]);
  const [symbol, setSymbol] = useState<string>(prefs.symbol ?? "");
  const [timeframe, setTimeframe] = useState<Timeframe>(prefs.timeframe ?? "1h");
  const [overlay, setOverlay] = useState<string>(prefs.overlay ?? "ema_crossover");
  const [showSignals, setShowSignals] = useState(false);

  useEffect(() => {
    if (!enabled.length) return;
    if (!enabled.some((i) => i.symbol === symbol)) {
      const preferred = settings.data?.settings.ui.default_symbol;
      setSymbol(enabled.find((i) => i.symbol === preferred)?.symbol ?? enabled[0].symbol);
    }
  }, [enabled, symbol, settings.data]);

  useEffect(() => {
    try {
      localStorage.setItem("ptl-terminal", JSON.stringify({ symbol, timeframe, overlay }));
    } catch {
      /* storage unavailable */
    }
  }, [symbol, timeframe, overlay]);

  const candles = useQuery({
    queryKey: ["candles", symbol, timeframe],
    queryFn: () => api.get<CandleResponse>(`/api/market/${encodeURIComponent(symbol)}/candles${query({ timeframe, limit: 1500 })}`),
    enabled: Boolean(symbol),
  });
  const indicators = useQuery({
    queryKey: ["indicators", symbol, timeframe, overlay],
    queryFn: () => api.get<IndicatorResponse>(`/api/market/${encodeURIComponent(symbol)}/indicators${query({ strategy: overlay, timeframe, limit: 1500 })}`),
    enabled: Boolean(symbol) && overlay !== "none",
  });
  const markers = useQuery({
    queryKey: ["markers", symbol, timeframe],
    queryFn: () => api.get<{ markers: FillMarker[] }>(`/api/market/${encodeURIComponent(symbol)}/markers${query({ timeframe })}`),
    enabled: Boolean(symbol),
  });
  const positions = useQuery({ queryKey: ["positions"], queryFn: () => api.get<{ positions: Position[]; cash: number; equity: number }>("/api/positions") });

  const instrument = enabled.find((i) => i.symbol === symbol);
  const candleData = candles.data && candles.data.symbol === symbol && candles.data.timeframe === timeframe ? candles.data.bars : null;
  const indicatorData = overlay !== "none" && indicators.data?.strategy === overlay ? indicators.data : null;
  const symbolPositions = (positions.data?.positions ?? []).filter((p) => p.symbol === symbol);
  const lastClose = candleData?.[candleData.length - 1]?.close;

  if (instruments.isLoading) return <Loading />;
  if (instruments.error) return <ErrorBox error={instruments.error} />;
  if (!enabled.length) return <Empty>No instruments enabled. Turn one on in Settings, market data.</Empty>;

  return (
    <div className="flex flex-col gap-1 xl:grid xl:h-full xl:min-h-[600px] xl:grid-cols-[minmax(0,1fr)_17rem] xl:grid-rows-[minmax(0,1fr)_15rem]">
      <section className="flex h-[480px] min-w-0 flex-col border border-line bg-surface forced-border xl:h-auto">
        <div className="flex min-h-9 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-line px-2 py-1">
          <Select aria-label="Instrument" value={symbol} onChange={(e) => setSymbol(e.target.value)} className="h-7 w-36 font-medium">
            {enabled.map((i) => (
              <option key={i.symbol} value={i.symbol}>
                {i.symbol}
              </option>
            ))}
          </Select>
          {instrument && <span className="hidden max-w-56 truncate text-xs text-ink-3 2xl:inline">{instrument.name}</span>}
          <Divider />
          <Segmented ariaLabel="Timeframe" value={timeframe} onChange={setTimeframe} options={TIMEFRAMES.map((t) => ({ value: t, label: t }))} />
          <Divider />
          <Select aria-label="Indicator overlay" value={overlay} onChange={(e) => setOverlay(e.target.value)} className="h-7 w-44 text-xs">
            <option value="none">No indicators</option>
            {(strategies.data?.strategies ?? [])
              .filter((s) => s.plots.length > 0)
              .map((s) => (
                <option key={s.key} value={s.key}>
                  {s.name}
                </option>
              ))}
          </Select>
          <Checkbox checked={showSignals} onChange={setShowSignals} label={<span className="text-xs text-ink-2">Signals</span>} />
          {candles.data && (
            <span className="num ml-auto text-2xs text-ink-3" title="Last replayed bar. The chart never shows bars past the simulated time.">
              to {simTime(candles.data.visible_until)} UTC
            </span>
          )}
        </div>
        <div className="relative min-h-0 flex-1">
          {candles.error ? (
            <div className="p-3">
              <ErrorBox error={candles.error} />
            </div>
          ) : !candleData ? (
            <div className="grid h-full place-items-center">
              <Loading label="Loading chart…" />
            </div>
          ) : candleData.length === 0 ? (
            <div className="grid h-full place-items-center">
              <Empty>No bars replayed for {symbol} yet.</Empty>
            </div>
          ) : (
            <PriceChart
              candles={candleData}
              indicators={indicatorData}
              fills={markers.data?.markers ?? []}
              positions={symbolPositions}
              showSignals={showSignals}
              height="100%"
              resetKey={`${symbol}|${timeframe}`}
            />
          )}
        </div>
      </section>

      <OrderTicket
        symbol={symbol}
        qtyStep={instrument?.qty_step ?? 1}
        lastClose={lastClose}
        haltReason={status.data?.halted ? status.data.halt_reason : null}
      />

      <PositionsAndOrders account={positions.data} />
    </div>
  );
}

// ------------------------------------------------------------------------------ order ticket
function OrderTicket({ symbol, qtyStep, lastClose, haltReason }: { symbol: string; qtyStep: number; lastClose?: number; haltReason: string | null }) {
  const client = useQueryClient();
  const settings = useSettings();
  const costs = settings.data?.settings.costs;
  const risk = settings.data?.settings.risk;
  const [side, setSide] = useState<OrderSide>("buy");
  const [type, setType] = useState<OrderType>("market");
  const [quantity, setQuantity] = useState("1");
  const [limitPrice, setLimitPrice] = useState("");
  const [stopPrice, setStopPrice] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [clientOrderId, setClientOrderId] = useState(() => newClientOrderId());
  const [result, setResult] = useState<{ order: Order; duplicate: boolean } | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<{ order: Order; duplicate: boolean }>("/api/orders", body),
    onSuccess: (data) => {
      setResult(data);
      setClientOrderId(newClientOrderId()); // a new ticket gets a new idempotency key
      void client.invalidateQueries({ queryKey: ["orders"] });
      void client.invalidateQueries({ queryKey: ["overview"] });
    },
  });

  const q = Number(quantity);
  const refPrice = type === "limit" ? Number(limitPrice) : type === "stop" ? Number(stopPrice) : lastClose;
  const notional = Number.isFinite(q) && refPrice ? q * refPrice : null;
  const commission = notional !== null && costs ? costs.commission_fixed + (notional * costs.commission_pct) / 100 : null;
  const friction = notional !== null && costs && type !== "limit" ? (notional * (costs.spread_bps / 2 + costs.slippage_bps)) / 10_000 : 0;
  const digits = decimalsForStep(qtyStep);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    setLocalError(null);
    setResult(null);
    if (!Number.isFinite(q) || q <= 0) return setLocalError("Quantity must be greater than zero.");
    const steps = q / qtyStep;
    if (Math.abs(steps - Math.round(steps)) > 1e-6) return setLocalError(`Quantity must be a multiple of the lot size ${qtyStep}.`);
    const body: Record<string, unknown> = { client_order_id: clientOrderId, symbol, side, order_type: type, quantity: q };
    if (type === "limit") {
      if (!(Number(limitPrice) > 0)) return setLocalError("Enter a positive limit price.");
      body.limit_price = Number(limitPrice);
    }
    if (type === "stop") {
      if (!(Number(stopPrice) > 0)) return setLocalError("Enter a positive stop price.");
      body.stop_price = Number(stopPrice);
    }
    if (side === "buy") {
      if (stopLoss !== "") body.stop_loss_pct = Number(stopLoss);
      if (takeProfit !== "") body.take_profit_pct = Number(takeProfit);
    }
    submit.mutate(body);
  };

  return (
    <Panel title="Order" tools={<span className="text-2xs font-medium text-ink-2">{symbol}</span>} className="xl:row-span-2" bodyClass="overflow-auto p-3">
      <form onSubmit={onSubmit} className="space-y-3">
        {haltReason && <Notice tone="down">Halted ({haltReason}). New entries will be rejected.</Notice>}
        <div className="grid grid-cols-2 gap-1">
          {(["buy", "sell"] as const).map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={side === s}
              onClick={() => setSide(s)}
              className={cx(
                "h-8 rounded-sm border text-ui font-medium transition-colors",
                side === s ? (s === "buy" ? "border-up bg-up text-white" : "border-down bg-down text-white") : "border-line text-ink-2 hover:border-line-strong hover:text-ink",
              )}
            >
              {s === "buy" ? "Buy" : "Sell"}
            </button>
          ))}
        </div>
        <Segmented
          value={type}
          onChange={setType}
          ariaLabel="Order type"
          options={[
            { value: "market", label: "Market", title: "Fills at the next bar's open plus spread and slippage" },
            { value: "limit", label: "Limit", title: "Fills only if price trades through the limit" },
            { value: "stop", label: "Stop", title: "Becomes a market order when the stop price is touched" },
          ]}
        />
        <Field label={`Quantity · lot ${qty(qtyStep)}`} htmlFor="ticket-qty">
          <Input id="ticket-qty" type="number" inputMode="decimal" min={qtyStep} step={qtyStep} value={quantity} onChange={(e) => setQuantity(e.target.value)} required />
        </Field>
        {type === "limit" && (
          <Field label="Limit price" htmlFor="ticket-limit">
            <Input id="ticket-limit" type="number" inputMode="decimal" min={0} step="any" value={limitPrice} onChange={(e) => setLimitPrice(e.target.value)} placeholder={lastClose ? price(lastClose) : ""} />
          </Field>
        )}
        {type === "stop" && (
          <Field label="Stop price" htmlFor="ticket-stop">
            <Input id="ticket-stop" type="number" inputMode="decimal" min={0} step="any" value={stopPrice} onChange={(e) => setStopPrice(e.target.value)} placeholder={lastClose ? price(lastClose) : ""} />
          </Field>
        )}
        {side === "buy" && (
          <div className="grid grid-cols-2 gap-2">
            <Field label="Stop-loss %" htmlFor="ticket-sl">
              <Input id="ticket-sl" type="number" min={0} max={95} step="0.5" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} placeholder={`${risk?.default_stop_loss_pct ?? ""}`} title="Blank uses the default, 0 turns it off" />
            </Field>
            <Field label="Take-profit %" htmlFor="ticket-tp">
              <Input id="ticket-tp" type="number" min={0} max={1000} step="0.5" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} placeholder={`${risk?.default_take_profit_pct ?? ""}`} title="Blank uses the default, 0 turns it off" />
            </Field>
          </div>
        )}

        <dl className="space-y-0.5 border-t border-line pt-2 text-xs">
          <div className="flex justify-between">
            <dt className="text-ink-3">Ref. price</dt>
            <dd className="num text-ink">{price(refPrice)}</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-ink-3">Notional</dt>
            <dd className="num text-ink">{money(notional)}</dd>
          </div>
          <div className="flex justify-between" title="Commission plus half the spread and slippage. Market orders fill at the next bar's open, so the real fill can differ.">
            <dt className="text-ink-3">Est. costs</dt>
            <dd className="num text-ink">{commission === null ? "—" : money(commission + friction)}</dd>
          </div>
        </dl>

        {localError && <p className="text-xs text-down">{localError}</p>}
        <ErrorBox error={submit.error} title="Order not submitted" />
        <Button type="submit" variant={side} className="h-8 w-full" loading={submit.isPending} disabled={!symbol}>
          {side === "buy" ? "Buy" : "Sell"} {Number.isFinite(q) ? q.toFixed(digits) : ""} {symbol}
        </Button>

        {result && <OrderResult order={result.order} duplicate={result.duplicate} />}
      </form>
    </Panel>
  );
}

function OrderResult({ order, duplicate }: { order: Order; duplicate: boolean }) {
  if (order.status === "rejected") {
    return (
      <Notice tone="down">
        <span className="text-down">Rejected · {order.reject_rule}.</span> {order.reject_reason}
      </Notice>
    );
  }
  return (
    <Notice tone={duplicate ? "warn" : "up"}>
      {duplicate ? "Duplicate ignored, showing the original order. " : "Accepted. "}
      Status <span className="text-ink">{order.status}</span>
      {order.status === "pending" && order.order_type === "market" && ", fills at the next bar's open."}
      {order.status === "pending" && order.order_type !== "market" && ", waits for its price on a later bar."}
    </Notice>
  );
}

// ------------------------------------------------------------------------------ positions & orders
function PositionsAndOrders({ account }: { account?: { cash: number; equity: number } }) {
  const client = useQueryClient();
  const names = useStrategyNames();
  const [tab, setTab] = useState<"positions" | "pending" | "orders">("positions");
  const [confirmAll, setConfirmAll] = useState(false);
  const positions = useQuery({ queryKey: ["positions"], queryFn: () => api.get<{ positions: Position[]; cash: number; equity: number }>("/api/positions") });
  const pending = useQuery({ queryKey: ["orders", "pending"], queryFn: () => api.get<{ orders: Order[]; total: number }>("/api/orders?status=pending&limit=200") });
  const recent = useQuery({ queryKey: ["orders", "recent"], queryFn: () => api.get<{ orders: Order[]; total: number }>("/api/orders?limit=100"), enabled: tab === "orders" });

  const refresh = () => {
    for (const key of ["orders", "positions", "overview"]) void client.invalidateQueries({ queryKey: [key] });
  };
  const close = useMutation({
    mutationFn: (p: Position) => api.post<{ order: Order }>("/api/positions/close", { client_order_id: newClientOrderId("close"), symbol: p.symbol, strategy: p.strategy }),
    onSuccess: refresh,
  });
  const closeAll = useMutation({ mutationFn: () => api.post<{ results: unknown[] }>("/api/positions/close-all"), onSuccess: () => (refresh(), setConfirmAll(false)) });
  const cancel = useMutation({ mutationFn: (id: string) => api.del<{ order: Order }>(`/api/orders/${id}`), onSuccess: refresh });

  const positionRows = positions.data?.positions ?? [];
  const pendingRows = pending.data?.orders ?? [];
  const unrealized = positionRows.reduce((sum, p) => sum + p.unrealized_pnl, 0);

  return (
    <Panel
      bodyClass="overflow-auto"
      className="min-h-60"
      title={
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "positions", label: `Positions ${positionRows.length}` },
            { value: "pending", label: `Pending ${pendingRows.length}` },
            { value: "orders", label: "Order log" },
          ]}
        />
      }
      tools={
        <>
          {account && (
            <span className="num mr-2 flex gap-3 text-2xs text-ink-3">
              <span>
                Equity <span className="text-ink">{money(account.equity)}</span>
              </span>
              <span>
                Cash <span className="text-ink">{money(account.cash)}</span>
              </span>
              <span>
                Unrealized <Signed value={unrealized}>{money(unrealized, { sign: true })}</Signed>
              </span>
            </span>
          )}
          {tab === "positions" && positionRows.length > 0 && (
            <Button size="sm" variant="danger" onClick={() => setConfirmAll(true)}>
              Close all
            </Button>
          )}
        </>
      }
    >
      {(close.error ?? cancel.error) ? (
        <div className="p-2">
          <ErrorBox error={close.error ?? cancel.error} title="Action failed" />
        </div>
      ) : null}
      {tab === "positions" &&
        (positionRows.length === 0 ? (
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
                <Th align="right">Unrealized</Th>
                <Th align="right">SL</Th>
                <Th align="right">TP</Th>
                <Th>Opened (UTC)</Th>
                <Th />
              </tr>
            </thead>
            <tbody>
              {positionRows.map((p) => (
                <tr key={`${p.symbol}-${p.strategy}`} className="hover:bg-surface-2">
                  <Td className="whitespace-nowrap font-medium">{p.symbol}</Td>
                  <Td className="whitespace-nowrap text-ink-2">{p.strategy_name}</Td>
                  <Td align="right">{qty(p.quantity)}</Td>
                  <Td align="right">{price(p.avg_price)}</Td>
                  <Td align="right">{price(p.last_price)}</Td>
                  <Td align="right">
                    <Signed value={p.unrealized_pnl}>
                      {money(p.unrealized_pnl, { sign: true })} <span className="text-2xs">{pct(p.unrealized_pct, { sign: true })}</span>
                    </Signed>
                  </Td>
                  <Td align="right">{price(p.stop_loss)}</Td>
                  <Td align="right">{price(p.take_profit)}</Td>
                  <Td className="num whitespace-nowrap text-ink-2">{simTime(p.opened_ts)}</Td>
                  <Td align="right" className="py-1">
                    <Button size="sm" loading={close.isPending && close.variables?.symbol === p.symbol && close.variables?.strategy === p.strategy} onClick={() => close.mutate(p)}>
                      Close
                    </Button>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        ))}
      {tab === "pending" &&
        (pendingRows.length === 0 ? (
          <Empty>No pending orders.</Empty>
        ) : (
          <OrderTable orders={pendingRows} names={names} onCancel={(id) => cancel.mutate(id)} cancelling={cancel.isPending ? cancel.variables : undefined} />
        ))}
      {tab === "orders" && (recent.isLoading ? <Loading /> : <OrderTable orders={recent.data?.orders ?? []} names={names} />)}

      <ConfirmDialog
        open={confirmAll}
        onClose={() => setConfirmAll(false)}
        title="Close all positions"
        confirmLabel="Close all"
        danger
        loading={closeAll.isPending}
        error={closeAll.error}
        onConfirm={() => closeAll.mutate()}
      >
        <p>Sends a market sell for every open position. Each fills at its instrument's next bar open.</p>
      </ConfirmDialog>
    </Panel>
  );
}

const STATUS_TONE = { filled: "neutral", rejected: "down", cancelled: "muted", pending: "warn" } as const;

function OrderTable({ orders, names, onCancel, cancelling }: { orders: Order[]; names: Record<string, string>; onCancel?: (id: string) => void; cancelling?: string }) {
  if (!orders.length) return <Empty>No orders yet.</Empty>;
  return (
    <Table>
      <thead>
        <tr>
          <Th>Created (UTC)</Th>
          <Th>Symbol</Th>
          <Th>Side</Th>
          <Th>Type</Th>
          <Th align="right">Qty</Th>
          <Th align="right">Limit / stop</Th>
          <Th>Source</Th>
          <Th>Status</Th>
          <Th align="right">Fill</Th>
          <Th>Details</Th>
          {onCancel && <Th />}
        </tr>
      </thead>
      <tbody>
        {orders.map((o) => (
          <tr key={o.id} className="hover:bg-surface-2">
            <Td className="num whitespace-nowrap text-ink-2">{simTime(o.created_ts)}</Td>
            <Td className="whitespace-nowrap font-medium">{o.symbol}</Td>
            <Td>
              <Side side={o.side} />
            </Td>
            <Td className="text-ink-2">{o.order_type}</Td>
            <Td align="right">{qty(o.quantity)}</Td>
            <Td align="right">{price(o.limit_price ?? o.stop_price)}</Td>
            <Td className="whitespace-nowrap text-ink-2">{o.source === "strategy" ? strategyLabel(o.strategy, names) : o.source === "risk" ? "Risk exit" : "Manual"}</Td>
            <Td>
              <Tinted tone={STATUS_TONE[o.status]}>{o.status}</Tinted>
            </Td>
            <Td align="right">{o.fill_price ? price(o.fill_price) : "—"}</Td>
            <Td className="max-w-[26rem] truncate text-ink-2" title={o.reject_reason ?? o.reason}>
              {o.status === "rejected" ? `${o.reject_rule}: ${o.reject_reason}` : o.reason}
            </Td>
            {onCancel && (
              <Td align="right" className="py-1">
                <Button size="sm" loading={cancelling === o.id} onClick={() => onCancel(o.id)}>
                  Cancel
                </Button>
              </Td>
            )}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
