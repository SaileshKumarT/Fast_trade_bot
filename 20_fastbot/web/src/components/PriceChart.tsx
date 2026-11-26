import {
  ColorType, createChart, CrosshairMode, LineStyle,
  type IChartApi, type IPriceLine, type ISeriesApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import type { TradeRow } from "../api/types";
import { fmtNum, fmtPct, fmtPrice, sign, tickDecimals, type TimeZoneMode } from "../lib/format";
import { aggregate, type Bar, donchian, ema } from "../lib/metrics";
import { chartPalette, chartTime, type SymbolModel, withAlpha } from "../lib/model";
import type { Theme, Timeframe } from "../hooks/usePrefs";
import { Icon } from "./Icon";

const TF_HOURS: Record<Timeframe, number> = { "1H": 1, "4H": 4, "1D": 24 };
const DONCHIAN_N = 48; // S1 breakout lookback (1h bars)
const EMA_N = 50; // S1 regime filter length

interface Props {
  model: SymbolModel | null;
  trades: TradeRow[];
  timeframe: Timeframe;
  onTimeframe: (tf: Timeframe) => void;
  overlays: boolean;
  onOverlays: (v: boolean) => void;
  tz: TimeZoneMode;
  theme: Theme;
}

interface Series {
  candles: ISeriesApi<"Candlestick">;
  volume: ISeriesApi<"Histogram">;
  dcUpper: ISeriesApi<"Line">;
  dcLower: ISeriesApi<"Line">;
  ema: ISeriesApi<"Line">;
}

type Legend = { bar: Bar; prev: Bar | null } | null;

export function PriceChart({ model, trades, timeframe, onTimeframe, overlays, onOverlays, tz, theme }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<Series | null>(null);
  const lines = useRef<IPriceLine[]>([]);
  const fitKey = useRef<string>("");
  const [legend, setLegend] = useState<Legend>(null);

  const hours = TF_HOURS[timeframe];
  const bars = useMemo(() => aggregate(model?.bars ?? [], hours), [model?.bars, hours]);
  const byTime = useMemo(() => new Map(bars.map((b, i) => [chartTime(b.time, tz), { bar: b, prev: bars[i - 1] ?? null }])), [bars, tz]);
  const dp = tickDecimals(model?.tick ?? null, 2);

  // create once
  useEffect(() => {
    if (!host.current) return;
    const c = createChart(host.current, { autoSize: true });
    const candles = c.addCandlestickSeries({ borderVisible: false, priceLineVisible: false });
    const volume = c.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    candles.priceScale().applyOptions({ scaleMargins: { top: 0.1, bottom: 0.2 } });
    const line = { lineWidth: 1 as const, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    const dcUpper = c.addLineSeries({ ...line, lineStyle: LineStyle.Dashed });
    const dcLower = c.addLineSeries({ ...line, lineStyle: LineStyle.Dashed });
    const emaS = c.addLineSeries({ ...line, lineWidth: 2 });
    chart.current = c;
    series.current = { candles, volume, dcUpper, dcLower, ema: emaS };
    return () => {
      c.remove();
      chart.current = null;
      series.current = null;
      lines.current = [];
    };
  }, []);

  // theme
  useEffect(() => {
    const c = chart.current, s = series.current;
    if (!c || !s) return;
    const p = chartPalette();
    c.applyOptions({
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: p.muted, fontFamily: p.font, fontSize: 11 },
      grid: { vertLines: { color: p.grid }, horzLines: { color: p.grid } },
      rightPriceScale: { borderColor: p.line },
      timeScale: { borderColor: p.line, timeVisible: true, secondsVisible: false, rightOffset: 6, barSpacing: 8 },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: withAlpha(p.text, 0.35), labelBackgroundColor: p.accent, style: LineStyle.Dashed },
        horzLine: { color: withAlpha(p.text, 0.35), labelBackgroundColor: p.accent, style: LineStyle.Dashed },
      },
    });
    s.candles.applyOptions({ upColor: p.up, downColor: p.down, wickUpColor: p.up, wickDownColor: p.down });
    s.dcUpper.applyOptions({ color: withAlpha(p.info, 0.75) });
    s.dcLower.applyOptions({ color: withAlpha(p.info, 0.75) });
    s.ema.applyOptions({ color: withAlpha(p.warn, 0.85) });
  }, [theme]);

  // data
  useEffect(() => {
    const c = chart.current, s = series.current;
    if (!c || !s) return;
    const p = chartPalette();
    const t = (ts: number) => chartTime(ts, tz) as UTCTimestamp;
    const tick = Number(model?.tick ?? 0) || 10 ** -dp;
    s.candles.applyOptions({ priceFormat: { type: "price", precision: dp, minMove: tick } });
    s.candles.setData(bars.map((b) => ({ time: t(b.time), open: b.open, high: b.high, low: b.low, close: b.close })));
    s.volume.setData(bars.map((b) => ({ time: t(b.time), value: b.volume, color: withAlpha(b.close >= b.open ? p.up : p.down, 0.32) })));

    // S1 overlays: Donchian(48 x 1h) breakout channel + EMA(50) trend line, both on the visible timeframe
    const dcN = Math.max(2, Math.round(DONCHIAN_N / hours));
    const dc = overlays ? donchian(bars, dcN) : [];
    const em = overlays ? ema(bars.map((b) => b.close), EMA_N) : [];
    s.dcUpper.setData(dc.flatMap((d, i) => (d.upper === null ? [] : [{ time: t(bars[i]!.time), value: d.upper }])));
    s.dcLower.setData(dc.flatMap((d, i) => (d.lower === null ? [] : [{ time: t(bars[i]!.time), value: d.lower }])));
    s.ema.setData(em.flatMap((v, i) => (v === null ? [] : [{ time: t(bars[i]!.time), value: v }])));

    // trade markers, snapped to the bar they happened in
    const span = hours * 3600;
    const first = bars[0]?.time ?? Infinity, last = bars[bars.length - 1]?.time ?? -Infinity;
    const snap = (ts: number) => Math.min(last, Math.floor(ts / span) * span);
    const markers: SeriesMarker<Time>[] = [];
    for (const tr of trades) {
      if (tr.symbol !== model?.symbol) continue;
      if (tr.entry_ts >= first) {
        const long = tr.side === "buy";
        markers.push({ time: t(snap(tr.entry_ts)), position: long ? "belowBar" : "aboveBar", shape: long ? "arrowUp" : "arrowDown", color: long ? p.up : p.down, text: long ? "L" : "S", id: `e${tr.id}` });
      }
      if (tr.exit_ts !== null && tr.exit_ts >= first) {
        const pnl = Number(tr.pnl_usd ?? 0);
        markers.push({ time: t(snap(tr.exit_ts)), position: tr.side === "buy" ? "aboveBar" : "belowBar", shape: "circle", color: pnl >= 0 ? p.up : p.down, text: `${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}`, id: `x${tr.id}` });
      }
    }
    markers.sort((a, b) => (a.time as number) - (b.time as number));
    s.candles.setMarkers(markers);

    // price lines: mark, entry, protective stop
    for (const l of lines.current) s.candles.removePriceLine(l);
    lines.current = [];
    const add = (price: number | null, color: string, title: string, style: LineStyle, width: 1 | 2 = 1) => {
      if (price === null) return;
      lines.current.push(s.candles.createPriceLine({ price, color, title, lineStyle: style, lineWidth: width, axisLabelVisible: true }));
    };
    add(model?.mark ?? null, p.accent, "MARK", LineStyle.Dotted);
    if (model?.position) {
      add(model.position.entry, withAlpha(p.text, 0.9), "ENTRY", LineStyle.Dashed);
      add(model.position.stop, p.down, "STOP", LineStyle.Solid, 2);
    }

    const key = `${model?.symbol}|${timeframe}|${tz}`;
    if (fitKey.current !== key && bars.length) {
      fitKey.current = key;
      const n = bars.length;
      // after autoSize has measured the canvas; a range set at width 0 is silently ignored
      requestAnimationFrame(() => chart.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 120), to: n + 4 }));
    }
  }, [bars, trades, model?.symbol, model?.mark, model?.position, model?.tick, overlays, tz, hours, timeframe, dp, theme]);

  // OHLC legend follows the crosshair, falls back to the latest bar
  useEffect(() => {
    const c = chart.current, s = series.current;
    if (!c || !s) return;
    const handler = (param: { time?: Time }) => setLegend(param.time !== undefined ? byTime.get(param.time as number) ?? null : null);
    c.subscribeCrosshairMove(handler);
    return () => c.unsubscribeCrosshairMove(handler);
  }, [byTime]);

  const shown = legend ?? (bars.length ? { bar: bars[bars.length - 1]!, prev: bars[bars.length - 2] ?? null } : null);
  const chg = shown && shown.prev ? (shown.bar.close - shown.prev.close) / shown.prev.close : null;
  const pos = model?.position;

  return (
    <section className="panel chart-panel" aria-label="Price chart">
      <div className="chart-head">
        <div className="chart-title">
          <span className="sym">{model?.symbol ?? "—"}</span>
          <span className={`px num ${sign(model?.change24?.pct ?? null)}`}>{fmtPrice(model?.mark ?? null, model?.tick ?? undefined)}</span>
          <span className={`num ${sign(model?.change24?.pct ?? null)}`}>{fmtPct(model?.change24?.pct ?? null)}</span>
        </div>
        <div className="chart-meta">
          <div className="kv"><span className="k">24h high</span><span className="v num">{fmtPrice(model?.range24?.high ?? null, model?.tick ?? undefined)}</span></div>
          <div className="kv"><span className="k">24h low</span><span className="v num">{fmtPrice(model?.range24?.low ?? null, model?.tick ?? undefined)}</span></div>
          <div className="kv"><span className="k">Series</span><span className="v">Mark · Perp</span></div>
          {pos ? (
            <div className="kv"><span className="k">Position</span><span className={`v num ${pos.side === "long" ? "up" : "down"}`}>{pos.side.toUpperCase()} {pos.size}</span></div>
          ) : null}
        </div>
        <div className="chart-tools">
          <div className="seg" role="group" aria-label="Timeframe">
            {(Object.keys(TF_HOURS) as Timeframe[]).map((tf) => (
              <button key={tf} aria-pressed={tf === timeframe} onClick={() => onTimeframe(tf)} title={`${tf} candles`}>{tf}</button>
            ))}
          </div>
          <button className={`btn ${overlays ? "" : ""}`} aria-pressed={overlays} onClick={() => onOverlays(!overlays)} title="Toggle S1 overlays (o)">
            <Icon name="layers" size={14} /> S1 {overlays ? "on" : "off"}
          </button>
        </div>
      </div>
      <div className="chart-body">
        {shown ? (
          <div className="legend num">
            <span>O <b>{fmtNum(shown.bar.open, dp)}</b></span>
            <span>H <b>{fmtNum(shown.bar.high, dp)}</b></span>
            <span>L <b>{fmtNum(shown.bar.low, dp)}</b></span>
            <span>C <b className={sign(chg)}>{fmtNum(shown.bar.close, dp)}</b></span>
            <span className={sign(chg)}>{fmtPct(chg)}</span>
            {overlays ? (
              <>
                <span className="ind"><i className="sw" style={{ background: "var(--info)" }} />Donchian {DONCHIAN_N}h</span>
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
              <h4>{model ? "Waiting for the first closed bar" : "No symbols yet"}</h4>
              <p>{model ? "The bot writes 1h mark-price bars after its first hourly cycle. Prices, positions and the journal update meanwhile." : "Start the bot, or run the dashboard with --demo to explore simulated data."}</p>
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
