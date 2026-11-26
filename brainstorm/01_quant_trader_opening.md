# Round 1 — Opening Position: Senior Quant Trader

> Author role: Senior Quant Trader (systematic crypto-derivatives). Audience: Senior Software Developer (debate partner), Senior Quant Researcher (judge), Tester.
> Sources: `DELTA_DEMO_BOT_REFERENCE.md` (cited as §x.y) and `exchange_tests/results/*.json`. No orders were placed for this write-up.

---

## 0. The one-paragraph version

A bot that "confidently makes orders and makes profits" is two different products glued together. The first product, **confidence in orders**, is an engineering and risk problem that we *can* solve completely on demo: every order is valid, idempotent, protected by a server-side stop, sized from a risk budget, and the bot always knows its true position. The second product, **profit**, is a statistical claim that demo is structurally unable to prove, because the demo order book is synthetic (§16: "fills, slippage and queue position do not reflect reality") and the account holds only ~$198 of virtual USD (§24.5). So my position is: **build the bot so that the order-confidence layer is production-grade and the profit layer is honest** — a small number of slow, cost-robust, mark-price-referenced strategies whose edge we measure on *real price history* (candles track the real index, §16), whose costs we model *pessimistically* (GST-inclusive fees, §10.3), and whose demo run is treated as an *execution rehearsal and model-vs-reality reconciliation*, not as evidence of alpha. Survival first, edge second, and never confuse the two.

---

## 1. Philosophy: what is realistic, what is fantasy

### 1.1 What the venue actually gives us

Facts from the reference that shape everything:

| Fact | Source | Trading consequence |
|---|---|---|
| Taker 0.05% + 18% GST = **0.059%**, maker ≈ **0.0236%** | §10.3 | Taker round trip ≈ **0.118%** of notional. At 10x that is ~1.2% of margin per round trip. Any strategy with an average gross move per trade under ~0.3% is dead on arrival. |
| Demo book is synthetic/thin; queue position and slippage are unrealistic | §16 | **Market making and anything microstructure-based cannot be validated on demo.** Fill rates you observe are not the fill rates you would get. |
| Prices track the real index closely; mark price is index-based | §16, §11.6 | Directional signals computed on mark/index **are** real signals. Candle history (`MARK:BTCUSD`, `.DEXBTUSD`) is usable research data. |
| BTCUSD spread 0.5 at ~60.7k (≈0.8 bp), thousands of contracts at top of book | §22, `public_rest.json` | For our size (single-digit contracts) market-order slippage on demo is ~0. That is *optimistic*; live will be worse. |
| Funding rate on demo is flat **0.01% per 8 h**, `FUNDING:` candles show o=h=l=c=0.01 for all 20 samples, `annualized_funding: "0"` | §10.4, `public_rest.json` | Funding here looks like a **constant interest-component floor**, not a market signal. A "funding arbitrage" strategy has no variance to exploit on demo. (Shorts *receive* ~0.03%/day ≈ 11% annualized; that is a small tailwind/headwind, not a strategy.) |
| Account equity ≈ **$198** virtual | §24.5 | BTCUSD contract = 0.001 BTC ≈ $60 notional. **One contract is 30% of equity at 1x.** Sizing granularity is our biggest practical constraint. ETHUSD (0.01 ETH/contract) and smaller-notional perps give finer granularity. |
| Isolated margin is the account mode; 1 BTC contract at 10x has liquidation ≈ 9.8% away | §10.1, §24.5 | Isolated margin bounds per-position loss — good. Liquidation distance must be ≫ stop distance by design. |
| Dead Man Switch cancels **pending stops** too | §14, §24.5 | A crash leaves positions naked. This interacts with how we protect positions (see §4). |
| REST latency ~230 ms median; WS ~100 ms publish-to-receive | §24.3 | We are not a latency player. Anything that requires reacting in < 1 s is out of scope. |
| `limit_price: "0"` accepted as 0.1; off-tick prices silently truncated; price band 100% | §24.5 | The exchange will happily execute a catastrophic order. **The risk layer, not the exchange, is our last line of defence.** |

### 1.2 What is fantasy

