import type { Snapshot } from "../api/types";
import { fmtPct, fmtPrice, fmtUsd, sign, type TimeZoneMode } from "../lib/format";
import type { DayStats } from "../lib/metrics";
import type { SymbolModel } from "../lib/model";
import type { MarketState } from "../hooks/useMarket";
import type { Theme } from "../hooks/usePrefs";
import { Icon, Logo } from "./Icon";

const LIVENESS: Record<string, { cls: string; text: string; pulse: boolean }> = {
  running: { cls: "up", text: "Running", pulse: true },
  stale: { cls: "warn", text: "Stale", pulse: false },
  stopped: { cls: "", text: "Stopped", pulse: false },
  offline: { cls: "down", text: "Offline", pulse: false },
  unknown: { cls: "warn", text: "Unknown", pulse: false },
};

export function LivenessPill({ snapshot }: { snapshot: Snapshot | null }) {
  const l = snapshot?.liveness;
  const v = LIVENESS[l?.state ?? "unknown"] ?? LIVENESS.unknown!;
  return (
    <span className={`pill ${v.cls}`} title={`fastbot: ${l?.label ?? "no data yet"}`}>
      <span className={`dot ${v.pulse ? "pulse" : ""}`} />
      {snapshot ? `Bot ${v.text.toLowerCase()}` : "Connecting"}
    </span>
  );
}

function Clock({ now, tz }: { now: number; tz: TimeZoneMode }) {
  const d = new Date(now);
  const t = tz === "utc"
    ? d.toISOString().slice(11, 19)
    : d.toLocaleTimeString("en-GB", { hour12: false });
  return (
    <div className="kv opt">
      <span className="k">{tz === "utc" ? "UTC" : Intl.DateTimeFormat().resolvedOptions().timeZone.split("/").pop()?.replace("_", " ") ?? "Local"}</span>
      <span className="v num">{t}</span>
    </div>
  );
}

export function TopBar({ snapshot, models, selected, onSelect, day, theme, onTheme, onPalette, onHelp, now, tz, market, marketLatency }: {
  snapshot: Snapshot | null;
  models: SymbolModel[];
  selected: string | null;
  onSelect: (s: string) => void;
  day: DayStats;
  theme: Theme;
  onTheme: () => void;
  onPalette: () => void;
  onHelp: () => void;
  now: number;
  tz: TimeZoneMode;
  market: MarketState;
  marketLatency: number | null;
}) {
  const h = snapshot?.health;
  const mode = h?.mode;
  return (
    <header className="top">
      <div className="brand">
        <Logo />
        <span>fastbot<small>terminal</small></span>
      </div>
      <nav className="tickers" aria-label="Markets">
        {models.filter((m) => m.bot || m.symbol === selected).map((m) => (
          <button key={m.symbol} className={`tick ${m.symbol === selected ? "active" : ""}`} onClick={() => onSelect(m.symbol)}>
            <span className="sym">{m.symbol}</span>
            <span className={`px num ${sign(m.change24?.pct ?? null)}`}>{fmtPrice(m.last, m.tick ?? undefined)}</span>
            <span className={`chg num ${sign(m.change24?.pct ?? null)}`}>{fmtPct(m.change24?.pct ?? null)}</span>
          </button>
        ))}
      </nav>
      <div className="top-stats">
        <div className="kv keep">
          <span className="k">Equity</span>
          <span className="v num">{fmtUsd(day.equity)}</span>
        </div>
        <div className="kv">
          <span className="k">Day P&amp;L</span>
          <span className={`v num ${sign(day.dayPnl)}`}>{fmtUsd(day.dayPnl, 2, true)}</span>
        </div>
        <Clock now={now} tz={tz} />
        <span className={`pill mode-pill ${mode === "live" ? "accent" : ""}`} title={mode === "live" ? "Orders are sent to the Delta DEMO exchange" : "Dry run: no order writes are sent"}>
          {mode === "live" ? "Live · demo" : mode === "dry" ? "Dry run" : "—"}
        </span>
        <span
          className={`pill mode-pill ${market === "live" ? "up" : market === "degraded" ? "down" : ""}`}
          title={market === "live" ? `Public market data from the Delta demo exchange${marketLatency ? ` (${Math.round(marketLatency)} ms)` : ""}` : market === "off" ? "Market data is off (--offline)" : "Exchange unreachable: retrying"}
        >
          <Icon name={market === "degraded" ? "wifiOff" : "globe"} size={12} />
          {market === "live" ? "Delta demo" : market === "off" ? "Offline" : market === "degraded" ? "Exchange down" : "Connecting"}
        </span>
        <LivenessPill snapshot={snapshot} />
      </div>
      <div className="top-actions">
        <button className="kbd-btn" onClick={onPalette} aria-label="Open command palette">
          <Icon name="search" size={13} /> <span className="opt">Commands</span> <kbd>Ctrl K</kbd>
        </button>
        <button className="icon-btn" onClick={onTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`} title="Theme (t)">
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
        <button className="icon-btn" onClick={onHelp} aria-label="Keyboard shortcuts" title="Shortcuts (?)">
          <Icon name="keyboard" />
        </button>
      </div>
    </header>
  );
}
