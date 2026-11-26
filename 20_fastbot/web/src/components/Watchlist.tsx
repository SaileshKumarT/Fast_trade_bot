import { useEffect, useRef, useState } from "react";
import type { MarketState } from "../hooks/useMarket";
import { compact, fmtPct, fmtPrice, num, sign } from "../lib/format";
import type { SymbolModel } from "../lib/model";
import { Icon } from "./Icon";

/** Flash the row green/red when its price ticks, like an exchange watchlist. */
function useTickFlash(value: number | null): string {
  const prev = useRef<number | null>(value);
  const [cls, setCls] = useState("");
  useEffect(() => {
    if (value !== null && prev.current !== null && value !== prev.current) {
      setCls(value > prev.current ? "flash-up" : "flash-down");
      const id = window.setTimeout(() => setCls(""), 900);
      prev.current = value;
      return () => window.clearTimeout(id);
    }
    prev.current = value;
    return undefined;
  }, [value]);
  return cls;
}

/** Where the last price sits inside the 24h low–high range. */
function RangeBar({ m }: { m: SymbolModel }) {
  const r = m.range24, px = m.last;
  if (!r || px === null || r.high <= r.low) return <span className="wl-range" />;
  const f = Math.max(0, Math.min(1, (px - r.low) / (r.high - r.low)));
  return (
    <span className="wl-range" title={`24h range ${fmtPrice(r.low, m.tick ?? undefined)} – ${fmtPrice(r.high, m.tick ?? undefined)}`}>
      <i style={{ left: `calc(${f * 100}% - 3px)` }} />
    </span>
  );
}

function Row({ m, active, onSelect }: { m: SymbolModel; active: boolean; onSelect: () => void }) {
  const flash = useTickFlash(m.last);
  const dir = sign(m.change24?.pct ?? null);
  const pos = m.position;
  return (
    <button className={`wl-row ${active ? "active" : ""} ${flash}`} onClick={onSelect} aria-current={active} title={m.ticker?.description || m.symbol}>
      <span className="wl-sym">
        {m.symbol}
        {pos ? <span className={`chip ${pos.side}`}>{pos.side === "long" ? "L" : "S"} {pos.size}</span> : null}
        {pos?.naked ? <span className="chip bad">naked</span> : null}
      </span>
      <span className={`wl-px num ${dir}`}>{fmtPrice(m.last, m.tick ?? undefined)}</span>
      <span className="wl-sub">
        {m.ticker ? <>Vol ${compact(num(m.ticker.turnover_usd_24h))}</> : "Perp · mark"}
        {pos && !pos.naked ? <span className="shield up" title="Protected by an exchange-side reduce-only stop"><Icon name="shieldCheck" size={12} /></span> : null}
        {m.health?.last_error ? <span className="down" title={m.health.last_error}><Icon name="alert" size={12} /></span> : null}
      </span>
      <span className={`wl-chg num ${dir}`}>{fmtPct(m.change24?.pct ?? null)}</span>
      <RangeBar m={m} />
    </button>
  );
}

export function Watchlist({ models, selected, onSelect, filter, onFilter, searchRef, market }: {
  models: SymbolModel[];
  selected: string | null;
  onSelect: (s: string) => void;
  filter: string;
  onFilter: (v: string) => void;
  searchRef: React.RefObject<HTMLInputElement>;
  market: MarketState;
}) {
  const q = filter.trim().toLowerCase();
  const shown = models.filter((m) => m.symbol.toLowerCase().includes(q) || (m.ticker?.underlying ?? "").toLowerCase().includes(q));
  const bot = shown.filter((m) => m.bot);
  const rest = shown.filter((m) => !m.bot);
  const open = models.filter((m) => m.position).length;
  return (
    <aside className="col" aria-label="Watchlist">
      <div className="panel-h">
        Markets <span className="grow" />
        <span className="muted num">{models.length}</span>
      </div>
      <label className="search">
        <Icon name="search" size={14} />
        <input ref={searchRef} value={filter} onChange={(e) => onFilter(e.target.value)} placeholder="Search perpetuals" aria-label="Search symbols" />
        <kbd>/</kbd>
      </label>
      <div className="wl" role="list">
        {bot.length ? <div className="wl-group">Traded by fastbot</div> : null}
        {bot.map((m) => <Row key={m.symbol} m={m} active={m.symbol === selected} onSelect={() => onSelect(m.symbol)} />)}
        {rest.length ? <div className="wl-group">Delta demo perpetuals</div> : null}
        {rest.map((m) => <Row key={m.symbol} m={m} active={m.symbol === selected} onSelect={() => onSelect(m.symbol)} />)}
        {!models.length ? (
          <div className="no-rows"><b>{market === "connecting" ? "Connecting…" : "No markets"}</b>{market === "off" ? "Market data is off and the bot hasn't written a snapshot yet." : "Loading tickers from the Delta demo exchange."}</div>
        ) : !shown.length ? (
          <div className="no-rows"><b>No match</b>Nothing matches “{filter}”.</div>
        ) : null}
      </div>
      <div className="wl-foot">
        <div className="row"><span>Bot positions</span><span className="num dim">{open}</span></div>
        <div className="row"><span>Source</span><span className="dim">{market === "live" ? "Delta demo · live" : market === "off" ? "bot snapshot only" : market === "degraded" ? "exchange unreachable" : "connecting"}</span></div>
        <div className="row"><span>Navigate</span><span><kbd>↑</kbd> <kbd>↓</kbd></span></div>
      </div>
    </aside>
  );
}