1. **"The bot will make money on demo, therefore it will make money live."** Demo PnL is optimistic by construction (§16). Fills are free and instant; adverse selection does not exist. A demo equity curve is an *upper bound*, not an estimate.
2. **Market making / scalping as the first strategy.** On a synthetic book, your quotes get filled by a simulator, not by informed flow. You will measure a spread-capture edge that does not exist. Also the 100-open-order cap (§8.7), ~230 ms REST latency and coarse BTC contract size make it a poor fit.
3. **High-frequency signals on 1m bars with taker execution.** 0.118% round trip versus a typical 1-minute BTC move of a few bps: negative expectancy before you start.
4. **Funding carry as an edge on demo.** The rate is pinned (see table). Nothing to harvest except a fixed, tiny drift, and a proper carry trade needs a spot hedge we can barely express (3 spot pairs, $198).
5. **Optimising 12 parameters on 6 months of 15m candles and calling the result "edge".** That is a description of noise.

### 1.3 What is realistic

- **Slow directional strategies on liquid perps (BTC, ETH, maybe SOL)**: time-series momentum / trend following on 1h–4h bars, and volatility-filtered breakout. These are the most robust documented anomalies in crypto, they trade rarely (fees matter less), they work with server-side stops, and they can be researched on years of real candle data because demo prices track the index.
- **A conservative, regime-gated mean-reversion sleeve** as a second, *diversifying* strategy, only once the first is live and reconciled.
- **Maker-preferred execution** (post-only entries with a bounded chase, §8.2) as an *execution* improvement worth ~0.035% per side — that is a real, measurable edge even on demo, because the fee schedule is real even if fills are not.
- Realistic target for a well-built trend sleeve on BTC/ETH: **Sharpe 0.5–1.0 after costs, long multi-week flat periods, 30–45% hit rate with positive skew.** Anyone promising a smooth daily-profit curve from this venue is selling something.

### 1.4 The trader's hierarchy (non-negotiable ordering)

1. **Never die**: no liquidation, no unknown position, no naked exposure after a crash, no runaway order loop.
2. **Know your state**: position, open orders, PnL, and costs are always reconciled with the exchange (§18.4.1).
3. **Control costs**: every trade must clear a pre-computed cost hurdle.
4. **Then, and only then, edge.**

A bot that does 1–3 perfectly and has zero edge loses slowly and predictably (fees + funding). A bot with "edge" that fails at 1 loses everything once. I will always trade the first for the second.

---

## 2. Decomposition into parts (trader's view)

I propose **ten parts**. The guiding principle: a part is separate when it has a different *failure mode*, a different *clock*, or a different *owner of truth*. I flag where I think merging is fine.

### P1. Exchange Gateway (REST + WS transport, signing, rate limiting, error taxonomy)
- **Purpose:** turn exchange quirks into clean typed events and typed errors. Owns §5 signing, §6 envelopes (both error shapes, HTML 403s), §12.2 error classes, §13 token bucket, §11 reconnect/heartbeat watchdog.
- **In:** config, keys. **Out:** `MarketEvent`, `AccountEvent`, typed exceptions (`FatalConfig`, `Transient`, `RiskReject`, `StateAlreadyChanged`, `UnknownOutcome`).
- **Why separate:** this is the developer's domain and the most bug-prone. Strategy code must never see a raw JSON dict or an HTTP status.
- **Good looks like (trader terms):** zero orders whose outcome is "unknown" for more than a few seconds; zero 429s in normal running; every rejection mapped to a policy.

### P2. Market Data & Market State
- **Purpose:** one consistent picture of the market per symbol: mark price, index (spot) price, best bid/ask, last trades, closed candles, funding, `trading_status`, plus a **staleness clock** per feed.
- **In:** public WS (`ob_l1`, `mark_price`, `candlestick_*`, `funding_rate`, `system_status`) + private-endpoint `product_updates` (§11.1 matrix), REST candle warm-up (sorted ascending, forming bar dropped, §7.1/§24.2).
- **Out:** `MarketSnapshot`, `BarClosed(symbol, tf, bar)` events; `is_tradeable(symbol)` boolean.
- **Trader requirement:** **signals are computed on closed bars of MARK price** (or traded price, decided per strategy and *the same in backtest and live*); stops trigger on mark (§10.5). The bar-close rule (`cst` changes ⇒ previous bar final, §11.6) must be identical to the backtester's.
- **Good:** bar-for-bar identical OHLC between live-built bars and later REST history for the same period (we will test this — it is the cheapest overfitting/lookahead detector there is).

