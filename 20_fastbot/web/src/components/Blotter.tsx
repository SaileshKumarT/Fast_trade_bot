import { useMemo, useState } from "react";
import type { EventRow, OrderRow, TradeRow } from "../api/types";
import { DASH, fmtDateTime, fmtDuration, fmtNum, fmtPct, fmtPrice, fmtTime, fmtUsd, num, shortCid, sign, type TimeZoneMode } from "../lib/format";
import type { PositionView } from "../lib/metrics";
import type { SymbolModel } from "../lib/model";
import type { Tab } from "../hooks/usePrefs";
import { type Column, DataTable } from "./DataTable";
import { Icon } from "./Icon";

const LEVEL_CLS: Record<string, string> = { INFO: "info", WARNING: "warn", ERROR: "bad", CRITICAL: "bad", DEBUG: "" };
const STATE_CLS: Record<string, string> = {
  closed: "ok", filled: "ok", open: "info", pending: "info", sent: "info", dry: "", intent: "warn",
  error: "bad", rejected: "bad", cancelled: "", already_flat: "",
};

function Copy({ text, label }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <span
      className="copyable mono"
      title={`${text} (click to copy)`}
      onClick={(e) => {
        e.stopPropagation();
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1200);
        });
      }}
    >
      {done ? "copied" : label ?? text}
    </span>
  );
}

function StopBar({ p }: { p: PositionView }) {
  // How far the mark sits between stop (0) and entry (1) and beyond: a quick read of "how safe is this".
  if (p.stop === null || p.entry === null || p.mark === null || p.entry === p.stop) return null;
  const f = (p.mark - p.stop) / (p.entry - p.stop);
  const w = Math.max(0, Math.min(1, f / 2));
  const color = f < 0.35 ? "var(--down)" : f < 1 ? "var(--warn)" : "var(--up)";
  return <span className="bar-mini" title="Mark between stop (left) and 2× entry distance (right)"><i style={{ left: 0, width: `${w * 100}%`, background: color }} /></span>;
}

function Positions({ models, tz, onSelect }: { models: SymbolModel[]; tz: TimeZoneMode; onSelect: (s: string) => void }) {
  const rows = models.filter((m) => m.position);
  const cols: Column<SymbolModel>[] = [
    { key: "sym", label: "Symbol", render: (m) => <button className="tick" style={{ padding: 0 }} onClick={() => onSelect(m.symbol)}><b>{m.symbol}</b></button>, sort: (m) => m.symbol },
    { key: "side", label: "Side", render: (m) => <span className={`chip ${m.position!.side}`}>{m.position!.side}</span> },
    { key: "size", label: "Contracts", align: "r", render: (m) => <span className="num">{m.position!.size}</span>, sort: (m) => m.position!.size },
    { key: "entry", label: "Entry", align: "r", render: (m) => <span className="num">{fmtPrice(m.position!.entry, m.tick ?? undefined)}</span> },
    { key: "mark", label: "Mark", align: "r", render: (m) => <span className="num">{fmtPrice(m.mark, m.tick ?? undefined)}</span> },
    { key: "upnl", label: "Unrealised", align: "r", sort: (m) => m.position!.upnl, render: (m) => (
      <span className={`num ${sign(m.position!.upnl)}`}>{fmtUsd(m.position!.upnl, 3, true)} <span className="muted">{fmtPct(m.position!.upnlPct)}</span></span>
    ) },
    { key: "stop", label: "Stop (mark-trig.)", align: "r", render: (m) => <span className="num down">{fmtPrice(m.position!.stop, m.tick ?? undefined)}</span> },
    { key: "dist", label: "To stop", align: "r", sort: (m) => m.position!.stopDistPct, render: (m) => (
      <span className="num">{fmtPct(m.position!.stopDistPct, 2, false)} <StopBar p={m.position!} /></span>
    ) },
    { key: "risk", label: "If stopped", align: "r", title: "PnL vs entry if the stop fills at its price", render: (m) => <span className={`num ${sign(m.position!.stopPnl)}`}>{fmtUsd(m.position!.stopPnl, 3, true)}</span> },
    { key: "prot", label: "Protection", render: (m) => m.position!.naked
      ? <span className="chip bad"><Icon name="alert" size={11} />&nbsp;naked</span>
      : <span className="chip ok" title={`Exchange stop order #${m.health.stop_order_id ?? "?"}: reduce-only, mark-price trigger`}><Icon name="shieldCheck" size={11} />&nbsp;protected</span> },
    { key: "bar", label: "Last bar", render: (m) => <span className="num muted">{fmtTime(m.health.last_bar_open_s, tz)}</span> },
  ];
  return (
    <DataTable
      label="Open positions"
      rows={rows}
      columns={cols}
      rowKey={(m) => m.symbol}
      empty={<><b>Flat</b>No open positions. Every position the bot opens carries an exchange-side, reduce-only stop.</>}
    />
  );
}

