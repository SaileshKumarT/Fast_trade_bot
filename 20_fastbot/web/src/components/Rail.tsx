import { useMemo, useState } from "react";
import type { Snapshot } from "../api/types";
import { DASH, fmtDay, fmtDuration, fmtNum, fmtPct, fmtUsd, num, sign, type TimeZoneMode } from "../lib/format";
import { dailyPnl, type DayStats, drawdown, type EquityPoint, type Gauge, riskGauges, tradeStats } from "../lib/metrics";
import type { Theme } from "../hooks/usePrefs";
import { EquityChart } from "./EquityChart";
import { Icon } from "./Icon";

export function AccountCard({ day, equity, tz, theme }: { day: DayStats; equity: EquityPoint[]; tz: TimeZoneMode; theme: Theme }) {
  const dd = useMemo(() => drawdown(equity), [equity]);
  const first = equity[0]?.value ?? null;
  const total = day.equity !== null && first !== null ? day.equity - first - day.deposits : null;
  return (
    <section className="card" aria-label="Account">
      <div className="card-title">
        Account equity
        <span className="muted num" style={{ textTransform: "none", letterSpacing: 0 }}>USD</span>
      </div>
      <div className="equity-big num">{fmtUsd(day.equity)}</div>
      <div className="equity-sub">
        <span className={`num ${sign(day.dayPnl)}`}>{fmtUsd(day.dayPnl, 2, true)}</span>
        <span className={`chip ${day.dayPnl !== null && day.dayPnl < 0 ? "bad" : "ok"}`}>{fmtPct(day.dayPnlPct)}</span>
        <span className="muted">today (UTC)</span>
      </div>
      <EquityChart points={equity} tz={tz} theme={theme} />
      <div className="stat-grid">
        <div className="stat"><div className="k">Day start</div><div className="v num">{fmtUsd(day.dayStart)}</div></div>
        <div className="stat"><div className="k">Peak</div><div className="v num">{fmtUsd(day.peak)}</div></div>
        <div className="stat"><div className="k">Since first point</div><div className={`v num ${sign(total)}`}>{fmtUsd(total, 2, true)}</div></div>
        <div className="stat"><div className="k">Max drawdown</div><div className={`v num ${dd.max < 0 ? "down" : ""}`}>{fmtPct(dd.max)}</div></div>
        <div className="stat" title="Wallet reloads are journaled as deposits and never counted as P&L"><div className="k">Deposits</div><div className="v num">{fmtUsd(day.deposits)}</div></div>
        <div className="stat"><div className="k">From peak</div><div className={`v num ${sign(day.fromPeak)}`}>{fmtPct(day.fromPeak)}</div></div>
      </div>
    </section>
  );
}

const KS: Record<string, { cls: string; icon: "shieldCheck" | "pause" | "lock" | "alert"; text: string }> = {
  NORMAL: { cls: "up", icon: "shieldCheck", text: "Entries allowed; every position is stop-protected" },
  DAY_STOP: { cls: "warn", icon: "pause", text: "Daily loss stop hit: no new entries until 00:00 UTC" },
  LOCKED: { cls: "down", icon: "lock", text: "Locked and flattened. Only `kill --unlock` clears it" },
};

function GaugeRow({ g }: { g: Gauge }) {
  const used = g.used ?? 0;
  const color = used >= 1 ? "var(--down)" : used >= 0.6 ? "var(--warn)" : "var(--up)";
  return (
    <div className="gauge">
      <div className="gauge-h">
        <span>{g.label}</span>
        <span className="num"><span className={sign(g.value)}>{fmtPct(g.value)}</span> <span className="muted">/ {fmtPct(g.limit, 1)}</span></span>
      </div>
      <div className="gauge-track" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used * 100)} aria-label={g.label}>
        <div className="gauge-fill" style={{ width: `${Math.max(2, used * 100)}%`, background: color }} />
      </div>
      <div className="gauge-foot"><span>{g.used === null ? "limit unknown" : `${Math.round(used * 100)}% of limit used`}</span><span>→ {g.consequence}</span></div>
    </div>
  );
}

export function RiskCard({ snapshot, day }: { snapshot: Snapshot | null; day: DayStats }) {
  const h = snapshot?.health;
  const state = String(h?.kill_state ?? snapshot?.guard?.state ?? "UNKNOWN");
  const ks = KS[state] ?? { cls: "warn", icon: "alert" as const, text: "Kill state unknown: treat as unsafe" };
  const gauges = riskGauges(day, h ?? null);
  const naked = Object.values(h?.symbols ?? {}).some((s) => s.naked);
  const checks: [string, boolean | null, string][] = [
    ["Entries enabled", h ? h.entries_enabled : null, h?.entries_enabled ? "yes" : "no"],
    ["Kill flag", h ? !h.kill_flag : null, h?.kill_flag ? "SET" : "clear"],
    ["All positions protected", h ? !naked : null, naked ? "NAKED" : "yes"],
    ["Bot process", snapshot ? snapshot.liveness.state === "running" : null, snapshot?.liveness.state ?? DASH],
  ];
  return (
    <section className="card" aria-label="Risk and kill state">
      <div className="card-title">Risk guard</div>
      <div className={`kill-state ${state}`}>
        <span className={`ks-icon pill ${ks.cls}`} style={{ height: 34, padding: 0, borderRadius: 9 }}><Icon name={ks.icon} size={18} /></span>
        <div>
          <div className={`big ${ks.cls}`}>{state.replace("_", " ")}</div>
          <div className="desc">{snapshot?.guard?.reason ?? ks.text}</div>
        </div>
      </div>
      <div className="checks">
        {checks.map(([label, ok, text]) => (
          <div className="check" key={label}>
            <span className="dim">{label}</span>
            <span className={`chip ${ok === null ? "" : ok ? "ok" : "bad"}`}>{text}</span>
          </div>
        ))}
      </div>
      {gauges.map((g) => <GaugeRow key={g.key} g={g} />)}
    </section>
  );
}