### P3. Research & Backtest Engine (offline)
- **Purpose:** download history (paging 4000-candle windows, §7.1), compute features, simulate strategies **with the exact same strategy code** as live, with GST-inclusive fees, pessimistic slippage, funding accrual every 8 h, stop triggering on mark, and integer-contract sizing against a ~$200 account.
- **Out:** trade lists, equity curves, metrics, parameter-stability reports.
- **Why separate:** it runs on a different clock (offline), but it **shares** P4 and P5 code. If the backtester re-implements the strategy, we will be backtesting a different strategy from the one we trade. This is my hardest requirement (see §7).
- **Good:** live paper-signal log and backtest-over-the-same-period produce the **same trades** (same timestamps, same sides, same sizes ±0).

### P4. Strategy (pure signal → target position)
- **Purpose:** map `(MarketState, own position, bar history)` → **target position in risk units** plus stop/target levels and an urgency flag. No I/O, no exchange concepts (§18.4.2).
- **Out:** `TargetIntent(symbol, direction, conviction ∈ [0,1], stop_price, take_profit?, max_holding_time, urgency)`.
- **Why separate:** testability, backtest/live parity, and so that multiple strategies can be compared on equal footing. I deliberately make the strategy output a **target**, not "buy 3 contracts" — sizing is not the strategy's job.

### P5. Risk & Sizing (pre-trade)
- **Purpose:** convert intents into **approved orders** in integer contracts, or reject. Owns per-trade risk, leverage, max position, notional caps, liquidation buffer, cost hurdle, daily/total loss state, and the market-status gate.
- **In:** intents, `AccountState` (equity = wallet balance + unrealized, `available_balance` §7.4), product specs (contract_value, tick, `position_size_limit`).
- **Out:** `ApprovedOrderPlan` (entry + mandatory protective stop) or `Rejection(reason)`.
- **Why separate:** it is the only component allowed to say "no", and it must be impossible to bypass (§18.4.3).
- **Good:** realized loss per losing trade clusters tightly around the budgeted 1R; no trade ever exceeds 1.5R loss except by documented gap/slippage events.

### P6. Execution / Order Manager
- **Purpose:** get the approved plan filled at low cost and **guarantee protection**: place entry (post-only with bounded chase, or IOC/market when urgency demands), attach/maintain the server-side stop, handle partial fills, cancel orphan stops after exit (§24.5 "orphan stops"), resolve unknown outcomes by `client_order_id` (§8.8).
- **Out:** orders/fills, `ExecutionReport` with **arrival price, fill price, slippage, fees, maker/taker share** for each trade.
- **Why separate:** execution quality is a P&L line of its own. I want it measured independently of signal quality ("implementation shortfall").
- **Good:** every open position has exactly one live reduce-only stop at all times; median slippage vs arrival mark ≤ model; maker share on entries > 60%.

### P7. Account State, Portfolio & PnL Accounting
- **Purpose:** the bot's book: positions, open orders, fills, realized/unrealized PnL, fees (with GST), funding, equity curve, high-water mark, and **PnL attribution** (signal vs execution vs fees vs funding).
- **In:** private WS (`orders`, `positions`, `v2/user_trades`, `margins`), REST reconciliation.
- **Out:** `AccountState`, daily PnL, attribution, persisted to SQLite.
- **Why separate from P6:** P6 *acts*; P7 *keeps the books*. Traders never let the person who executes also be the person who marks the book. Merging them hides errors.
- **Good:** bot equity matches `GET /v2/wallet/balances` to the cent after every reconcile; fees match wallet `commission` transactions (§24.5).

### P8. Reconciler
- **Purpose:** every 30–60 s and after any reconnect/error/maintenance, compare P7 with REST truth (`/v2/positions`, `/v2/orders`, balances) and repair. Gap detection on `se`/`seq_no` (§11.7).
- **Why separate:** different clock, and it is the safety net for P1/P6/P7 bugs. Could live inside P7 code-wise; I want it as a separately-tested responsibility.
- **Good:** mismatch count trends to zero; any mismatch on *position size* immediately halts entries.

### P9. Safety Layer: Kill Switches, Dead Man Switch, Market-Status Guard
- **Purpose:** the circuit breakers: daily loss limit, drawdown limit, runaway-order limit, stale-data block, feed-down block, maintenance/auction handling (§15), DMS heartbeat with `process_enabled` check (§14), graceful shutdown.
- **Why separate from P5:** P5 judges *individual trades*; P9 judges *whether the bot may trade at all*. Different state machine: `RUNNING → REDUCE_ONLY → FLATTEN → HALTED`, and HALTED requires a **human** to reset.
- **Good:** in chaos tests (kill process, drop WS, fake maintenance), the bot ends in a known, safe state 100% of the time.

