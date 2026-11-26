// Wire format of GET /api/v1/snapshot (20_fastbot/src/deltabot/fastbot/dashboard.py::build_snapshot).
// Money and prices arrive as decimal strings and are parsed only for display.

export type Dec = string | number | null;
export type Side = "buy" | "sell";
export type KillState = "NORMAL" | "DAY_STOP" | "LOCKED" | "UNKNOWN" | string;
export type LivenessState = "running" | "stale" | "stopped" | "offline" | "unknown";

export interface SymbolHealth {
  product_id: number;
  contract_value?: Dec;
  tick_size?: Dec;
  mark: Dec;
  position_size: number | null;
  entry_price: Dec;
  stop_price: Dec;
  stop_order_id: number | null;
  open_orders: number;
  naked: boolean;
  last_bar_open_s: number | null;
  last_error: string | null;
}

export interface RiskConfig {
  risk_frac?: Dec;
  max_contracts?: number;
  leverage?: number;
  daily_stop?: Dec;
  flatten_at?: Dec;
  drawdown_lock?: Dec;
}

export interface Health {
  ts: number;
  demo?: boolean;
  mode: "dry" | "live" | string;
  strategy: string;
  equity_usd: Dec;
  kill_state: KillState;
  kill_flag: boolean;
  entries_enabled: boolean;
  stopped: boolean;
  note?: string;
  loops: number;
  poll_s?: number;
  risk?: RiskConfig;
  symbols: Record<string, SymbolHealth>;
}

export interface Guard {
  state: KillState;
  day: string | null;
  day_start_equity: Dec;
  peak_equity: Dec;
  last_equity: Dec;
  deposits_total: Dec;
  reason: string | null;
  flatten: boolean;
}

export interface OrderRow {
  cid: string;
  ts: number;
  symbol: string;
  side: Side | null;
  size: number | null;
  kind: string;
  limit_price: Dec;
  stop_price: Dec;
  exchange_id: number | null;
  state: string;
}

export interface TradeRow {
  id: number;
  symbol: string;
  side: Side;
  size: number;
  entry_ts: number;
  entry_price: Dec;
  exit_ts: number | null;
  exit_price: Dec;
  pnl_usd: Dec;
  reason: string | null;
}

export interface EventRow {
  ts: number;
  level: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL" | string;
  kind: string;
  data: Record<string, unknown>;
}

/** [open time s, open, high, low, close, volume] */
export type CandleRow = [number, Dec, Dec, Dec, Dec, Dec];

export interface Snapshot {
  schema: number;
  server_ts: number;
  demo: boolean;
  liveness: { state: LivenessState; age_s: number | null; label: string };
  health: Health | null;
  guard: Guard | null;
  equity: [number, string][];
  orders: OrderRow[];
  trades: TradeRow[];
  events: EventRow[];
  candles: Record<string, CandleRow[]>;
  kill_command: string;
}
