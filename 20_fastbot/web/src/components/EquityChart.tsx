import { ColorType, createChart, CrosshairMode, LineStyle, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { TimeZoneMode } from "../lib/format";
import type { EquityPoint } from "../lib/metrics";
import { chartPalette, chartTime, withAlpha } from "../lib/model";
import type { Theme } from "../hooks/usePrefs";

/** Equity as a baseline area: green above the starting balance, red below. */
export function EquityChart({ points, tz, theme }: { points: EquityPoint[]; tz: TimeZoneMode; theme: Theme }) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Baseline"> | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const c = createChart(host.current, {
      autoSize: true,
      handleScroll: false,
      handleScale: false,
      rightPriceScale: { visible: false },
      leftPriceScale: { visible: false },
      timeScale: { visible: false, borderVisible: false },
    });
    series.current = c.addBaselineSeries({ lineWidth: 2, priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "price", precision: 2, minMove: 0.01 } });
    chart.current = c;
    return () => {
      c.remove();
      chart.current = null;
      series.current = null;
    };
  }, []);

  useEffect(() => {
    const c = chart.current, s = series.current;
    if (!c || !s) return;
    const p = chartPalette();
    c.applyOptions({
      // The main price chart keeps the TradingView logo; this tiny panel credits it in the status bar instead.
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: p.muted, fontFamily: p.font, fontSize: 10, attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: p.grid } },
      crosshair: { mode: CrosshairMode.Magnet, vertLine: { color: withAlpha(p.text, 0.3), labelVisible: false, style: LineStyle.Dashed }, horzLine: { visible: false, labelVisible: false } },
    });
    const base = points[0]?.value ?? 0;
    s.applyOptions({
      baseValue: { type: "price", price: base },
      topLineColor: p.up, topFillColor1: withAlpha(p.up, 0.28), topFillColor2: withAlpha(p.up, 0.02),
      bottomLineColor: p.down, bottomFillColor1: withAlpha(p.down, 0.02), bottomFillColor2: withAlpha(p.down, 0.28),
    });
    s.setData(points.map((pt) => ({ time: chartTime(pt.time, tz) as UTCTimestamp, value: pt.value })));
    c.timeScale().fitContent(); // a sparkline-style panel: always show the whole history
  }, [points, tz, theme]);

  return <div ref={host} className="eq-chart" aria-label="Equity curve" role="img" />;
}