### P10. Monitoring, Journal & Evaluation
- **Purpose:** trade journal (why each trade, expected vs actual), live metrics vs backtest expectations, alerts. Includes the **"model vs reality" report**: backtest-predicted fills/costs for the live period vs actual.
- **Good:** I can answer "why did we lose money yesterday?" in under 5 minutes from the journal alone.

### Merging that I accept
- P1 is one package with sub-modules (REST/WS); fine.
- P8 can physically live in P7's package.
- P10's alerting can start as structured logs + a daily report script.

### Merging that I reject
- Strategy + Sizing (P4+P5): no. Strategies that size themselves always end up taking more risk when they "feel" confident.
- Execution + Accounting (P6+P7): no, as above.
- Risk (P5) + Safety (P9): tempted, but no — per-trade and per-bot state machines fail differently.

---

## 3. Strategy candidates

All costs below use §10.3 GST-inclusive rates: taker 0.059%, maker 0.0236%. Assume pessimistic extra slippage of **2 bp per taker fill** for live-readiness (demo shows ~0, §22, but we model live).

### S1. Time-series trend / Donchian-ATR breakout on BTCUSD and ETHUSD (BUILD FIRST)

- **Data:** 1h closed bars of traded price for signals; mark price for stops. 4h bars as regime filter.
- **Entry (long; short is symmetric):**
  - Close of 1h bar > highest high of prior N bars (N = 48 baseline; research grid {24, 48, 96}), **and**
  - 4h regime: close > EMA(50) on 4h (no counter-trend breakouts), **and**
  - Volatility gate: ATR(14,1h)/price between the 10th and 90th percentile of its trailing 60-day distribution (skip dead markets where fees dominate, skip panic where stops gap).
- **Stop:** initial stop = entry − 2.5 × ATR(14,1h), server-side, `stop_trigger_method: mark_price`, `reduce_only` (§8.2). Then a **chandelier trail**: max(high since entry) − 3 × ATR, ratcheted only in the favourable direction, implemented by editing the stop with `PUT /v2/orders` (§24.5 says this works for stop legs).
- **Exit:** trailing stop, or opposite breakout of N/2 bars (Donchian exit), or regime flip, or max holding 10 days.
- **Sizing:** risk 0.5–1.0% of equity per trade (see §4), contracts = floor(risk$ / (stop_distance × contract_value)).
- **Costs:** entry maker (post-only, chase up to 2 ticks for ≤ 1 bar, else IOC taker if breakout is still valid) + exit taker (stop). Round trip ≈ 0.024% + 0.059% + 2bp ≈ **0.10%**. Typical 2.5×ATR(1h) on BTC is ~1.5–3%, so cost is ~3–7% of 1R. Survivable.
- **Expected profile:** 35–45% hit rate, average win 2–3R, 3–8 trades/month per symbol, long flat periods.
- **Why first:**
  1. Most robust, least parameter-sensitive family; edge is in *price history*, which demo tracks faithfully.
  2. Low trade frequency → fees and demo-fill unrealism barely matter → demo results are *closest to transferable*.
  3. It exercises the entire critical path that matters for safety: entry, server-side stop, stop editing, exits, orphan cleanup, funding accrual over multi-day holds.
  4. Backtest/live parity is easy to check on hourly bars.

**The sizing problem with $198:** at 1% risk ($1.98) and a BTC stop of ~2% ($1,200 on a ~$60k BTC), 1 contract (0.001 BTC) risks $1.20. So we can hold **1 BTC contract** at ~0.6% risk; 2 contracts would be 1.2%. ETH contracts are ~4–6x finer in notional, which gives better granularity — another reason to run ETHUSD alongside BTCUSD. **I want the judge to rule on whether we ask the user to top up / reset the demo balance (§23.6) to something like $5–10k**, so that sizing is continuous and the risk framework is meaningful. With $198, rounding error is a material share of the risk budget, and the "minimum 1 contract" floor can force over-risking — the risk layer must then **skip** the trade, not round up.

### S2. Short-horizon mean reversion to VWAP/Bollinger in a ranging regime (BUILD SECOND, maybe)

