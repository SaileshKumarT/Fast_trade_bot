# Round 2 — Rebuttal: Senior Quant Trader

> Responds to `02_software_dev_opening.md` (cited as "Dev §x") and builds on `01_quant_trader_opening.md` (cited as "QT §x"). Reference sections cited as §x.y.

The developer's opening is strong, and on most points we agree more than our openings suggest. His thesis is that a bot is "a distributed-state reconciliation system" and that demo exists to prove the machinery. That matches my "confident orders vs. profit" split (QT §0). Where we really differ is not *what* to build but **when the trading questions get answered**, and **which component owns which trading decision**. I concede several points below and hold firm on four.

---

## (a) What I agree with and adopt

1. **Deterministic, pure core plus a journal and replay (Dev §1.5, Part 11).** This is better than what I proposed. My hardest requirement was that the backtest and live run the *same strategy and risk code* (QT §2 P3). His design goes further: the *whole engine* is shared by live, paper, replay and backtest. I adopt it, and I withdraw my P3 as a separate "backtest engine". P3 becomes the **research and data** part, and the simulation half moves into his `sim`.
2. **The event-driven `SimExchange` is the promotion gate (Dev §7.2).** Agreed without reservation. A vectorised pandas backtest is for *screening* hypotheses quickly. A strategy is promoted only after an event-driven run through the real `Engine` with GST-inclusive fees, latency, post-only rejects, partial fills and mark-price stops. I add one condition below (cross-validation between the two).
3. **Fail-closed startup:** the mode starts at `HALTED` and is promoted only when every health predicate is green (Dev §1.4). Adopted.
4. **Stricter-than-exchange validation (Dev §1.4, Part 02).** This is identical to my sanity bands (QT §4.1). I'll accept his ±5%-of-mark limit band as the *hard* validation limit, with my tighter ±2% as a *risk-layer* limit for entries. Stops get their own wider band, because a stop is legitimately 3–6% from mark.
5. **cid write-ahead, never reusing a cid, UNKNOWN as a first-class state (Dev §1.3).** Adopted. A trader cares about exactly one thing here: there must never be two positions where we intended one.
6. **The invariant "no open position without an exchange-side stop", checked on every account event (Dev Part 11).** This is my QT §6 rule 3 written as code. Adopted, and promoted to the top-priority invariant.
7. **Startup policy (Dev §6 step 8, §7.7): adopt positions and protective stops, cancel resting entry orders.** I concede this completely. An entry order whose signal context is gone has no business resting on the book. I add one condition: adoption must restore the **strategy context**, not just the position (see (b)5).
8. **Floats inside indicators, Decimal at `OrderIntent` and in accounting (Dev §7.8).** Agreed, with one parity condition (see (b)6).
9. **Two-level strategy output (Dev Part 10, §7.5), declarative rather than imperative.** Agreed. Strategies never place orders directly, and the OMS owns edit vs. cancel/replace, orphan cleanup and self-trade avoidance. I want to change *what* level 1 contains (see (b)7).
10. **Conservative caps while the OMS is young: max 5 contracts, leverage ≤ 5x (Dev §7.9).** This matches my 5x isolated (QT §4.2). Agreed.
11. **The rest of the stack:** TOML config, ports and adapters, the kill switch as a standalone CLI that works without the bot running (an excellent idea; a trader's panic button must not depend on the patient), the single-instance lock, exit codes that stop restart loops on fatal config, the loop-lag watchdog for laptop sleep, and no ccxt. All adopted.

---

## (b) Point-by-point disagreements

### 1. Build order: strategy and research early vs. infrastructure first

**Developer:** build 01 → 99 in order, with strategy at step 10 and sim at step 12. The quant may run a parallel research track in notebooks.

**My position, partly conceded.** I accept that the *production* strategy code cannot come before the engine exists. I do not accept that the *trading questions* wait until step 10. Three reasons:

- **Requirements flow from the strategy.** A 1h-bar trend system with multi-day holds needs several things built early: mark-price bar finalisation (§11.6 `cst`), stop *editing* for trailing (§24.5, `PUT /v2/orders` on bracket legs), funding accrual every 8h, strategy-state persistence across maintenance and restarts, and an R-based sizing path. A placeholder SMA on 1m bars (§18.3) would test none of these. It would push the design toward order throughput we will never use.
- **There may be no strategy worth building.** If walk-forward analysis of S1 on real BTC/ETH history shows no after-cost edge, I want to know in week 2, not week 10. Then we can either change the strategy family or accept that the deliverable is "a safe execution bot with no proven edge", and say so honestly to the user.
- **The parallel track is not a notebook hobby.** It has a deliverable and a deadline.

**Compromise I propose:** an official research track R, running alongside the infrastructure steps from day one:
- **R1 Data:** a candle downloader to Parquet. It uses public REST only, pages 4000-row windows, sorts ascending and drops the forming candle (§7.1, §24.2). It covers traded, `MARK:` and `.DEXBTUSD` series, 1h and 4h, for 2–3 years if the demo history goes back that far. If it doesn't, we use the deepest history available and say so.
- **R2 Screen:** a vectorised S1 screen with pessimistic costs, a robustness grid and walk-forward, with the last 6 months locked away as a holdout (QT §5).
- **R3 Spec:** a frozen written S1 spec (parameters, bar source, stop rules, sizing in R) before the OMS step starts. This spec becomes the strategy's acceptance test.

R touches no exchange write path, so it costs the infrastructure track nothing.

### 2. Event-driven vs. vectorised backtest

Conceded as stated in (a)2. One addition: **both backtesters must agree.** On the same data and parameters, the event-driven `SimExchange` run and the vectorised screen must produce the same trade list within a tolerance: identical entry bars, and PnL within the modelled execution differences (post-only misses and chase).

A disagreement means one of them has a bug: lookahead in pandas, or bar construction in the engine. This is cheap to build and catches the most expensive class of research error. It also means the fast vectorised tool stays trustworthy for later parameter research, so we don't run every grid point through the slow engine.

**Fill-modelling rule for the sim (trader's requirement):** a passive limit fills only if price trades *through* it by at least 1 tick, not merely touches it. On a gap, a stop fills at the worse of the stop price and the bar's open, plus 0.1% slippage. Demo fills are generous, and the sim must not be.

### 3. Dead Man Switch: armed or not (it cancels stops)

This is the most important disagreement. I have reconsidered after reading the developer's arguments.

**The developer's points that land:**
- (i) Ack the DMS *first* on restart, using a stable `heartbeat_id`. A supervisor restart inside the TTL then never fires the switch.
- (ii) Stale entry orders filling while the bot is dead is an unbounded risk.
- (iii) The no-naked-position invariant re-places stops on recovery.

**What remains true:**
- The DMS fires precisely when the bot *cannot* recover: a hung loop, a machine asleep, network loss on a NAT64 mobile link (§3, §24.3), or the supervisor itself dead.
- In all of those cases it cancels every stop, and the bot is not around to re-place them (§14, §24.5). A *hang* is worse than a crash. If the ack task shares the event loop with a stalled core, acks stop, the DMS fires, and the position stays naked for as long as the hang lasts.
- Point (ii) is weaker for S1 than it sounds. S1 entries are **entry orders with attached brackets** (§8.2 `bracket_*` fields). An entry that fills while the bot is dead creates its own SL and TP on the exchange, so its risk is bounded at 1R, not unbounded. Bot-side expiry (at most 1 bar) also limits how long they rest.

**So the honest comparison for S1:**
- DMS off: worst case on a hang is one extra position, protected by its bracket. Bounded at about 1R.
- DMS on: worst case on a hang is all positions with no stops, for as long as the hang lasts. Unbounded, if the bot is unattended.

**Negotiated position, which I'd ask the judge to adopt.** Make the DMS a **policy in config**, with three settings and rules for which applies:

| Policy | When | Condition |
|---|---|---|
| `armed` (ttl 30 s, ack every 10 s, as Dev proposes) | **Default for phases 1–2** (attended runs at minimum size) and **always** when any strategy rests orders *without* attached brackets (S2, any maker quoting) | Restart acks DMS first; chaos test proves supervisor restart < TTL |
| `armed_long` (ttl 120–300 s) | Unattended runs of bracket-only strategies, *if* chaos tests show hangs are detected and recovered within that TTL | The loop-lag watchdog must kill and restart a hung process well inside the TTL, so the DMS fires only on true death |
| `off` | Unattended S1 when the chaos results for `armed_long` are not convincing | Requires: every resting entry carries an attached bracket; bot-side entry expiry; **external** watchdog (separate process or scheduled task) alerting within 60 s |

Two further engineering requests make `armed` much safer, and I'd like the developer to own them:
- (a) the DMS ack runs on a **separate thread**, gated on a liveness flag that the core sets every loop iteration. This way a stalled core stops acks on purpose, while a slow core does not.
- (b) on restart, *before anything else*, a "naked position sweep": `GET /v2/positions` per product, then re-place the stop from the journal's last known stop level, or flatten if there is none.

With (a) and (b) in place, I can live with `armed` as the default. The table gives the judge a rule instead of an argument.

### 4. Halting too readily

The developer expects me to complain, and I will, but narrowly. **I support failing closed on *entries*.** I object to two things in his mode design:

- **Ordering and what each mode does.** Dev §1.4 lists `RUNNING → REDUCE_ONLY → HALTED → FLATTEN`, which reads as if any doubt can escalate to flattening. For a trend book, flattening is a *trading decision* with real cost: it pays taker fees and spread, and it is the classic way to get stopped out of a winning trade because of a WebSocket blip. My rule: **data and connectivity problems never flatten. Only loss limits, liquidation proximity, or an *unresolvable* position-integrity failure flatten.** Every mode keeps the exchange-side stops in place.
- **Recovery.** Transient conditions should **auto-recover**: stale feeds, a sequence gap, a reconcile diff that resolves, a maintenance window, a single 5xx. The path is `HALTED → RUNNING` once health is green and a clean reconcile has completed. Only two kinds of halt need a human: loss limits (QT §4.3) and integrity failures (liquidation or ADL fill, unexplained position mismatch, unknown error code repeated, runaway loop). If every halt waits for a human, a bot running overnight on a NAT64 link is HALTED by 02:00 every night, and we learn nothing from the demo run.

**Concrete proposal:** two separate state machines.
- **Trading permission:** `RUNNING / ENTRIES_BLOCKED / REDUCE_ONLY`. This is automatic and recoverable, driven by health.
- **Kill state:** `NORMAL / FLATTENING / LOCKED`. This is driven by loss limits and integrity failures, and `LOCKED` needs a human reset.

This also answers his "thresholds are config, tune them from the journal" point, which I accept. Each block or recovery is journaled with its cause, so we can measure how many trades the gates cost.

### 5. Adopting vs. cancelling orders at startup

Conceded (a)7, with one condition. Adopting a *position* is only half the job. The strategy must also recover its *context* for that position: entry time, initial R, highest high since entry (for the chandelier trail), and current stop level. Otherwise the trailing logic restarts from scratch and might *loosen* the stop.

**Requirement:**
- Strategy state is part of the journal.
- On adoption, the stop on the exchange is the floor: the strategy may only tighten it.
- If the journal has no context for a position (it was opened manually, or the journal was lost), the position is managed by a generic "orphan policy": keep the existing stop, or place one at 2×ATR, then exit at the next opposite Donchian signal or after 24h. It is never left unmanaged.

### 6. Floats in indicators

Agreed (a)8, with one condition: **indicator code is shared between the vectorised screen, the event-driven sim and live**, or it is checked by a golden test that produces identical values on identical bars. Floating-point drift between a pandas rolling max and an incremental Python implementation is harmless. What does matter is that a signal sits right at a threshold (close equals the Donchian high) and the two implementations disagree on the comparison. Rule: breakout comparisons happen on Decimal (or on tick-rounded) prices, and only smoothing indicators (ATR, EMA) use float.

### 7. What a strategy outputs (target position in contracts vs. risk units)

Dev Part 10 has level 1 as `target_positions: {"BTCUSD": 3}`, meaning the strategy picks contract counts. I disagree firmly, and this matters more than it looks.
- If the strategy chooses size, every strategy re-implements sizing, each slightly differently, and the risk engine can only *veto*.
- With ~$198 equity (§24.5) and 1-contract granularity, the sizing logic is the subtle part: round down, skip if the rounded size is zero, subtract the fee from R, apply the correlated-risk cap. It belongs in exactly one place.

**Proposal:**
- Level 1 becomes `TargetRisk(symbol, direction, risk_fraction_of_budget ∈ [0,1], stop_price, take_profit?, max_hold)`.
- A **Sizer** in the risk layer converts it to integer contracts and outputs the `OrderIntent` plus a `StopSpec`.
- Level 2 (`desired_orders`) remains for execution-sensitive strategies like S2, but its sizes still pass through risk caps.

The engine order becomes: strategy → **sizer** → risk checks → OMS.

### 8. The 13-part split vs. my 10 parts

See (c) and (d).

---

## (c) Why the bot should be divided this way: the trader's lens on granularity

The developer splits by **technical layer and dependency direction**. I split by **trading responsibility and failure mode**. Both are valid, and they answer different questions:
- His split answers "what can be built and tested independently?"
- Mine answers "when we lose money, which part do we blame, and which part do we fix?"

A good decomposition must answer both. In my experience, books that lose money from operational causes almost always show the same pattern: the person who decides, the person who sizes, the person who executes and the person who marks the book turned out to be the same code. My separation rules are:

1. **Decide ≠ size.** Strategy outputs an intent and conviction, and the Sizer turns that into contracts (point 7). A strategy that sizes itself will over-size when it is "sure".
2. **Size ≠ permit.** Per-trade risk checks are separate from the bot-level kill state (point 4). The first says "not this trade". The second says "not today" or "not until a human looks".
3. **Execute ≠ book-keep.** The OMS acts, and accounting marks the book and attributes PnL. The OMS knows its orders. It should not be the system that tells us whether we made money.
4. **Measure the edge ≠ measure the plumbing.** Research and evaluation produce *trading* metrics: R-multiples, expectancy, the ratio of model PnL to real PnL, and slippage against arrival price. Ops produces *system* metrics. Neither replaces the other.

**Where the developer's granularity is too fine (for a trader, not for engineering):**
- `foundation`, `domain` and `journal` are fine as packages, but they are **one build milestone** from a trading point of view. None of them can be judged on trading terms, and splitting their gates adds ceremony with no extra safety. Keep three packages and give them one gate.
- `rest` and `ws` are two packages but one trading milestone: "the gateway". Its acceptance is the same either way: the exchange's quirks become typed events and errors.
- `engine` and `orchestration` are separate parts, but one milestone: "the bot runs".

**Where it is too coarse, or missing trading responsibilities:**
- **No accounting / PnL part.** `account_state` holds orders, positions and balances, the exchange's view. Nothing owns realized and unrealized PnL including GST fees and funding, the equity curve and high-water mark (needed by the drawdown kill), R-multiples per trade, or PnL attribution (signal vs. execution vs. fees vs. funding). The daily loss limit and the drawdown kill *depend* on this, so risk cannot be built correctly without it. I want a distinct **`portfolio`** package. It is pure, consumes fills, funding and marks, and is reconciled against `wallet/balances` and wallet `commission` and `funding` transactions (§7.4, §24.5).
- **No Sizer.** It is folded into the strategy (point 7).
- **No research/data part.** `sim` is a simulator, not a data pipeline with screening, walk-forward and holdout discipline.
- **No trading evaluation.** `ops` metrics are about latency and queue depths. Nothing reports "S1 has taken 23 trades, expectancy +0.18R against a backtest of +0.25R, maker share 64%, average stop slippage 3 bp". That report is what decides whether the strategy lives.
- **`risk` mixes per-trade checks with the mode machine.** I prefer two components in one package (point 4).

---

## (d) Merged list of parts and build steps I can accept

Code packages follow the developer's layout (namespace `deltabot`, import-linter layering). I add `portfolio`, `sizer` (inside `risk`) and `research`. **Milestones** (M) are what the judge should gate on. Track **R** runs in parallel from day one.

| Step | Packages | Trading purpose | Gate before the next step starts |
|---|---|---|---|
| **M1 Foundation** | 01 foundation, 02 domain, 03 journal | Correct numbers, units, ids, contract math; nothing can be mis-sized by a float or a µs/ms slip | Property tests: rounding never more aggressive than intended; contracts from R always round down; payload validation rejects every §24.5 dangerous input (`"0"` price, off-tick, symbol+id, market+price, 3× mark); GST fees match the measured commission (0.03577878 on notional 60.642, §10.3); journal replay is byte-identical |
| **M2 Gateway** | 04 rest, 05 ws | The exchange's quirks become typed events and errors | Signing matches the §5.2 prehash example; every §12.2 / §24.6 code maps to a category; decoders pass against the recorded `results/*.json` payloads; demo smoke: auth, place a far post-only order, cancel it, look up by cid; WS reconnect test respects the connect budget |
| **R1–R3 Research** (parallel from day 1) | `research` (offline only) | Is there an edge worth building? | **Must finish before M5 starts:** written S1 spec; walk-forward out-of-sample Sharpe ≥ 50% of in-sample; profitable parameter neighbourhood; profit after pessimistic costs; holdout untouched. If this fails, the judge decides: change strategy family, or ship an execution-only bot that says honestly it has no edge |
| **M3 Market & account state** | 06 market_data, 07 account_state, **portfolio** | Know the market and know the book | Live-built 1h MARK and traded bars equal REST history for the same hours (bar-for-bar); L2 checksum holds over 1h; account state from WS equals REST after a scripted 1-contract round trip; **portfolio PnL including GST fees equals the wallet balance change to the cent** |
| **M4 Risk, Sizer, kill state** | 08 risk (Sizer + per-trade checks + trading-permission machine + kill-state machine) | Know your limits | Table-driven tests on QT §4 limits; the $198 case (sizes to 0 → skip, never round up); correlated BTC+ETH cap; data faults → ENTRIES_BLOCKED then auto-recover; loss limits → FLATTENING → LOCKED; no mode ever cancels protective stops |
| **M5 OMS with protection** | 09 oms, 13 ops (DMS, kill CLI) | Orders with stops guaranteed | Hypothesis stateful tests against the fake exchange; on demo: entry with bracket → fill → stop present; trailing stop edit via `PUT /v2/orders`; exit → orphan stops cancelled; forced timeout → UNKNOWN → resolved by cid with no duplicate; DMS fires on kill -9 and on simulated hang; naked-position sweep re-protects within N seconds of restart |
| **M6 Engine, sim, strategy** | 10 strategy_sdk, 11 engine, 12 sim | The same code for backtest, replay and live | **Vectorised R2 screen and event-driven sim agree trade-for-trade on S1** (point 2); replay of a recorded journal is deterministic; sim fill rules are pessimistic (trade-through, gap stops) |
| **M7 Runtime and chaos** | 99 orchestration, rest of 13 ops | The bot runs and survives | Chaos suite: kill -9, WS drop, 5xx storm, seq gap, simulated maintenance and auction, laptop sleep. In every case it ends safe, with stops intact unless the DMS policy says otherwise, and recovers to RUNNING where the cause was transient. The results set the DMS policy row (b)3 |
| **M8 Paper on demo** | — | Signal parity on live data | ≥ 2 weeks; every live signal matches a sim run over the same window (100%); zero reconcile diffs left unresolved; the trading evaluation report is produced daily |
| **M9 Minimum size on demo** | — | Execution rehearsal | 1 contract; ≥ 4 weeks or ≥ 30 round trips; 100% of position-time protected by a stop; realized vs. modelled costs within tolerance; ratio of live to sim PnL over the window ≈ 1 (if not, find the bug); no LOCKED events of unknown cause |
| **M10 Full demo size** | — | Run the risk framework as designed | Requires the user's decision on topping up the demo balance (§23.6); then QT §4 sizing goes live. Only after this does anyone discuss live money (§21 step 14) |

**What gets lost if a gate is skipped:**
- M3 before M4: risk limits depend on a correct equity and high-water mark, so a broken PnL means a broken kill switch.
- R before M5: we need to know what we are building the OMS *for*, especially stop editing and bracket semantics.
- M7 before M8: the DMS policy is decided from evidence, not from our debate.

---

## Summary of concessions and holds

- **Conceded:**
  - The deterministic engine and journal replace my standalone backtester.
  - The event-driven sim is the promotion gate.
  - Fail-closed startup.
  - Adopt positions and stops, cancel entries.
  - Floats in indicators.
  - The declarative two-level strategy API.
  - DMS `armed` by default in attended phases.
  - His package granularity as *code*.
- **Held:**
  1. Research track R with a hard deadline before the OMS step.
  2. The vectorised and event-driven backtests must agree trade-for-trade.
  3. The strategy outputs risk, not contracts; a Sizer owns contract counts.
  4. A separate `portfolio` (PnL, fees, funding, high-water mark, attribution) part, which risk depends on.
  5. Data and connectivity faults never flatten, and auto-recover; only loss limits and integrity failures lock the bot.
  6. The DMS is a policy chosen by chaos-test evidence. The ack runs on a separate thread gated on core liveness, and a naked-position sweep runs first on restart.