export function PerformanceCard({ snapshot, tz }: { snapshot: Snapshot | null; tz: TimeZoneMode }) {
  const trades = snapshot?.trades ?? [];
  const s = useMemo(() => tradeStats(trades), [trades]);
  const days = useMemo(() => dailyPnl(trades, (ts) => fmtDay(ts, tz)).slice(-21), [trades, tz]);
  const maxAbs = Math.max(1e-9, ...days.map((d) => Math.abs(d.pnl)));
  const pf = s.profitFactor === null ? DASH : Number.isFinite(s.profitFactor) ? fmtNum(s.profitFactor, 2) : "∞";
  return (
    <section className="card" aria-label="Performance">
      <div className="card-title">
        Performance <span className="muted num" style={{ textTransform: "none", letterSpacing: 0 }}>{s.closed} closed</span>
      </div>
      <div className="stat-grid" style={{ marginTop: 0 }}>
        <div className="stat"><div className="k">Net realised</div><div className={`v num ${sign(s.netPnl)}`}>{fmtUsd(s.netPnl, 2, true)}</div></div>
        <div className="stat"><div className="k">Win rate</div><div className="v num">{fmtPct(s.winRate, 1, false)}</div></div>
        <div className="stat"><div className="k">Profit factor</div><div className="v num">{pf}</div></div>
        <div className="stat"><div className="k">Expectancy</div><div className={`v num ${sign(s.expectancy)}`}>{fmtUsd(s.expectancy, 3, true)}</div></div>
        <div className="stat"><div className="k">Avg win / loss</div><div className="v num"><span className="up">{fmtUsd(s.avgWin, 2)}</span> <span className="muted">/</span> <span className="down">{fmtUsd(s.avgLoss, 2)}</span></div></div>
        <div className="stat"><div className="k">Avg hold</div><div className="v num">{fmtDuration(s.avgHoldS)}</div></div>
        <div className="stat"><div className="k">Best / worst</div><div className="v num"><span className="up">{fmtUsd(s.best, 2, true)}</span> <span className="muted">/</span> <span className="down">{fmtUsd(s.worst, 2, true)}</span></div></div>
        <div className="stat"><div className="k">Max loss streak</div><div className="v num">{s.maxConsecLosses}</div></div>
      </div>
      {s.closed ? (
        <div className="wl-meter" title={`${s.wins} wins · ${s.losses} losses`}>
          <span style={{ width: `${(s.wins / s.closed) * 100}%`, background: "var(--up)" }} />
          <span style={{ width: `${(s.losses / s.closed) * 100}%`, background: "var(--down)" }} />
        </div>
      ) : null}
      <div className="perf-bars" aria-label="Daily realised P&L">
        {days.map((d) => (
          <span
            key={d.day}
            title={`${d.day}: ${fmtUsd(d.pnl, 3, true)} (${d.n} trade${d.n === 1 ? "" : "s"})`}
            style={{
              height: `${Math.max(6, (Math.abs(d.pnl) / maxAbs) * 100)}%`,
              background: d.pnl >= 0 ? "var(--up)" : "var(--down)",
              opacity: 0.85,
              alignSelf: d.pnl >= 0 ? "flex-end" : "flex-start",
            }}
          />
        ))}
        {!days.length ? <span className="muted" style={{ fontSize: 12 }}>Daily P&amp;L bars appear after the first closed trade.</span> : null}
      </div>
      <p className="note">Simple statistics over the journal. Edge is judged offline by walk-forward research, not by this panel.</p>
    </section>
  );
}

export function SafetyCard({ snapshot }: { snapshot: Snapshot | null }) {
  const [copied, setCopied] = useState(false);
  const cmd = snapshot?.kill_command ?? "python -m deltabot.fastbot kill --flatten";
  const h = snapshot?.health;
  const r = h?.risk;
  return (
    <section className="card" aria-label="Emergency stop">
      <div className="card-title">
        Emergency stop
        <span className="pill" title="This dashboard has no write routes: it cannot place, cancel or stop anything"><Icon name="eye" size={12} /> read-only</span>
      </div>
      <div className="cmd">
        <Icon name="terminal" size={14} />
        <code>{cmd}</code>
        <button
          className="btn"
          onClick={() => void navigator.clipboard?.writeText(cmd).then(() => { setCopied(true); window.setTimeout(() => setCopied(false), 1500); })}
          aria-label="Copy kill command"
        >
          <Icon name={copied ? "check" : "copy"} size={13} /> {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <p className="note">Run it in a terminal. It works with the bot stopped: closes positions, then cancels every order. The dashboard can never trade or stop trading.</p>
      <div className="card-title" style={{ marginTop: 16 }}>Configuration</div>
      <dl className="cfg">
        <dt>Strategy</dt><dd className="mono">{h?.strategy ?? DASH}</dd>
        <dt>Risk per trade</dt><dd className="num">{fmtPct(num(r?.risk_frac ?? null), 2, false)}</dd>
        <dt>Max contracts</dt><dd className="num">{r?.max_contracts ?? DASH}</dd>
        <dt>Leverage</dt><dd className="num">{r?.leverage ? `${r.leverage}×` : DASH}</dd>
        <dt>Poll interval</dt><dd className="num">{h?.poll_s ? `${h.poll_s}s` : DASH}</dd>
        <dt>Loops this run</dt><dd className="num">{h?.loops ?? DASH}</dd>
      </dl>
    </section>
  );
}