- **Regime gate:** only when 4h ADX(14) < 20 and S1 is flat on that symbol (avoid fighting the trend sleeve).
- **Entry:** 15m close outside a 2.5σ Bollinger band (20) *and* RSI(2) extreme; enter with **post-only limit** at the band, valid 2 bars.
- **Exit:** take profit at the 20-bar mean (limit, maker); stop at 1.5 × ATR(15m) beyond entry (server-side mark stop); time stop 12 bars.
- **Costs:** maker in + maker out ≈ 0.047% when it works; stop exits are taker (≈ 0.083%). Typical target distance on 15m BTC ≈ 0.3–0.6% → cost is 10–25% of the gross target. **This is marginal**, and on demo maker fill rates are fiction (§16), so the backtest must assume limit fills only when price trades *through* the limit by ≥ 1 tick.
- **Why second:** diversifies S1 (makes money in ranges where trend bleeds), but its edge is thin and execution-sensitive; it should only be traded once P6's execution metrics are trustworthy.

### S3. Funding / basis tilt (RESEARCH ONLY, not a standalone strategy)

- On live venues, extreme positive funding (crowded longs) has mild negative predictive value for returns over the next 1–3 days, and funding carry can be harvested delta-neutral against spot.
- On demo: funding is pinned at 0.01%/8h (`FUNDING:BTCUSD` constant), `annualized_funding: "0"`, and our spot hedge capacity is ~nil. **No edge to build here.**
- What we *do* use: (a) the funding accrual in PnL and backtests (shorts receive ~0.03%/day — material for 10-day holds: ~0.3% of notional); (b) a **funding-time guard**: avoid opening a new position in the last ~10 minutes before `nfr` if it would pay funding immediately for no benefit; (c) a placeholder `basis = (mark − index)/index` feature (`mark_basis` in ticker, §7.1) logged for future research.

### S4. (Explicitly rejected for now) Market-making-lite / grid
- Rejected for demo validation reasons (§1.2). The infrastructure (batch orders, post-only, self-trade avoidance §9, DMS with `spreads` action §14) is there if we ever go live with real data — but any demo PnL from it would be meaningless.

**Portfolio of S1 across BTC + ETH** is my MVP. Correlation between the two is high (~0.8), so total risk caps must treat them as one bet most of the time.

---

## 4. Risk framework

All limits live in `config.yaml`, are loaded at startup, printed, and are **immutable while running** (changing a limit requires a restart — an intentional friction).

### 4.1 Per-trade
- **Risk per trade (1R):** 0.75% of equity baseline (range 0.5–1.0%). Defined as `contracts × contract_value × |entry − stop|` **plus** estimated round-trip fees.
- **Every position has a server-side stop before it is considered "open"** (§19 "server-side stop on every position"). Entry orders use attached brackets when flat (`bracket_stop_loss_price`, §8.2) so protection exists the instant the fill happens. If the bracket attach fails, the position is closed at market. "Naked for more than 5 s" is a severity-1 event.
- **Integer rounding rule:** always round contracts **down**. If floor(contracts) = 0, **skip the trade** (never round up to 1 when that exceeds the risk budget by > 50%).
- **Cost hurdle:** reject trades where `expected_round_trip_cost > 15% of 1R`.
- **Sanity band:** limit prices within ±2% of mark, stops within ±15% (the exchange band is 100% and accepts `"0"` as 0.1, §24.5).

### 4.2 Position and leverage
- **Leverage is a margin setting, not a risk setting.** Risk is set by stop distance and size. I set **exchange leverage = 5x** explicitly at startup (§10.2) for both BTC and ETH, which with isolated margin puts liquidation ~19% away — far beyond any stop (≤ ~6%).
- **Liquidation buffer rule:** for every position, `|mark − liquidation_price| ≥ 3 × |mark − stop_price|`. If violated (e.g. a gap), add isolated margin (`change_margin`, §7.3) or reduce. `auto_topup`: **off** — I prefer a known, bounded isolated loss to silent wallet drain; the bot handles margin explicitly.
- **Effective portfolio leverage cap:** total gross notional ≤ 3 × equity; per-symbol notional ≤ 2 × equity.
- **Correlated risk cap:** sum of open risk across BTC+ETH in the same direction ≤ 1.5R.
- **Max open positions:** 1 per symbol per strategy; no pyramiding in v1.

