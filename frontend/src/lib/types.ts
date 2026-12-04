// Types mirroring the FastAPI responses (backend/app/api/routes).

export type Side = "buy" | "sell";
export type OrderType = "market" | "limit" | "stop";
export type OrderStatus = "pending" | "filled" | "cancelled" | "rejected";
export type SimStatusValue = "idle" | "running" | "paused" | "halted" | "completed";

export interface Account {
  initial_balance: number;
  cash: number;
  equity: number;
  positions_value: number;
  realized_pnl: number;
  unrealized_pnl: number;
  total_pnl: number;
  total_return_pct: number;
  total_commission: number;
  buying_power: number;
  reserved_for_orders: number;
  leverage: number;
  peak_equity: number;
}

export interface Performance {
  closed_trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number | null;
  profit_factor: number | null;
  profit_factor_infinite: boolean;
  avg_trade: number | null;
  max_drawdown_pct: number | null;
  current_drawdown_pct: number | null;
  sharpe: number | null;
  total_return_pct: number | null;
  snapshots: number;
}

export interface Position {
  symbol: string;
  strategy: string;
  strategy_name: string;
  quantity: number;
  avg_price: number;
  last_price: number;
  market_value: number;
  unrealized_pnl: number;
  unrealized_pct: number;
  stop_loss: number | null;
  take_profit: number | null;
  opened_ts: number;
  opened_iso: string;
}

export interface FeedSummary {
  mode: string;
  connection: string;
  faults_active: boolean;
  stale_symbols: string[];
}

export interface SimStatus {
  status: SimStatusValue;
  cursor_ts: number | null;
  cursor_iso: string | null;
  start_ts: number;
  start_iso: string | null;
  end_ts: number | null;
  end_iso: string | null;
  next_ts: number | null;
  progress_pct: number;
  steps_processed: number;
  remaining_steps: number;
  seconds_per_bar: number;
  last_step_ms: number;
  halted: boolean;
  halt_reason: string | null;
  daily_halt: boolean;
  day_key: string | null;
  day_start_equity: number | null;
  day_order_count: number;
  symbols: string[];
  active_strategies: string[];
  feed: FeedSummary;
}

export interface Transaction {
  id: string;
  order_id: string;
  symbol: string;
  strategy: string;
  side: Side;
  quantity: number;
  price: number;
  notional: number;
  commission: number;
  spread_cost: number;
  slippage_cost: number;
  realized_pnl: number;
  cash_after: number;
  position_after: number;
  ts: number;
  created_at: string;
  reason: string;
  order_type?: OrderType;
  source?: string;
  limit_price?: number | null;
  stop_price?: number | null;
  order_reason?: string;
  client_order_id?: string;
  signal_id?: string | null;
  time_iso?: string;
}

export interface Overview {
  account: Account;
  performance: Performance;
  positions: Position[];
  pending_orders_count: number;
  simulation: SimStatus;
  recent_transactions: Transaction[];
}

export interface EquityPoint {
  time: number;
  equity: number;
  cash: number;
  drawdown: number;
  realized_pnl: number;
  unrealized_pnl: number;
}

export interface Order {
  id: string;
  client_order_id: string;
  symbol: string;
  strategy: string;
  source: string;
  side: Side;
  order_type: OrderType;
  quantity: number;
  created_ts: number;
  created_at: string;
  limit_price: number | null;
  stop_price: number | null;
  stop_loss_pct: number | null;
  take_profit_pct: number | null;
  status: OrderStatus;
  filled_ts: number | null;
  fill_price: number | null;
  filled_quantity: number;
  commission: number;
  reason: string;
  reject_reason: string | null;
  reject_rule: string | null;
  signal_id: string | null;
  updated_at: string;
  created_iso: string | null;
  filled_iso: string | null;
}

export interface ValidationReport {
  rows_in: number;
  rows_out: number;
  dropped_bad_timestamp: number;
  dropped_non_numeric: number;
  dropped_non_positive: number;
  dropped_inconsistent_ohlc: number;
  dropped_duplicates: number;
  reordered: boolean;
  inferred_timeframe_seconds: number | null;
  gaps: number;
  max_gap_seconds: number;
  first_ts: number | null;
  last_ts: number | null;
  warnings: string[];
  dropped_total: number;
}

export interface Instrument {
  symbol: string;
  name: string;
  asset_class: string;
  timeframe: string;
  timeframe_seconds: number;
  source: string;
  file_name: string;
  qty_step: number;
  enabled: boolean;
  description: string;
  loaded: boolean;
  bars: number;
  first_ts: number | null;
  last_ts: number | null;
  first_iso: string | null;
  last_iso: string | null;
  validation: ValidationReport | null;
  error?: string | null;
}

