import { useEffect, useRef, useState } from "react";
import { fmtPct, fmtPrice, sign } from "../lib/format";
import type { SymbolModel } from "../lib/model";
import { Icon } from "./Icon";
import { Sparkline } from "./Sparkline";

/** Flash the row green/red when its mark ticks, like an exchange watchlist. */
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

function Row({ m, active, onSelect }: { m: SymbolModel; active: boolean; onSelect: () => void }) {
  const flash = useTickFlash(m.mark);
  const dir = sign(m.change24?.pct ?? null);
  const pos = m.position;
  return (
    <button className={`wl-row ${active ? "active" : ""} ${flash}`} onClick={onSelect} aria-current={active} title={`Show ${m.symbol}`}>
      <span className="wl-sym">
        {m.symbol}
        {pos ? <span className={`chip ${pos.side}`}>{pos.side === "long" ? "L" : "S"} {pos.size}</span> : null}
        {pos && pos.naked ? <span className="chip bad">naked</span> : null}
      </span>
      <span className={`wl-px num ${dir}`}>{fmtPrice(m.mark, m.tick ?? undefined)}</span>
      <span className="wl-sub">
        Perp · mark
        {pos && !pos.naked ? <span className="shield up" title="Protected by an exchange-side reduce-only stop"><Icon name="shieldCheck" size={12} /></span> : null}
        {m.health.last_error ? <span className="down" title={m.health.last_error}><Icon name="alert" size={12} /></span> : null}
      </span>
      <span className={`wl-chg num ${dir}`}>{fmtPct(m.change24?.pct ?? null)}</span>
      <Sparkline values={m.spark} up={(m.change24?.pct ?? 0) >= 0} />
    </button>
  );
}

export function Watchlist({ models, selected, onSelect, filter, onFilter, searchRef }: {
  models: SymbolModel[];
  selected: string | null;
  onSelect: (s: string) => void;
  filter: string;
  onFilter: (v: string) => void;
  searchRef: React.RefObject<HTMLInputElement>;
}) {
  const shown = models.filter((m) => m.symbol.toLowerCase().includes(filter.trim().toLowerCase()));
  const open = models.filter((m) => m.position).length;
  return (
    <aside className="col" aria-label="Watchlist">
      <div className="panel-h">
        Watchlist <span className="grow" />
        <span className="muted num">{models.length}</span>
      </div>
      <label className="search">
        <Icon name="search" size={14} />
        <input ref={searchRef} value={filter} onChange={(e) => onFilter(e.target.value)} placeholder="Search symbols" aria-label="Search symbols" />
        <kbd>/</kbd>
      </label>
      <div className="wl" role="list">
        {shown.map((m) => (
          <Row key={m.symbol} m={m} active={m.symbol === selected} onSelect={() => onSelect(m.symbol)} />
        ))}
        {!models.length ? (
          <div className="no-rows"><b>No symbols</b>Waiting for the bot's first health snapshot.</div>
        ) : !shown.length ? (
          <div className="no-rows"><b>No match</b>Nothing matches “{filter}”.</div>
        ) : null}
      </div>
      <div className="wl-foot">
        <div className="row"><span>Open positions</span><span className="num dim">{open}</span></div>
        <div className="row"><span>Price source</span><span className="dim">Delta demo · mark</span></div>
        <div className="row"><span>Navigate</span><span><kbd>↑</kbd> <kbd>↓</kbd></span></div>
      </div>
    </aside>
  );
}