### 4.3 Daily and drawdown
- **Daily loss limit:** −2.5% of start-of-day equity (≈ 3R) → state `REDUCE_ONLY` for the rest of the UTC day: no new entries, existing stops keep working.
- **Hard daily stop:** −4% → `FLATTEN` (cancel all, close all reduce-only, §8.6, §7.3) → `HALTED` until human reset.
- **Drawdown kill:** −12% from equity high-water mark → `HALTED`, strategy goes back to research. On the real distribution of a 0.75%-risk trend system, a 12% drawdown is within reach but rare; hitting it means "re-examine", not "push through".
- **Loss-streak throttle:** after 6 consecutive losers, halve risk per trade until the next winner. (Trend systems produce streaks; this keeps a broken model from bleeding at full size.)
- **Runaway-loop guard:** > 10 order placements per minute per symbol, or > 3 consecutive rejections of the same kind → `HALTED`.

### 4.4 Dead Man Switch (§14) — my specific position
The DMS cancels **pending stops** too (§14, §24.5). For a stop-protected directional book, a crash therefore leaves positions *naked* — precisely when no one is watching. Options:
1. Scope DMS with `impact: "products"` to products we only *quote* on (none in v1) → effectively no DMS.
2. Use DMS everywhere and accept naked positions on crash.
3. **My proposal:** use DMS with `cancel_orders` **only for working entry orders**, achieved by structure: entries live on the product, protective stops live on the product too (same product, unavoidable)… so DMS will kill stops. Therefore: **for S1 (slow, protected positions) DO NOT arm a DMS that kills stops.** Instead rely on (a) entry orders that are short-lived by design (post-only chase ≤ 1 bar, then cancelled by the bot itself; GTC entries carry a bot-side expiry), (b) exchange-side brackets/stops that survive a crash, and (c) an **external watchdog** (separate lightweight process or scheduled task) that alerts if the bot's heartbeat file/DB timestamp goes stale.
   If and when we run S2 with resting maker orders, those resting orders are the risk DMS is designed for, and **then** I want DMS on — with a *wider* ttl (60 s) and the accepted consequence documented: after DMS fires, the restart routine's first action is "re-attach stops to any naked position, or flatten".
   I expect the developer to want DMS always-on because §18/§19 say "every bot should use it" — see §7.

### 4.5 Liquidation, funding, ADL
- Liquidation should be **impossible by construction** (buffer rule above). Any `fill_type: liquidation` or `adl` (§10.5, §11.7 `R`) → `HALTED` + post-mortem.
- Funding is accrued in PnL every 8 h (§10.4); the backtester must apply it; for multi-day holds it is a real line item.

### 4.6 Market status and maintenance (§15)
- New entries only when `trading_status == operational`, `system_status ∈ {live, api_fallback, degraded_mode}`, and all feeds are fresh (mark < 5 s old, `ob_l1` < 3 s, private WS heartbeat < 15 s).
- `disrupted_cancel_only`: freeze; do not attempt exits that would be rejected; alert.
- `disrupted_post_only` (auction): **no market orders**, no new entries; existing stops remain.
- `maintenance_scheduled`: no new entries within 30 minutes of the start time. After `maintenance_finished`: full resync (§15), reset sequence trackers, **re-verify every position has its stop** (the exchange may have cancelled orders), wait for the auction to end + 2 closed bars before resuming signals.
- Bars spanning maintenance are marked "dirty" and excluded from signal computation.

---

## 5. Validation philosophy

### 5.1 The ladder (each rung has an exit criterion; failing sends you back down)

1. **Hypothesis first, written down before any backtest.** E.g. "BTC/ETH 1h Donchian breakouts with a 4h trend filter have positive expectancy after 0.10% round-trip costs, because crypto trends persist on multi-day horizons." No hypothesis, no backtest.
2. **In-sample backtest** on 2–3 years of hourly history (paged REST candles, §7.1; use traded-price candles for signals and `MARK:` for stop simulation where available). Pessimistic costs: fees ×1.0 GST-inclusive, slippage 2 bp taker, stops filled at **stop − 0.1% beyond** on gaps, funding accrued.
3. **Parameter robustness:** a small grid (≤ 3 params × 3 values). The *neighbourhood* must be profitable, not just the peak. I reject any strategy whose best parameter set's Sharpe is > 2× the median of its neighbours.
4. **Walk-forward:** rolling 12-month train / 3-month test, re-fit only the few allowed params, report the stitched out-of-sample curve. OOS Sharpe must be ≥ 50% of IS Sharpe.
5. **Paper-signal mode on demo (live data, no orders)** for ≥ 2 weeks: compare every logged signal against the backtester run over the same window. **Target: 100% trade-for-trade match.** Any mismatch is a bug (lookahead, bar construction, timezone), not "noise".
6. **Live-demo at minimum size** (1 contract) for ≥ 4 weeks or ≥ 30 round trips, whichever is later. Measure execution, not alpha.
7. **Full demo size** per the risk framework. Only after this does live-money discussion even start (§21.14).

