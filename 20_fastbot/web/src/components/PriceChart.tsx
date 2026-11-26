import {
  ColorType, createChart, CrosshairMode, LineStyle,
  type IChartApi, type IPriceLine, type ISeriesApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { type Candles, type Resolution, RESOLUTION_S, type Series } from "../api/market";
import type { TradeRow } from "../api/types";
import type { MarketState } from "../hooks/useMarket";
import type { Theme } from "../hooks/usePrefs";
import { compact, fmtNum, fmtPct, fmtPrice, num, sign, tickDecimals, type TimeZoneMode } from "../lib/format";
import { aggregate, type Bar, donchian, ema, toBars } from "../lib/metrics";
import { chartPalette, chartTime, type SymbolModel, withAlpha } from "../lib/model";
import { Icon } from "./Icon";

const RESOLUTIONS: Resolution[] = ["1m", "5m", "15m", "1h", "4h", "1d"];
const DONCHIAN_H = 48; // S1 breakout lookback, in hours
const EMA_N = 50;

interface Props {
  model: SymbolModel | null;
  candles: Candles | null;
  market: MarketState;
  trades: TradeRow[];
  resolution: Resolution;
  onResolution: (r: Resolution) => void;
  series: Series;
  onSeries: (s: Series) => void;
  overlays: boolean;
  onOverlays: (v: boolean) => void;
  tz: TimeZoneMode;
  theme: Theme;
}

interface SeriesSet {
  candles: ISeriesApi<"Candlestick">;
  volume: ISeriesApi<"Histogram">;
  dcUpper: ISeriesApi<"Line">;
  dcLower: ISeriesApi<"Line">;
  ema: ISeriesApi<"Line">;
}

/** Exchange candles, with the forming bar kept live from the 3 s ticker (as an exchange chart does). */
export function liveBars(candles: Candles | null, price: number | null, nowS: number): Bar[] {
  const bars = toBars(candles?.bars);
  if (!candles || price === null || !bars.length) return bars;
  const span = RESOLUTION_S[candles.resolution];
  const bucket = Math.floor(nowS / span) * span;
  const last = bars[bars.length - 1]!;
  if (last.time === bucket) {
    bars[bars.length - 1] = { ...last, close: price, high: Math.max(last.high, price), low: Math.min(last.low, price) };
  } else if (bucket > last.time) {
    bars.push({ time: bucket, open: last.close, high: Math.max(last.close, price), low: Math.min(last.close, price), close: price, volume: 0 });
  }
  return bars;
}

export function PriceChart(p: Props) {
  const { model, candles, market, trades, resolution, series, overlays, tz, theme } = p;
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const sets = useRef<SeriesSet | null>(null);
  const lines = useRef<IPriceLine[]>([]);
  const fitKey = useRef("");
  const [hover, setHover] = useState<{ bar: Bar; prev: Bar | null } | null>(null);

  const live = candles !== null;
  const price = series === "mark" ? model?.mark ?? null : model?.last ?? null;
  const bars = useMemo(() => {
    if (live) return liveBars(candles, price, Math.floor(Date.now() / 1000));
    // Market data off: fall back to the bot's own closed 1h MARK bars (1h and above only).
    const hours = RESOLUTION_S[resolution] / 3600;
    return hours >= 1 ? aggregate(model?.bars ?? [], hours) : [];
  }, [live, candles, price, resolution, model?.bars]);
  const byTime = useMemo(() => new Map(bars.map((b, i) => [chartTime(b.time, tz), { bar: b, prev: bars[i - 1] ?? null }])), [bars, tz]);
  const dp = tickDecimals(model?.tick ?? null, 2);
  const dcN = Math.max(2, Math.round((DONCHIAN_H * 3600) / RESOLUTION_S[resolution]));
  const dcOk = overlays && dcN < bars.length;

  useEffect(() => {
    if (!host.current) return;
    const c = createChart(host.current, { autoSize: true });
    const cs = c.addCandlestickSeries({ borderVisible: false, priceLineVisible: false });
    const volume = c.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    cs.priceScale().applyOptions({ scaleMargins: { top: 0.1, bottom: 0.2 } });
    const line = { lineWidth: 1 as const, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    sets.current = {
      candles: cs, volume,
      dcUpper: c.addLineSeries({ ...line, lineStyle: LineStyle.Dashed }),
      dcLower: c.addLineSeries({ ...line, lineStyle: LineStyle.Dashed }),
      ema: c.addLineSeries({ ...line, lineWidth: 2 }),
    };
    chart.current = c;
    return () => {
      c.remove();
      chart.current = null;
      sets.current = null;
      lines.current = [];
    };
  }, []);

  useEffect(() => {
    const c = chart.current, s = sets.current;
    if (!c || !s) return;
    const pal = chartPalette();
    c.applyOptions({
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: pal.muted, fontFamily: pal.font, fontSize: 11 },
      grid: { vertLines: { color: pal.grid }, horzLines: { color: pal.grid } },
      rightPriceScale: { borderColor: pal.line },
      timeScale: { borderColor: pal.line, timeVisible: true, secondsVisible: false, rightOffset: 6, barSpacing: 8 },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: withAlpha(pal.text, 0.35), labelBackgroundColor: pal.accent, style: LineStyle.Dashed },
        horzLine: { color: withAlpha(pal.text, 0.35), labelBackgroundColor: pal.accent, style: LineStyle.Dashed },
      },
    });
    s.candles.applyOptions({ upColor: pal.up, downColor: pal.down, wickUpColor: pal.up, wickDownColor: pal.down });
    s.dcUpper.applyOptions({ color: withAlpha(pal.info, 0.75) });
    s.dcLower.applyOptions({ color: withAlpha(pal.info, 0.75) });
    s.ema.applyOptions({ color: withAlpha(pal.warn, 0.85) });
  }, [theme]);

  useEffect(() => {
    const c = chart.current, s = sets.current;
    if (!c || !s) return;
    const pal = chartPalette();
    const t = (ts: number) => chartTime(ts, tz) as UTCTimestamp;
    const tick = num(model?.tick ?? null) || 10 ** -dp;
    s.candles.applyOptions({ priceFormat: { type: "price", precision: dp, minMove: tick } });
    s.candles.setData(bars.map((b) => ({ time: t(b.time), open: b.open, high: b.high, low: b.low, close: b.close })));
    const showVol = bars.some((b) => b.volume > 0);
    s.volume.setData(showVol ? bars.map((b) => ({ time: t(b.time), value: b.volume, color: withAlpha(b.close >= b.open ? pal.up : pal.down, 0.32) })) : []);

    const dc = dcOk ? donchian(bars, dcN) : [];
    const em = overlays ? ema(bars.map((b) => b.close), EMA_N) : [];
    s.dcUpper.setData(dc.flatMap((d, i) => (d.upper === null ? [] : [{ time: t(bars[i]!.time), value: d.upper }])));
    s.dcLower.setData(dc.flatMap((d, i) => (d.lower === null ? [] : [{ time: t(bars[i]!.time), value: d.lower }])));
    s.ema.setData(em.flatMap((v, i) => (v === null ? [] : [{ time: t(bars[i]!.time), value: v }])));

    // the bot's entries and exits, snapped to the bar they happened in
    const span = RESOLUTION_S[resolution];
    const first = bars[0]?.time ?? Infinity, lastT = bars[bars.length - 1]?.time ?? -Infinity;
    const snap = (ts: number) => Math.min(lastT, Math.floor(ts / span) * span);
    const markers: SeriesMarker<Time>[] = [];
    for (const tr of trades) {
      if (tr.symbol !== model?.symbol) continue;
      const long = tr.side === "buy";
      if (tr.entry_ts >= first) markers.push({ time: t(snap(tr.entry_ts)), position: long ? "belowBar" : "aboveBar", shape: long ? "arrowUp" : "arrowDown", color: long ? pal.up : pal.down, text: long ? "BOT L" : "BOT S", id: `e${tr.id}` });
      if (tr.exit_ts !== null && tr.exit_ts >= first) {
        const pnl = Number(tr.pnl_usd ?? 0);
        markers.push({ time: t(snap(tr.exit_ts)), position: long ? "aboveBar" : "belowBar", shape: "circle", color: pnl >= 0 ? pal.up : pal.down, text: `${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}`, id: `x${tr.id}` });
      }
    }
    markers.sort((a, b) => (a.time as number) - (b.time as number));
    s.candles.setMarkers(markers);

    for (const l of lines.current) s.candles.removePriceLine(l);
    lines.current = [];
    const add = (pr: number | null, color: string, title: string, style: LineStyle, width: 1 | 2 = 1) => {
      if (pr !== null) lines.current.push(s.candles.createPriceLine({ price: pr, color, title, lineStyle: style, lineWidth: width, axisLabelVisible: true }));
    };
    if (series === "ltp") add(model?.mark ?? null, pal.accent, "MARK", LineStyle.Dotted);
    if (model?.position) {
      add(model.position.entry, withAlpha(pal.text, 0.9), "ENTRY", LineStyle.Dashed);
      add(model.position.stop, pal.down, "STOP", LineStyle.Solid, 2);
    }

    const key = `${model?.symbol}|${resolution}|${series}|${tz}|${live}`;
    if (fitKey.current !== key && bars.length) {
      fitKey.current = key;
      const n = bars.length;
      requestAnimationFrame(() => chart.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 120), to: n + 4 }));
    }
  }, [bars, trades, model?.symbol, model?.mark, model?.position, model?.tick, overlays, dcOk, dcN, tz, resolution, series, live, dp, theme]);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const h = (param: { time?: Time }) => setHover(param.time !== undefined ? byTime.get(param.time as number) ?? null : null);
    c.subscribeCrosshairMove(h);
    return () => c.unsubscribeCrosshairMove(h);
  }, [byTime]);

  const shown = hover ?? (bars.length ? { bar: bars[bars.length - 1]!, prev: bars[bars.length - 2] ?? null } : null);
  const chg = shown?.prev ? (shown.bar.close - shown.prev.close) / shown.prev.close : null;
  const tk = model?.ticker;
  const pos = model?.position;
  const funding = num(tk?.funding_rate_pct ?? null);
  const stat = (k: string, v: React.ReactNode, cls = "") => <div className="kv"><span className="k">{k}</span><span className={`v num ${cls}`}>{v}</span></div>;

  return (
    <section className="panel chart-panel" aria-label="Price chart">
      <div className="chart-head">
        <div className="chart-title">
          <span className="sym">{model?.symbol ?? "—"}</span>
          <span className={`px num ${sign(model?.change24?.pct ?? null)}`}>{fmtPrice(model?.last ?? null, model?.tick ?? undefined)}</span>
          <span className={`num ${sign(model?.change24?.pct ?? null)}`}>{fmtPct(model?.change24?.pct ?? null)}</span>
        </div>
        <div className="chart-meta">
          {stat("Mark", fmtPrice(model?.mark ?? null, model?.tick ?? undefined))}
          {tk ? stat("Index", fmtPrice(tk.index, model?.tick ?? undefined)) : null}
          {stat("24h high", fmtPrice(model?.range24?.high ?? null, model?.tick ?? undefined))}
          {stat("24h low", fmtPrice(model?.range24?.low ?? null, model?.tick ?? undefined))}
          {tk ? stat("24h volume", `$${compact(num(tk.turnover_usd_24h))}`) : null}
          {tk ? stat("Open interest", `$${compact(num(tk.oi_usd))}`) : null}
          {tk ? stat("Funding", funding === null ? "—" : `${funding.toFixed(4)}%`, funding !== null && funding < 0 ? "down" : "up") : null}
          {pos ? stat("Bot position", `${pos.side.toUpperCase()} ${pos.size}`, pos.side === "long" ? "up" : "down") : null}
        </div>
      </div>
      <div className="chart-toolbar">
        <div className="seg" role="group" aria-label="Resolution">
          {RESOLUTIONS.map((r) => (
            <button key={r} aria-pressed={r === resolution} onClick={() => p.onResolution(r)} disabled={!live && RESOLUTION_S[r] < 3600}>
              {r === "1d" ? "1D" : r.replace("h", "H")}
            </button>
          ))}
        </div>
        <div className="seg" role="group" aria-label="Price series">
          <button aria-pressed={series === "ltp"} onClick={() => p.onSeries("ltp")} title="Last traded price">Last</button>
          <button aria-pressed={series === "mark"} onClick={() => p.onSeries("mark")} title="Mark price (what the bot trades and stops on)">Mark</button>
        </div>
        <button className="btn" aria-pressed={overlays} onClick={() => p.onOverlays(!overlays)} title="Toggle S1 overlays (o)">
          <Icon name="layers" size={14} /> S1 {overlays ? "on" : "off"}
        </button>
        <span className="grow" />
        <span className={`pill ${live ? "up" : market === "off" ? "" : "warn"}`} title={live ? "Candles from the Delta demo exchange" : "Showing the bot's own 1h MARK bars"}>
          <span className={`dot ${live ? "pulse" : ""}`} />
          {live ? `Delta demo · ${series === "mark" ? "MARK" : "LTP"} · live` : market === "off" ? "bot bars · offline" : "exchange unreachable · bot bars"}
        </span>
      </div>
      <div className="chart-body">
        {shown ? (
          <div className="legend num">
            <span>O <b>{fmtNum(shown.bar.open, dp)}</b></span>
            <span>H <b>{fmtNum(shown.bar.high, dp)}</b></span>
            <span>L <b>{fmtNum(shown.bar.low, dp)}</b></span>
            <span>C <b className={sign(chg)}>{fmtNum(shown.bar.close, dp)}</b></span>
            <span className={sign(chg)}>{fmtPct(chg)}</span>
            {shown.bar.volume > 0 ? <span>V <b>{compact(shown.bar.volume)}</b></span> : null}
            {overlays ? (
              <>
                {dcOk ? <span className="ind"><i className="sw" style={{ background: "var(--info)" }} />Donchian {DONCHIAN_H}h</span> : <span className="ind muted">Donchian {DONCHIAN_H}h needs a longer window: use 15m+</span>}
                <span className="ind"><i className="sw" style={{ background: "var(--warn)" }} />EMA {EMA_N}</span>
              </>
            ) : null}
          </div>
        ) : null}
        <div ref={host} className="chart-canvas" />
        {!bars.length ? (
          <div className="empty">
            <div>
              <Icon name="activity" size={28} />
              <h4>{market === "connecting" ? "Connecting to Delta demo…" : !live && RESOLUTION_S[resolution] < 3600 ? "Intraday candles need market data" : "No candles yet"}</h4>
              <p>{market === "off" ? "Market data is off. Restart the dashboard without --offline to stream the demo exchange." : "Candles stream from the Delta demo exchange through this read-only server."}</p>
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
