import { useEffect, useMemo, useRef, useState } from "react";
import type { Market } from "../hooks/useMarket";
import type { Feed } from "../hooks/useSnapshot";
import { fmtAgo, type TimeZoneMode } from "../lib/format";
import { Icon, type IconName } from "./Icon";

export interface Command {
  id: string;
  label: string;
  group: string;
  icon: IconName;
  hint?: string;
  run: () => void;
}

/**
 * Palette ranking. A contiguous match beats any scattered one, a match at a word start beats one mid-word, and
 * earlier beats later. Otherwise every query character must appear in order (fewer gaps rank higher).
 */
export function score(label: string, q: string): number {
  if (!q) return 1;
  const l = label.toLowerCase();
  const ql = q.toLowerCase().trim();
  const at = l.indexOf(ql);
  if (at >= 0) return 1000 - at + (at === 0 || l[at - 1] === " " ? 500 : 0);
  let i = 0, last = -1, gaps = 0;
  for (const ch of ql) {
    const j = l.indexOf(ch, i);
    if (j < 0) return 0;
    if (last >= 0) gaps += j - last - 1;
    last = j;
    i = j + 1;
  }
  return 100 - gaps - l.indexOf(q[0]!.toLowerCase());
}

export function CommandPalette({ commands, onClose }: { commands: Command[]; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useMemo(
    () => commands.map((c) => ({ c, s: score(`${c.label} ${c.group}`, q) })).filter((x) => x.s > 0).sort((a, b) => b.s - a.s).map((x) => x.c),
    [commands, q],
  );
  useEffect(() => input.current?.focus(), []);
  useEffect(() => setSel(0), [q]);

  const run = (c: Command | undefined) => {
    if (!c) return;
    onClose();
    c.run();
  };

  return (
    <div className="scrim" onMouseDown={onClose} role="presentation">
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette" onMouseDown={(e) => e.stopPropagation()}>
        <input
          ref={input}
          value={q}
          placeholder="Type a command or a symbol…"
          aria-label="Command"
          aria-controls="palette-list"
          aria-activedescendant={list[sel] ? `cmd-${list[sel]!.id}` : undefined}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(list.length - 1, s + 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
            else if (e.key === "Enter") { e.preventDefault(); run(list[sel]); }
            else if (e.key === "Escape") { e.preventDefault(); onClose(); }
          }}
        />
        <ul id="palette-list" role="listbox">
          {list.map((c, i) => (
            <li key={c.id} id={`cmd-${c.id}`} role="option" aria-selected={i === sel} onMouseEnter={() => setSel(i)} onClick={() => run(c)}>
              <Icon name={c.icon} size={15} />
              {c.label}
              {c.hint ? <kbd>{c.hint}</kbd> : null}
              <span className="grp">{c.group}</span>
            </li>
          ))}
          {!list.length ? <li aria-disabled>No matching command</li> : null}
        </ul>
        <div className="hint"><span><kbd>↑</kbd> <kbd>↓</kbd> move</span><span><kbd>Enter</kbd> run</span><span><kbd>Esc</kbd> close</span></div>
      </div>
    </div>
  );
}

const SHORTCUTS: [string, string][] = [
  ["Ctrl K", "Command palette"],
  ["/", "Search symbols"],
  ["f", "Filter the current table"],
  ["↑ ↓", "Previous / next symbol"],
  ["1 – 4", "Positions · Orders · Trades · Journal"],
  [", ·  .", "Previous / next timeframe (1H · 4H · 1D)"],
  ["o", "Toggle S1 overlays (Donchian + EMA)"],
  ["t", "Toggle dark / light theme"],
  ["z", "Toggle local / UTC time"],
  ["r", "Refresh now"],
  ["?", "This help"],
];

export function HelpDialog({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="scrim" onMouseDown={onClose} role="presentation">
      <div className="help" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" onMouseDown={(e) => e.stopPropagation()}>
        <h3>Keyboard shortcuts</h3>
        <dl>
          {SHORTCUTS.map(([k, v]) => (
            <div key={k} style={{ display: "contents" }}>
              <dt><kbd>{k}</kbd></dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <p className="note">This terminal is read-only by construction: the server answers GET and HEAD only, binds 127.0.0.1, and opens the journal with SQLite mode=ro.</p>
      </div>
    </div>
  );
}

export interface Toast {
  id: number;
  tone: "up" | "down" | "warn" | "info";
  title: string;
  body: string;
}

export function Toasts({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.tone}`} role="status" onClick={() => onDismiss(t.id)}>
          <Icon name={t.tone === "down" ? "alert" : t.tone === "warn" ? "alert" : t.tone === "up" ? "check" : "zap"} size={16} />
          <div>
            <b>{t.title}</b>
            <span className="muted">{t.body}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

export function StatusBar({ feed, now, tz, version, market }: { feed: Feed; now: number; tz: TimeZoneMode; version: string; market: Market }) {
  const age = feed.lastOkAt ? (now - feed.lastOkAt) / 1000 : null;
  const ok = feed.failures === 0 && feed.lastOkAt !== null;
  const hit = feed.polls ? Math.round((feed.notModified / feed.polls) * 100) : 0;
  const botAge = feed.snapshot?.liveness.age_s;
  return (
    <footer className="status">
      <span className={`item ${ok ? "up" : feed.failures ? "down" : ""}`}>
        <Icon name={ok ? "wifi" : "wifiOff"} size={12} />
        {ok ? "Connected" : feed.failures ? `Reconnecting (${feed.failures})` : "Connecting"}
      </span>
      <span className="item">Bot feed {fmtAgo(age)}</span>
      <span className={`item ${market.state === "live" ? "up" : market.state === "degraded" ? "down" : ""}`} title={market.error ?? "Public market data, proxied by this server"}>
        <Icon name="globe" size={12} />
        Delta demo {market.state === "live" ? `live · ${market.latencyMs === null ? "—" : `${Math.round(market.latencyMs)} ms`}` : market.state === "off" ? "off" : market.state === "degraded" ? "unreachable" : "connecting"}
      </span>
      <span className="item opt">Bot heartbeat {botAge === null || botAge === undefined ? "—" : fmtAgo(botAge + (age ?? 0))}</span>
      <span className="item opt">Latency {feed.latencyMs === null ? "—" : `${Math.round(feed.latencyMs)} ms`}</span>
      <span className="item opt" title="Share of polls answered 304 Not Modified via ETag">Cache hits {hit}%</span>
      <span className="sep" />
      <span className="item opt"><Icon name="globe" size={12} /> {tz === "utc" ? "UTC" : "Local time"}</span>
      <span className="item"><Icon name="lock" size={12} /> Read-only · 127.0.0.1</span>
      <a className="item opt" href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>Charts by TradingView</a>
      <span className="item opt">v{version}</span>
    </footer>
  );
}