### 5.2 Metrics that matter (in order)
- **Expectancy per trade in R after costs** and its **t-stat** (needs ~100+ trades for any confidence; on 1h trend that is a multi-month OOS backtest, which is why backtest history matters so much and demo PnL so little).
- **Sharpe (daily, annualised) and Sortino**, **max drawdown and time-to-recover**, **profit factor**, **hit rate × payoff ratio** (consistency check: a 40% hit rate needs ≥ 1.5 payoff just to break even before costs).
- **Execution metrics (from P6/P10):** slippage vs arrival mark, maker share, fee per trade vs model, stop slippage vs stop price, latency from bar close to order ack.
- **Model-vs-reality ratio:** live realized PnL / backtest PnL over the same window. On demo I expect ~1.0 (fills are generous). If it is far below 1, we have a bug; if far above, we have a bug in the backtester's cost model.
- **Risk-integrity metrics:** % of time every position had a stop (target 100%), number of reconcile mismatches, number of unknown-outcome orders.

### 5.3 Anti-overfitting rules
- Few parameters, round numbers, economic rationale for each.
- One locked **holdout** period (the last 6 months) that nobody looks at until the strategy is frozen. Looking at it once spends it.
- Count every variant tried; report the number with the results (deflated Sharpe thinking).
- Same code path backtest and live (P3 shares P4/P5). No "backtest-only" indicator implementations.
- Prefer strategies that work on **both** BTC and ETH with the same parameters.

---

## 6. Orchestration: the trading flow

One asyncio process, event-driven, single writer for orders (§18.4.3). The flow for S1:

```
public WS ──► P2 MarketState ──(BarClosed 1h, MARK & traded)──► P4 Strategy
                   │                                              │ TargetIntent(dir, stop, conviction)
                   │ is_tradeable? staleness?                     ▼
                   └──────────────────────────────────────► P9 Safety gate (bot state RUNNING?)
                                                                  │
                                                                  ▼
                                   P7 AccountState ───────► P5 Risk & Sizing
                                   (equity, position,        │ ApprovedOrderPlan: entry(post-only, chase ≤1 bar)
                                    open risk, daily PnL)    │   + bracket SL (mark trigger, reduce_only)
                                                             ▼
                                                        P6 Execution ──REST──► exchange
                                                             ▲
private WS (orders, v2/user_trades, positions, margins) ─────┤ fills/acks (may arrive BEFORE REST reply, §24.5)
                                                             ▼
                                                        P7 Accounting: position, PnL, fees, funding
                                                             │
                                  P8 Reconciler (30–60 s) ───┤ correct drift; mismatch ⇒ P9 halt entries
                                                             ▼
                                  P10 Journal/metrics ◄──────┘  (signal, arrival, fills, slippage, R-multiple)
```

Ordering rules I care about as a trader:
1. **Decisions only on closed bars**, and only after the bar's final message (new `cst`) is received.
2. **Intent → target diff:** the strategy says "target long 0.75R with stop X". P5 diffs against the *current reconciled* position. Re-issuing the same intent is a no-op. This makes restarts and reconnects idempotent.
3. **Protection before celebration:** P6 marks a position "managed" only after it has seen the stop leg `pending` on the exchange. Until then P9 counts it as naked.
4. **Exit path is privileged:** reduce-only exits and stop edits bypass the cost hurdle and the daily-loss entry block, but never the runaway-order guard.
5. **After any exit:** cancel all remaining stop/reduce-only orders on that product (§24.5 orphan stops) and verify flat via `/v2/positions` (authoritative, §10.6).
6. **Trailing-stop updates** happen on bar close only (not every tick) — fewer edits, less noise, same behaviour as backtest.

---

## 7. Where I expect the developer to disagree (and my arguments)