function Orders({ orders, tz, q }: { orders: OrderRow[]; tz: TimeZoneMode; q: string }) {
  const rows = useMemo(() => orders.filter((o) => !q || `${o.cid} ${o.symbol} ${o.kind} ${o.state} ${o.side} ${o.exchange_id ?? ""}`.toLowerCase().includes(q)), [orders, q]);
  const cols: Column<OrderRow>[] = [
    { key: "ts", label: "Time", render: (o) => <span className="num muted">{fmtDateTime(o.ts, tz)}</span>, sort: (o) => o.ts },
    { key: "sym", label: "Symbol", render: (o) => <b>{o.symbol}</b>, sort: (o) => o.symbol },
    { key: "kind", label: "Type", render: (o) => <span className="chip">{o.kind.replace("_", " ")}</span>, sort: (o) => o.kind },
    { key: "side", label: "Side", render: (o) => (o.side ? <span className={`chip ${o.side}`}>{o.side}</span> : DASH) },
    { key: "size", label: "Qty", align: "r", render: (o) => <span className="num">{o.size ?? DASH}</span> },
    { key: "limit", label: "Limit", align: "r", render: (o) => <span className="num">{fmtNum(o.limit_price, tickOf(o.limit_price))}</span> },
    { key: "stop", label: "Stop", align: "r", render: (o) => <span className="num">{fmtNum(o.stop_price, tickOf(o.stop_price))}</span> },
    { key: "state", label: "Status", render: (o) => <span className={`chip ${STATE_CLS[o.state] ?? ""}`}>{o.state.replace("_", " ")}</span>, sort: (o) => o.state },
    { key: "cid", label: "Client id", render: (o) => <Copy text={o.cid} label={shortCid(o.cid)} /> },
    { key: "xid", label: "Exchange id", align: "r", render: (o) => (o.exchange_id ? <Copy text={String(o.exchange_id)} /> : <span className="muted">{DASH}</span>) },
  ];
  return (
    <DataTable
      label="Orders"
      rows={rows}
      columns={cols}
      rowKey={(o) => o.cid}
      initialSort={{ key: "ts", dir: -1 }}
      empty={<><b>No orders{q ? " match" : " yet"}</b>Each order's client id is journaled before it is sent, so this list survives crashes.</>}
    />
  );
}

function tickOf(v: unknown): number {
  const s = typeof v === "string" ? v : "";
  const frac = s.split(".")[1];
  return frac ? Math.min(4, frac.replace(/0+$/, "").length || 2) : 2;
}

function Trades({ trades, tz, q }: { trades: TradeRow[]; tz: TimeZoneMode; q: string }) {
  const rows = useMemo(() => trades.filter((t) => !q || `${t.id} ${t.symbol} ${t.side} ${t.reason ?? ""}`.toLowerCase().includes(q)), [trades, q]);
  const total = rows.reduce((a, t) => a + (num(t.pnl_usd) ?? 0), 0);
  const closed = rows.filter((t) => t.exit_ts !== null).length;
  const cols: Column<TradeRow>[] = [
    { key: "id", label: "#", render: (t) => <span className="num muted">{t.id}</span>, sort: (t) => t.id },
    { key: "sym", label: "Symbol", render: (t) => <b>{t.symbol}</b>, sort: (t) => t.symbol },
    { key: "side", label: "Side", render: (t) => <span className={`chip ${t.side === "buy" ? "long" : "short"}`}>{t.side === "buy" ? "long" : "short"}</span> },
    { key: "in", label: "Opened", render: (t) => <span className="num muted">{fmtDateTime(t.entry_ts, tz)}</span>, sort: (t) => t.entry_ts },
    { key: "ep", label: "Entry", align: "r", render: (t) => <span className="num">{fmtNum(t.entry_price, tickOf(t.entry_price))}</span> },
    { key: "xp", label: "Exit", align: "r", render: (t) => <span className="num">{t.exit_ts ? fmtNum(t.exit_price, tickOf(t.exit_price)) : <span className="chip info">open</span>}</span> },
    { key: "hold", label: "Held", align: "r", render: (t) => <span className="num muted">{t.exit_ts ? fmtDuration(t.exit_ts - t.entry_ts) : DASH}</span>, sort: (t) => (t.exit_ts ? t.exit_ts - t.entry_ts : null) },
    { key: "pnl", label: "P&L", align: "r", render: (t) => <span className={`num ${sign(num(t.pnl_usd))}`}>{fmtUsd(t.pnl_usd, 3, true)}</span>, sort: (t) => num(t.pnl_usd) },
    { key: "why", label: "Exit reason", render: (t) => <span className="dim">{t.reason ?? DASH}</span>, sort: (t) => t.reason },
  ];
  return (
    <DataTable
      label="Trades"
      rows={rows}
      columns={cols}
      rowKey={(t) => String(t.id)}
      initialSort={{ key: "in", dir: -1 }}
      footer={rows.length ? (
        <tr>
          <td colSpan={7} className="muted">{closed} closed · {rows.length - closed} open</td>
          <td className={`r num ${sign(total)}`}>{fmtUsd(total, 3, true)}</td>
          <td />
        </tr>
      ) : undefined}
      empty={<><b>No trades{q ? " match" : " yet"}</b>Round trips appear here with entry, exit, hold time and realised P&amp;L.</>}
    />
  );
}

function Journal({ events, tz, q, level }: { events: EventRow[]; tz: TimeZoneMode; q: string; level: string }) {
  const rows = useMemo(() => events.filter((e) => {
    if (level === "warn" && !["WARNING", "ERROR", "CRITICAL"].includes(e.level)) return false;
    if (level === "error" && !["ERROR", "CRITICAL"].includes(e.level)) return false;
    return !q || `${e.kind} ${e.level} ${JSON.stringify(e.data)}`.toLowerCase().includes(q);
  }), [events, q, level]);
  const cols: Column<EventRow>[] = [
    { key: "ts", label: "Time", render: (e) => <span className="num muted">{fmtDateTime(e.ts, tz)}</span>, sort: (e) => e.ts },
    { key: "lvl", label: "Level", render: (e) => <span className={`chip ${LEVEL_CLS[e.level] ?? ""}`}>{e.level}</span>, sort: (e) => e.level },
    { key: "kind", label: "Event", render: (e) => <span className="mono">{e.kind}</span>, sort: (e) => e.kind },
    { key: "sum", label: "Details", render: (e) => <span className="dim">{summary(e.data)}</span> },
  ];
  return (
    <DataTable
      label="Event journal"
      rows={rows}
      columns={cols}
      rowKey={(e) => `${e.ts}|${e.kind}|${JSON.stringify(e.data)}`}
      initialSort={{ key: "ts", dir: -1 }}
      expand={(e) => <pre className="json">{JSON.stringify(e.data, null, 2)}</pre>}
      empty={<><b>No events{q || level !== "all" ? " match" : ""}</b>The bot's append-only journal: startup, signals, writes, errors.</>}
    />
  );
}

function summary(d: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const [k, v] of Object.entries(d)) {
    if (v === null || v === undefined || k === "demo") continue;
    const s = typeof v === "object" ? (Array.isArray(v) ? v.join(",") : "{…}") : String(v);
    parts.push(`${k}=${s.length > 40 ? `${s.slice(0, 38)}…` : s}`);
    if (parts.length >= 5) break;
  }
  return parts.join("  ");
}

export function Blotter({ tab, onTab, models, orders, trades, events, tz, onSelect, filterRef }: {
  tab: Tab;
  onTab: (t: Tab) => void;
  models: SymbolModel[];
  orders: OrderRow[];
  trades: TradeRow[];
  events: EventRow[];
  tz: TimeZoneMode;
  onSelect: (s: string) => void;
  filterRef: React.RefObject<HTMLInputElement>;
}) {
  const [q, setQ] = useState("");
  const [level, setLevel] = useState("all");
  const ql = q.trim().toLowerCase();
  const errors = events.filter((e) => e.level === "ERROR" || e.level === "CRITICAL").length;
  const tabs: { id: Tab; label: string; count: number; alert?: boolean }[] = [
    { id: "positions", label: "Positions", count: models.filter((m) => m.position).length, alert: models.some((m) => m.position?.naked) },
    { id: "orders", label: "Orders", count: orders.length },
    { id: "trades", label: "Trades", count: trades.length },
    { id: "journal", label: "Journal", count: events.length, alert: errors > 0 },
  ];
  return (
    <section className="panel blotter" aria-label="Blotter">
      <div className="tabs" role="tablist">
        {tabs.map((t, i) => (
          <button key={t.id} role="tab" className="tab" aria-selected={tab === t.id} onClick={() => onTab(t.id)} title={`${t.label} (${i + 1})`}>
            {t.label} <span className={`count ${t.alert ? "alert" : ""}`}>{t.count}</span>
          </button>
        ))}
        {tab !== "positions" ? (
          <div className="filters">
            {tab === "journal" ? (
              <select className="select" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Level filter">
                <option value="all">All levels</option>
                <option value="warn">Warnings +</option>
                <option value="error">Errors only</option>
              </select>
            ) : null}
            <input ref={filterRef} className="filter-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Filter ${tab}…  (f)`} aria-label={`Filter ${tab}`} />
          </div>
        ) : null}
      </div>
      <div className="table-wrap" role="tabpanel">
        {tab === "positions" ? <Positions models={models} tz={tz} onSelect={onSelect} /> : null}
        {tab === "orders" ? <Orders orders={orders} tz={tz} q={ql} /> : null}
        {tab === "trades" ? <Trades trades={trades} tz={tz} q={ql} /> : null}
        {tab === "journal" ? <Journal events={events} tz={tz} q={ql} level={level} /> : null}
      </div>
    </section>
  );
}