export interface FeedSymbolState {
  symbol: string;
  end_ts: number;
  status: string;
  last_bar_ts: number | null;
  bars_received: number;
  bars_invalid: number;
  bars_missing: number;
  bars_delayed: number;
  bars_discarded: number;
  consecutive_missing: number;
  last_issue: string | null;
  last_issue_ts: number | null;
  last_bar_iso: string | null;
  last_issue_iso: string | null;
}

export interface MarketStatus {
  mode: string;
  connection: string;
  faults: { missing_pct: number; delayed_pct: number; invalid_pct: number; stale_after_bars: number };
  symbols: FeedSymbolState[];
}

export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface CandleResponse {
  symbol: string;
  name: string;
  timeframe: string;
  base_timeframe: string;
  qty_step: number;
  visible_until: number;
  bars: Candle[];
}

export interface IndicatorPlot {
  column: string;
  label: string;
  pane: "price" | "lower";
  kind: "line" | "histogram";
  color: string;
  data: { time: number; value: number }[];
}

export interface IndicatorResponse {
  strategy: string;
  name: string;
  params?: Record<string, number>;
  plots: IndicatorPlot[];
  levels: { value: number; label: string }[];
  signals: { time: number; action: Side }[];
}

export interface FillMarker {
  time: number;
  side: Side;
  price: number;
  quantity: number;
  strategy: string;
  reason: string;
}

export interface ParamSpec {
  name: string;
  label: string;
  kind: "int" | "float";
  default: number;
  minimum: number;
  maximum: number;
  step: number;
  description: string;
}

export interface StrategyConfig {
  enabled: boolean;
  params: Record<string, number>;
  symbols: string[];
  allocation_pct: number;
  stop_loss_pct: number | null;
  take_profit_pct: number | null;
  updated_at: string | null;
}

export interface StrategyInfo {
  key: string;
  name: string;
  summary: string;
  methodology: string;
  signal_mode: "event" | "level";
  params_spec: ParamSpec[];
  default_params: Record<string, number>;
  default_stop_loss_pct: number | null;
  default_take_profit_pct: number | null;
  pine_strategy_file: string | null;
  pine_indicator_file: string | null;
  plots: { column: string; label: string; pane: string; kind: string }[];
  config: StrategyConfig;
  effective_stop_loss_pct: number;
  effective_take_profit_pct: number;
}

export interface StrategyPerformance {
  key: string;
  name: string;
  trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number | null;
  net_pnl: number;
  gross_profit: number;
  gross_loss: number;
  profit_factor: number | null;
  profit_factor_infinite: boolean;
  avg_trade: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  avg_return_pct: number | null;
  best_trade: number | null;
  worst_trade: number | null;
  expectancy: number | null;
  open_positions: number;
  unrealized_pnl: number;
  total_pnl: number;
  signals_total: number;
  signals_order_created: number;
  signals_rejected: number;
  signals_ignored: number;
  last_trade_exit: string | null;
}

export interface Signal {
  id: string;
  ts: number;
  symbol: string;
  strategy: string;
  action: Side;
  price: number;
  explanation: string;
  outcome: string;
  outcome_detail: string | null;
  order_id: string | null;
  created_at: string;
  time_iso: string;
}

export interface Trade {
  id: string;
  symbol: string;
  strategy: string;
  quantity: number;
  entry_price: number;
  exit_price: number;
  entry_ts: number;
  exit_ts: number;
  gross_pnl: number;
  commission: number;
  net_pnl: number;
  return_pct: number;
  exit_reason: string;
  entry_iso?: string;
  exit_iso?: string;
}

export interface LogEntry {
  id?: number;
  created_at: string;
  level: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL";
  category: string;
  message: string;
  context: Record<string, unknown> | null;
}

export interface LogsResponse {
  logs: LogEntry[];
  counts: Record<string, number>;
  categories: string[];
}

export interface SimulationSettings {
  initial_balance: number;
  seconds_per_bar: number;
  start_date: string | null;
  fault_missing_pct: number;
  fault_delayed_pct: number;
  fault_invalid_pct: number;
  fault_seed: number;
  stale_after_bars: number;
}

export interface CostSettings {
  commission_pct: number;
  commission_fixed: number;
  spread_bps: number;
  slippage_bps: number;
}

