import { memo, useState } from "react";
import type { Book, Trades } from "../api/market";
import { compact, fmtNum, fmtPct, fmtTime, num, tickDecimals, type TimeZoneMode } from "../lib/format";
import type { SymbolModel } from "../lib/model";

export interface Level { price: number; size: number; total: number }

/** Parse one side, keep `rows` levels, and accumulate depth from the touch outwards. */
export function levels(side: [string, string][] | undefined, rows: number): Level[] {
  const out: Level[] = [];
  let total = 0;
  for (const [p, s] of side ?? []) {
    const price = num(p), size = num(s);
    if (price === null || size === null) continue;
    total += size;
    out.push({ price, size, total });
    if (out.length >= rows) break;
  }
  return out;
}

const Row = memo(function Row({ l, max, side, dp, mine }: { l: Level; max: number; side: "bid" | "ask"; dp: number; mine: boolean }) {
  return (
    <div className={`ob-row ${side} ${mine ? "mine" : ""}`} title={mine ? "The bot's stop or entry sits at this level" : undefined}>
      <i style={{ width: `${(l.total / max) * 100}%` }} />
      <span className="num px">{fmtNum(l.price, dp)}</span>
      <span className="num">{compact(l.size)}</span>
      <span className="num muted">{compact(l.total)}</span>
    </div>
  );
});

/** Exchange-style L2 book plus the tape, both public demo data. */
export function OrderBook({ model, book, trades, tz }: { model: SymbolModel | null; book: Book | null; trades: Trades | null; tz: TimeZoneMode }) {
  const [tab, setTab] = useState<"book" | "trades">("book");
  const dp = tickDecimals(model?.tick ?? null, 2);
  const rows = 12;
  const asks = levels(book?.asks, rows);
  const bids = levels(book?.bids, rows);
  const max = Math.max(1, asks[asks.length - 1]?.total ?? 0, bids[bids.length - 1]?.total ?? 0);
  const bestAsk = asks[0]?.price ?? null, bestBid = bids[0]?.price ?? null;
  const spread = bestAsk !== null && bestBid !== null ? bestAsk - bestBid : null;
  const mid = spread !== null ? (bestAsk! + bestBid!) / 2 : null;
  const tickN = num(model?.tick ?? null) ?? 0;
  const near = (px: number, target: number | null | undefined) => target !== null && target !== undefined && Math.abs(px - target) <= Math.max(tickN, 1e-12) * 0.5;
  const pos = model?.position;

  return (
    <section className="panel ob" aria-label="Order book and trades">
      <div className="tabs ob-tabs" role="tablist">
        <button role="tab" className="tab" aria-selected={tab === "book"} onClick={() => setTab("book")}>Order book</button>
        <button role="tab" className="tab" aria-selected={tab === "trades"} onClick={() => setTab("trades")}>Trades</button>
      </div>
      {tab === "book" ? (
        <div className="ob-body">
          <div className="ob-head"><span>Price</span><span>Size</span><span>Total</span></div>
          <div className="ob-side asks">
            {[...asks].reverse().map((l) => <Row key={`a${l.price}`} l={l} max={max} side="ask" dp={dp} mine={near(l.price, pos?.stop) || near(l.price, pos?.entry)} />)}
          </div>
          <div className="ob-mid">
            <span className={`num big ${model?.change24 && model.change24.pct >= 0 ? "up" : "down"}`}>{fmtNum(model?.last ?? mid, dp)}</span>
            <span className="num muted" title="Mark price">M {fmtNum(model?.mark ?? null, dp)}</span>
            <span className="num muted" title="Spread">{spread === null ? "—" : `${fmtNum(spread, dp)} · ${fmtPct(mid ? spread / mid : null, 3, false)}`}</span>
          </div>
          <div className="ob-side bids">
            {bids.map((l) => <Row key={`b${l.price}`} l={l} max={max} side="bid" dp={dp} mine={near(l.price, pos?.stop) || near(l.price, pos?.entry)} />)}
          </div>
          {!book ? <div className="no-rows"><b>Waiting for the book</b>Streaming from the Delta demo exchange.</div> : null}
        </div>
      ) : (
        <div className="ob-body">
          <div className="ob-head"><span>Price</span><span>Size</span><span>Time</span></div>
          <div className="ob-trades">
            {(trades?.trades ?? []).slice(0, 40).map(([ts, p, s, side], i) => (
              <div key={`${ts}-${i}`} className="ob-row plain">
                <span className={`num px ${side === "buy" ? "up" : "down"}`}>{fmtNum(num(p), dp)}</span>
                <span className="num">{compact(num(s))}</span>
                <span className="num muted">{fmtTime(ts, tz)}</span>
              </div>
            ))}
            {!trades ? <div className="no-rows"><b>Waiting for trades</b>Public tape from the Delta demo exchange.</div> : null}
          </div>
        </div>
      )}
    </section>
  );
}