**D1. "Build the infrastructure first; strategy is a plug-in later; use the example SMA (§18.3) as a placeholder."**
Partly agree on order of build (the gateway must come first). But the strategy determines requirements: bar construction on mark vs traded price, stop editing, bracket handling, funding accrual, holding for days across maintenance. A placeholder SMA on 1m bars would drive the design toward the wrong things (low latency, high order rates) and away from the right ones (stop integrity, multi-day state persistence). **I want S1 specified now and the backtester (P3) built in parallel with the gateway, not as "optional step 13" (§21).** Without it we have no way to know whether the bot *should* trade at all.

**D2. "Dead Man Switch on everything, always — the reference says every bot should use it."**
§14 itself documents the trade-off: DMS cancels pending stops. For a slow directional book, a crash with DMS = naked positions; a crash without DMS = protected positions and a few stale entry orders that the bot already time-limits. I'd rather have the stops. DMS becomes mandatory the day we run resting maker quotes (S2). I am open to a compromise if the developer can show a design where DMS kills only entries — but on one product with `impact: "products"`, I don't believe one exists.

**D3. "Use market orders, they're simpler and fills are certain."**
Fees are a real, modelled cost even on demo: post-only entry saves ~0.035% per entry ≈ 2–3% of 1R per trade, which compounds over hundreds of trades into a large share of a 0.5–1.0 Sharpe edge. Bounded chase (≤ 2 ticks, ≤ 1 bar, then IOC) gives certainty when it matters. Stops remain market (certainty of exit beats price of exit).

**D4. "Keep risk simple: fixed contracts per trade."**
Fixed contracts means the risk per trade varies with volatility by 3–5x across regimes; the worst losses then cluster in high-vol periods. Volatility-scaled (stop-distance) sizing is the single most important risk tool a trend system has. It is ~20 lines of code.

**D5. "Merge risk and safety / merge execution and accounting to reduce module count."**
See §2: different failure modes and the separation of "who trades" from "who keeps the books". I'll accept them sharing a package; I won't accept them sharing state or a single class.

**D6. "Demo PnL will tell us if it works."**
It can't (§16). Demo validates *mechanics and costs*; history validates *edge*. Our go/no-go for the strategy is the walk-forward OOS result plus the paper-signal parity check, not the demo equity curve.

**D7. "Use ccxt to save time."** §17 already notes ccxt hides brackets, DMS and checksums, and its testnet support is unverified (§23.5). Our stop-integrity guarantees depend exactly on those Delta-specific features. Raw client, as the reference recommends.

**D8. "Support many symbols and strategies from day one."**
No. BTC + ETH, one strategy, until the ladder in §5.1 is climbed. Generality is cheap later and expensive now.

**D9. Account size.** I expect agreement, but I'll state it: with ~$198 the risk framework degenerates into "1 contract or skip". I recommend we ask the user to top up/reset the demo balance (§23.6) before rung 6; until then all sizing is 1 contract and the risk engine runs in "audit mode", logging what it *would* have sized.

---

## 8. Summary of parts (proposed)

| # | Part | Clock | One-line contract |
|---|---|---|---|
| P1 | Exchange Gateway | real-time | Clean typed events/errors from REST+WS; signing, rate limits, reconnects |
| P2 | Market Data & State | real-time | Fresh, stale-aware market snapshot; closed MARK/traded bars identical to history |
| P3 | Research & Backtest | offline | Same strategy+risk code, pessimistic GST fees, slippage, funding, integer contracts |
| P4 | Strategy (pure) | bar close | State → target intent with stop; no I/O, no sizing |
| P5 | Risk & Sizing | per intent | Intent → integer-contract plan with mandatory stop, or rejection |
| P6 | Execution | per plan | Low-cost fills, guaranteed protection, idempotent, measured slippage |
| P7 | Accounting & PnL | per event | Books positions, fees, funding, attribution; matches exchange to the cent |
| P8 | Reconciler | 30–60 s | REST truth vs local; mismatch ⇒ halt entries |
| P9 | Safety / Kill switches | continuous | Bot state machine RUNNING→REDUCE_ONLY→FLATTEN→HALTED; maintenance; DMS policy |
| P10 | Monitoring & Journal | continuous/daily | Why each trade, model vs reality, alerts |

**Build order (trader's priority):** P1 → P2 → P7/P8 (know your state) → P5+P9 (know your limits) → P6 (orders with guaranteed stops) — **with P3+P4 (S1 research) running in parallel from day one** → paper-signal parity → minimum-size live demo → full demo size. S2 only after S1 has cleared rung 6.
