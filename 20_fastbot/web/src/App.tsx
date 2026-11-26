import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Blotter } from "./components/Blotter";
import { OrderBook } from "./components/OrderBook";
import { type Command, CommandPalette, HelpDialog, StatusBar, Toasts } from "./components/Overlays";
import { PriceChart } from "./components/PriceChart";
import { AccountCard, PerformanceCard, RiskCard, SafetyCard } from "./components/Rail";
import { TopBar } from "./components/TopBar";
import { Watchlist } from "./components/Watchlist";
import { useMarket } from "./hooks/useMarket";
import { useNotifications } from "./hooks/useNotifications";
import { type Tab, type Timeframe, useNow, usePrefs } from "./hooks/usePrefs";
import { useSnapshot } from "./hooks/useSnapshot";
import { fmtPct, fmtUsd } from "./lib/format";
import { dayStats, equitySeries } from "./lib/metrics";
import { symbolModels } from "./lib/model";

const VERSION = "2.0.0";
const TABS: Tab[] = ["positions", "orders", "trades", "journal"];

function isTyping(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

export function App() {
  const feed = useSnapshot();
  const { snapshot } = feed;
  const [prefs, set] = usePrefs();
  const now = useNow(1000);
  const [palette, setPalette] = useState(false);
  const [help, setHelp] = useState(false);
  const [wlFilter, setWlFilter] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);
  const filterRef = useRef<HTMLInputElement>(null);
  const { toasts, dismiss } = useNotifications(snapshot);

  // The symbol to stream is known before the tickers arrive: the user's pick, else the bot's first symbol.
  const botSymbols = Object.keys(snapshot?.health?.symbols ?? {}).sort();
  const wanted = prefs.symbol ?? botSymbols[0] ?? "BTCUSD";
  const market = useMarket(wanted, prefs.timeframe, prefs.series);
  const models = useMemo(() => symbolModels(snapshot, market.tickers?.tickers ?? null), [snapshot, market.tickers]);
  const day = useMemo(() => dayStats(snapshot?.guard ?? null, snapshot?.health ?? null), [snapshot]);
  const equity = useMemo(() => equitySeries(snapshot?.equity ?? []), [snapshot?.equity]);
  const selected = models.find((m) => m.symbol === wanted) ?? models.find((m) => m.position) ?? models[0] ?? null;

  const select = useCallback((s: string) => set("symbol", s), [set]);
  const step = useCallback((d: 1 | -1) => {
    if (!models.length) return;
    const i = Math.max(0, models.findIndex((m) => m.symbol === selected?.symbol));
    select(models[(i + d + models.length) % models.length]!.symbol);
  }, [models, selected?.symbol, select]);

  // Tab title doubles as a glanceable status line when the terminal is in a background tab.
  useEffect(() => {
    const state = snapshot?.health?.kill_state;
    const eq = day.equity !== null ? fmtUsd(day.equity) : "…";
    const pnl = day.dayPnlPct !== null ? ` ${fmtPct(day.dayPnlPct)}` : "";
    document.title = `${eq}${pnl}${state && state !== "NORMAL" ? ` · ${state}` : ""} · fastbot`;
  }, [day, snapshot?.health?.kill_state]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
        return;
      }
      if (palette || help || isTyping(e) || e.ctrlKey || e.metaKey || e.altKey) {
        if (e.key === "Escape" && isTyping(e)) (e.target as HTMLElement).blur();
        return;
      }
      const tabIdx = ["1", "2", "3", "4"].indexOf(e.key);
      if (tabIdx >= 0) return set("tab", TABS[tabIdx]!);
      const tfs: Timeframe[] = ["1m", "5m", "15m", "1h", "4h", "1d"];
      const tfStep = { ",": -1, ".": 1 }[e.key];
      if (tfStep) return set("timeframe", tfs[(tfs.indexOf(prefs.timeframe) + tfStep + tfs.length) % tfs.length]!);
      switch (e.key) {
        case "/": e.preventDefault(); searchRef.current?.focus(); break;
        case "f": e.preventDefault(); filterRef.current?.focus(); break;
        case "?": setHelp(true); break;
        case "t": set("theme", prefs.theme === "dark" ? "light" : "dark"); break;
        case "z": set("tz", prefs.tz === "local" ? "utc" : "local"); break;
        case "o": set("overlays", !prefs.overlays); break;
        case "r": feed.refresh(); break;
        case "ArrowDown": case "j": e.preventDefault(); step(1); break;
        case "ArrowUp": case "k": e.preventDefault(); step(-1); break;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [palette, help, prefs.theme, prefs.tz, prefs.overlays, prefs.timeframe, set, step, feed]);

  const commands = useMemo<Command[]>(() => [
    ...models.map((m) => ({ id: `sym-${m.symbol}`, label: `Go to ${m.symbol}`, group: "Symbol", icon: "activity" as const, run: () => select(m.symbol) })),
    ...TABS.map((t, i) => ({ id: `tab-${t}`, label: `Show ${t}`, group: "View", icon: "layers" as const, hint: String(i + 1), run: () => set("tab", t) })),
    ...(["1m", "5m", "15m", "1h", "4h", "1d"] as Timeframe[]).map((tf) => ({ id: `tf-${tf}`, label: `${tf} candles`, group: "Chart", icon: "clock" as const, run: () => set("timeframe", tf) })),
    { id: "overlays", label: `${prefs.overlays ? "Hide" : "Show"} S1 overlays`, group: "Chart", icon: "layers", hint: "o", run: () => set("overlays", !prefs.overlays) },
    { id: "theme", label: `Switch to ${prefs.theme === "dark" ? "light" : "dark"} theme`, group: "Preferences", icon: prefs.theme === "dark" ? "sun" : "moon", hint: "t", run: () => set("theme", prefs.theme === "dark" ? "light" : "dark") },
    { id: "tz", label: `Show times in ${prefs.tz === "local" ? "UTC" : "local time"}`, group: "Preferences", icon: "globe", hint: "z", run: () => set("tz", prefs.tz === "local" ? "utc" : "local") },
    { id: "refresh", label: "Refresh now", group: "Data", icon: "refresh", hint: "r", run: feed.refresh },
    { id: "kill", label: "Copy emergency-stop command", group: "Safety", icon: "terminal", run: () => void navigator.clipboard?.writeText(snapshot?.kill_command ?? "") },
    { id: "lite", label: "Open the plain no-JS page", group: "View", icon: "eye", run: () => window.open("/lite", "_blank", "noopener") },
    { id: "help", label: "Keyboard shortcuts", group: "Help", icon: "keyboard", hint: "?", run: () => setHelp(true) },
  ], [models, prefs.overlays, prefs.theme, prefs.tz, select, set, feed.refresh, snapshot?.kill_command]);

  const h = snapshot?.health;
  const naked = models.filter((m) => m.position?.naked).map((m) => m.symbol);
  const live = snapshot?.liveness.state;

  return (
    <div className="app">
      <div>
        {snapshot?.demo ? (
          <div className="banner demo"><b>SIMULATED</b> Demo data from a seeded random walk. Not market data, not a real account.</div>
        ) : null}
        {naked.length ? (
          <div className="banner danger" role="alert"><b>NAKED POSITION</b> {naked.join(", ")} has no protective stop. The bot re-places it or flattens within 15 s.</div>
        ) : null}
        {h?.kill_state === "LOCKED" ? (
          <div className="banner danger" role="alert"><b>LOCKED</b> {snapshot?.guard?.reason ?? "Risk guard locked the bot."} Clear with <code>kill --unlock --reason …</code></div>
        ) : h?.kill_state === "DAY_STOP" ? (
          <div className="banner warn"><b>DAY STOP</b> Daily loss limit reached; no new entries until 00:00 UTC. Open positions keep their stops.</div>
        ) : null}
        {snapshot && (live === "stale" || live === "offline") ? (
          <div className="banner warn"><b>{live === "offline" ? "NO BOT" : "STALE"}</b> {snapshot.liveness.label}</div>
        ) : null}
        {feed.failures > 1 ? (
          <div className="banner danger" role="alert"><b>DASHBOARD SERVER UNREACHABLE</b> Retrying with backoff ({feed.error}). The bot itself is unaffected.</div>
        ) : null}
      </div>
      <TopBar
        snapshot={snapshot}
        models={models}
        selected={selected?.symbol ?? null}
        onSelect={select}
        day={day}
        theme={prefs.theme}
        onTheme={() => set("theme", prefs.theme === "dark" ? "light" : "dark")}
        onPalette={() => setPalette(true)}
        onHelp={() => setHelp(true)}
        now={now}
        tz={prefs.tz}
        market={market.state}
        marketLatency={market.latencyMs}
      />
      <main className="main">
        <Watchlist models={models} selected={selected?.symbol ?? null} onSelect={select} filter={wlFilter} onFilter={setWlFilter} searchRef={searchRef} market={market.state} />
        <div className="col center">
          <PriceChart
            model={selected}
            candles={market.candles}
            market={market.state}
            trades={snapshot?.trades ?? []}
            resolution={prefs.timeframe}
            onResolution={(tf) => set("timeframe", tf)}
            series={prefs.series}
            onSeries={(v) => set("series", v)}
            overlays={prefs.overlays}
            onOverlays={(v) => set("overlays", v)}
            tz={prefs.tz}
            theme={prefs.theme}
          />
          <OrderBook model={selected} book={market.book} trades={market.trades} tz={prefs.tz} />
          <Blotter
            tab={prefs.tab}
            onTab={(t) => set("tab", t)}
            models={models}
            orders={snapshot?.orders ?? []}
            trades={snapshot?.trades ?? []}
            events={snapshot?.events ?? []}
            tz={prefs.tz}
            onSelect={select}
            filterRef={filterRef}
          />
        </div>
        <aside className="col rail" aria-label="Account and risk">
          <AccountCard day={day} equity={equity} tz={prefs.tz} theme={prefs.theme} />
          <RiskCard snapshot={snapshot} day={day} />
          <PerformanceCard snapshot={snapshot} tz={prefs.tz} />
          <SafetyCard snapshot={snapshot} />
        </aside>
      </main>
      <StatusBar feed={feed} now={now} tz={prefs.tz} version={VERSION} market={market} />
      {palette ? <CommandPalette commands={commands} onClose={() => setPalette(false)} /> : null}
      {help ? <HelpDialog onClose={() => setHelp(false)} /> : null}
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