export interface RiskSettings {
  max_position_pct: number;
  max_position_value: number;
  max_open_positions: number;
  default_stop_loss_pct: number;
  default_take_profit_pct: number;
  max_daily_loss_pct: number;
  max_drawdown_pct: number;
  max_orders_per_day: number;
  min_order_value: number;
  max_order_value: number;
  allow_leverage: boolean;
  max_leverage: number;
  session_enabled: boolean;
  session_start: string;
  session_end: string;
  session_days: number[];
  session_timezone: string;
}

export interface UiSettings {
  theme: "charcoal" | "midnight" | "light";
  density: "comfortable" | "compact";
  reduce_motion: boolean;
  default_symbol: string | null;
  default_timeframe: string;
}

export interface AllSettings {
  simulation: SimulationSettings;
  costs: CostSettings;
  risk: RiskSettings;
  ui: UiSettings;
}

export interface SettingsResponse {
  settings: AllSettings;
  info: {
    version: string;
    environment: string;
    bind_host: string;
    port: number;
    database_file: string;
    cors_origins: string[];
  };
}

export interface Meta {
  name: string;
  version: string;
  environment: string;
  mode: string;
  disclaimer: string;
  schema_version: number;
}

export interface DatabaseInfo {
  file: string;
  size_bytes: number;
  schema_version: number;
  tables: Record<string, number>;
  backups: { name: string; size_bytes: number; created_at: string }[];
}

export interface PineScriptRef {
  strategy: string;
  strategy_name: string;
  kind: "strategy" | "indicator";
  path: string;
}

export interface Metrics {
  start_equity?: number;
  end_equity?: number;
  total_return_pct: number | null;
  cagr_pct: number | null;
  max_drawdown_pct: number | null;
  volatility_pct: number | null;
  sharpe: number | null;
  sortino: number | null;
  calmar: number | null;
  days?: number;
  bars?: number;
  trades?: number;
  wins?: number;
  losses?: number;
  win_rate_pct?: number | null;
  net_pnl?: number;
  gross_profit?: number;
  gross_loss?: number;
  profit_factor?: number | null;
  profit_factor_infinite?: boolean;
  avg_trade?: number | null;
  avg_win?: number | null;
  avg_loss?: number | null;
  avg_return_pct?: number | null;
  best_trade?: number | null;
  worst_trade?: number | null;
  expectancy?: number | null;
  exposure_pct?: number;
  open_positions_at_end?: number;
  unrealized_pnl_at_end?: number;
  total_commission?: number;
  fills?: number;
  signals?: number;
  rejected_orders?: number;
  benchmark_return_pct?: number | null;
  excess_return_pct?: number | null;
  start?: string | null;
  end?: string | null;
}

export interface BacktestCurvePoint {
  time: number;
  equity: number;
  benchmark: number;
  drawdown: number;
  benchmark_drawdown: number;
}

export interface BacktestConfig {
  name: string | null;
  symbols: string[];
  strategies: { key: string; params: Record<string, number> | null; allocation_pct: number; stop_loss_pct: number | null; take_profit_pct: number | null }[];
  start_date: string;
  end_date: string;
  initial_balance: number;
  commission_pct: number;
  commission_fixed: number;
  spread_bps: number;
  slippage_bps: number;
  apply_risk_rules: boolean;
  oos_pct: number;
}

export interface BacktestResult {
  id: string;
  name: string;
  created_at?: string;
  config: BacktestConfig;
  metrics: Metrics;
  in_sample: Metrics | null;
  out_of_sample: Metrics | null;
  benchmark: { overall: Metrics; in_sample: Metrics | null; out_of_sample: Metrics | null };
  split_time: number | null;
  per_strategy: Record<string, Metrics & { name: string; open_positions: number; unrealized_pnl: number }>;
  curve: BacktestCurvePoint[];
  trades: Trade[];
  rejections: { by_rule: Record<string, number>; samples: { time: string; symbol: string; strategy: string; rule: string; reason: string }[] };
  signal_outcomes: Record<string, number>;
  orders: number;
  warnings: string[];
  symbols_used: string[];
  bars_processed: number;
  duration_ms: number;
}

export interface BacktestSummary {
  id: string;
  created_at: string;
  name: string;
  config: BacktestConfig;
  metrics: Metrics;
}

export interface TransactionDetail {
  transaction: Transaction;
  order: Order | null;
  signal: Signal | null;
}

export interface LiveStep {
  cursor_ts: number;
  cursor_iso: string;
  status: SimStatusValue;
  equity: number;
  cash: number;
  realized_pnl: number;
  unrealized_pnl: number;
  drawdown_pct: number;
  positions: number;
  pending_orders: number;
  progress_pct: number;
  steps_processed: number;
  prices: Record<string, number>;
  changes: { orders: number; fills: number; trades: number; signals: number };
}
