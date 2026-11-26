# 07 — Judge's Final Plan (binding)

> Author role: Senior Quant Researcher, judge of the four-agent panel.
> Inputs: `DELTA_DEMO_BOT_REFERENCE.md` (cited as **§x**), `01_quant_trader_opening.md` (**QT-O**), `02_software_dev_opening.md` (**SD-O**), `03_quant_trader_rebuttal.md` (**QT-R**), `04_software_dev_rebuttal.md` (**SD-R**), `05_joint_proposal.md` (**JP**), `06_quant_trader_signoff.md` (**QT-S**).
> Status: **FINAL.** Where this document differs from JP or QT-S, this document wins. Each step folder's `CLAUDE.md` is derived from §4 of this plan. The Tester derives the test strategy from §4, §5 and §6.
> Word "MUST" means a gate fails if it is not met. "SHOULD" means deviation needs a journaled reason.

---

## 1. Verdict summary and philosophy

### 1.1 What this bot is

A **single-process, deterministic, fail-closed execution system** for the Delta Exchange **demo**. In v1 it runs one slow directional strategy (**S1**: 1h Donchian breakout with a 4h EMA regime filter and an ATR-percentile volatility gate, on BTCUSD and ETHUSD), plus a tagged **mechanics exerciser** on a third symbol. It sends actions over REST, receives state over WebSocket and reconciles over REST (§1, §18.4). Every position it holds has exactly one exchange-side, reduce-only, mark-triggered stop. Every order it sends has a `client_order_id` that was made durable before the send.

### 1.2 What this bot is not

- Not a market maker, scalper, grid or funding-carry bot (QT-O §1.2, §3 S3/S4). The demo book is synthetic (§16), so any edge measured from it in those families would be fiction.
- Not a latency player. REST median is about 230 ms and WS publish→receive about 100 ms (§24.3). Nothing in v1 needs a sub-second reaction.
- Not a multi-strategy or multi-venue platform. Generality is cheap later and expensive now (QT-O D8).
- Not a live-money bot. Going live is outside this plan (§21 step 14). The environment switch exists, but no gate in this plan authorises its use.

### 1.3 Two products, two verdicts

The user asked for a bot that "confidently makes orders and makes profits". These are two different claims, and they are proven in two different ways. The panel converged on this, and I make it the organising principle of the whole plan.

| | **Verdict A — viable execution bot** | **Verdict B — viable trading bot** |
|---|---|---|
| Claim | Every order is valid, idempotent, protected, sized from a risk budget, and the bot always knows its true state. | Verdict A, plus the strategy has positive expectancy after realistic costs. |
| Nature | An engineering property. It is binary and can be proven. | A statistical claim. It can only be supported, never proven. |
| Where proven | Demo (M5, M7, M9) and the chaos suite on the simulator. | Real price history, out-of-sample, with pessimistic costs (00_research, 16_backtest). The demo run can **falsify** it but can never **prove** it. |
| Gate | §6, M9 checklist. | §6, Verdict B checklist, evaluated at M9 close and again at M10. |

"Confidently make orders" is fully achievable on demo, and this plan proves it with numeric gates. "Make profits" on demo means very little on its own: the money is virtual, the order book is synthetic, fills are generous, slippage is near zero, and adverse selection does not exist (§16). A rising demo equity curve is an **upper bound** on what live trading would produce, not an estimate of it. Therefore:

1. **Edge is proven on history, not on demo.** Demo prices track the real index (§16), so signals computed on demo candles and on the index are real signals. Costs are modelled pessimistically (GST-inclusive taker fees 0.059% per side, §10.3; 2 bp slippage per taker fill; gap-stop penalty). Walk-forward out-of-sample results with a locked holdout, a counted number of trials, and a t-statistic on at least 100 out-of-sample trades are the evidence.
2. **Demo is a falsification test.** Over M8/M9 the live trades must be consistent with the backtest distribution and the live/sim ratio must lie in [0.8, 1.2]. If they are not, the backtest or the bot has a bug. If they are, nothing has been proven about live profitability; we have only failed to find a contradiction.
3. **"No proven edge" is a legitimate result.** If Verdict B fails and Verdict A passes, the deliverable is reported exactly as: *"A safe, reconciled, protected execution bot. S1 shows no statistically demonstrated edge. Do not allocate real money."* Nobody is allowed to rescue Verdict B by tuning parameters against the holdout.

### 1.4 Statistical honesty about power

S1 trades about 3–8 times per month per symbol (QT-O S1). At 2 symbols that is roughly 70–190 trades per year. Verdict B needs **≥ 100 out-of-sample trades**, and a 12-month-train / 3-month-test walk-forward needs at least about 24 months of history before the first out-of-sample window has a useful amount behind it. So Verdict B needs about **3 years of clean 1h history** per symbol. If demo history is shorter than that, Verdict B cannot be reached on demo data alone, and the report must say "insufficient data for a verdict", not "no edge". This is the reason the production-candle question (§9, Q4) matters.

### 1.5 Priority order (binding, used to break every tie)

1. **Never die:** no liquidation, no unknown position, no naked position, no duplicate order, no runaway loop.
2. **Know your state:** positions, orders, balances and PnL reconcile with the exchange.
3. **Control costs:** every trade clears a pre-computed cost hurdle.
4. **Then edge.**

Every ruling in §3 cites which of these it serves when it breaks a tie.

---

## 2. The debate on the decomposition, and my ruling

### 2.1 The two lenses

The Trader split the bot by **trading responsibility and failure mode** (QT-O §2, ten parts): "when we lose money, which part do we blame?" The Developer split it by **technical layer and dependency direction** (SD-O §2, thirteen parts plus orchestration): "what can be built and verified independently?" Both lenses are correct and answer different questions. JP merged them into seventeen parts. I accept the merge with four structural changes, explained in §2.4.

### 2.2 Boundary-by-boundary summary of the debate

| Boundary | For separating | Against / alternative proposed | Outcome in debate |
|---|---|---|---|
| **REST vs WS** (04 / 05) | Different failure domains: request/response with unknown write outcomes vs stream lifecycle with silent stalls, whole-message rejects, schema-per-endpoint (§11.1, §24.2 #16/#19). Different test doubles (respx vs fake WS server). (SD-R c1) | Trader: one "gateway" milestone; the acceptance criterion is the same. (QT-R c) | Two packages, one milestone (M2). Trader conceded (QT-S §1). |
| **Shared domain contracts** (02) | Without one owner of `Order`, `Bar`, `Fill`, every part re-invents them, and µs-vs-ISO timestamps, floats and string sizes leak in (§24.5). Parity between backtest and live is impossible without it. (SD-R c2) | Not in QT-O. | Adopted by both. |
| **Write-ahead journal** (03) | cid durability is on the crash-recovery critical path (§8.8), not observability. (SD-R c3) | QT-O put the journal inside "Monitoring" (P10). | Adopted as an early step. Trader conceded. |
| **Account state vs portfolio** (07 / 08) | The exchange's view (orders, positions, balances) is different from our books (PnL with GST and funding, equity, high-water mark, R-multiples). Loss limits read the latter. "Execution never marks its own book." (QT-R c) | SD-O had no PnL owner. | Separate. Developer conceded. |
| **Reconciler** (09) | Own clock, own I/O, own test method (fault injection). (QT-O P8) | SD-O folded it into account state. | Separate. Developer conceded. |
| **Risk vs safety** (10 / 11) | Per-trade judgement ("not this trade") fails differently from the bot-level state ("not today", "not until a human looks"). (QT-O P9) | SD-O put the mode machine in risk. | Separate. Developer conceded. |
| **Strategy vs sizing** | A strategy that sizes itself over-sizes when it is "sure"; at $198 the rounding logic is subtle and must live in one place. (QT-R b7) | SD-O level-1 output was contract counts. | Strategy outputs `TargetRisk`; Sizer lives in risk. Developer conceded. |
| **Engine / sequencer** (14 in JP) | No part owned ordering: a fill and a bar close in the same millisecond, a reconcile landing mid-decision. A single sequencer makes every run a replayable sequence. (SD-R c4) | Not in QT-O. | Adopted. |
| **Standalone backtester vs shared engine** | Two code paths drift. (SD-O §1.5) | QT-O P3 standalone backtest engine. | Shared engine plus a simulated exchange; vectorised research screen kept but tied by a trade-for-trade parity gate. Trader conceded and added the parity gate. |
| **Research track** | Requirements flow from the strategy; knowing early whether there is an edge prevents building for nothing. (QT-R b1) | SD-O: research as an unofficial notebook hobby. | Official track with deliverables. Developer conceded. |
| **Runtime / lifecycle** (99) | Startup, reconnect, shutdown, supervision and exit codes are where real bots lose money. (SD-R c6) | QT-O had no owner. | Adopted. |
| **Rejected alternatives** | ccxt / official client (hides brackets, DMS, checksums, §17); threads or processes for the core (races); pub/sub bus (unreplayable ordering); one gate per package (ceremony the judge cannot evaluate). | — | All rejected by both. I confirm all four rejections. |

### 2.3 First principles I apply

A boundary exists in this plan **only if at least two of the following hold**:

1. **Failure isolation.** The part fails in a distinct way, so a bug shows up in exactly one place.
2. **Single responsibility for one trading risk.** Each of these risks has exactly one owner: *signal* (14), *size* (10), *permission* (11), *execution and protection* (13), *book-keeping* (08), *truth reconciliation* (09), *ordering* (15). When money is lost, the journal points at one owner.
3. **Independent testability.** The part has a done-condition that does not depend on later parts, and a natural test double (respx, fake WS server, recorded payloads, model-based state machine tests, the sim exchange, replay).
4. **Sim/live parity.** Anything touching the outside world sits behind a port with a live adapter and a sim adapter, so the core cannot tell which world it is in.
5. **Build-order dependency.** A part that others need early (contracts, journal, sim exchange) must be its own step so it can be finished and frozen early.
6. **Cognitive load.** One builder must be able to hold the whole part in their head: roughly ≤ 1,500 lines of production code, one clear interface, one `CLAUDE.md` page of invariants.

### 2.4 My ruling on the decomposition

I adopt JP's seventeen parts with these four changes:

**Change 1 — the simulated exchange moves before execution (`12_sim`, was `15_sim`).** JP had the OMS (step 12) tested against a "scripted fake exchange" and a separate `SimExchange` built after the engine. That is two fakes that will drift, and the OMS — the most bug-prone part (SD-O Part 09) — would be validated against the weaker one. The exchange simulator depends only on the domain contracts, not on the engine. Principles 3, 4 and 5 all point the same way: build **one** simulator early, use it as the OMS test double, the chaos-test exchange and the backtest fill engine.

**Change 2 — the backtest runner is its own step (`16_backtest`), separate from the engine (`15_engine`).** The engine's failure mode is ordering and determinism; the backtest's failure mode is data and fill modelling. Their gates are different (byte-identical replay vs trade-for-trade parity with research). Principles 1 and 6.

**Change 3 — the sequencer lives in `15_engine` (in an `io` sub-module), not in `99_orchestration`.** The asyncio queues, priorities, conflation and journal-before-handle rule are part of "who owns ordering" and need their own tests. Putting them in 99 would overload the last step. 99 only wires.

**Change 4 — v1 does not consume the full order book (`ob_updates`).** S1 sends 1-contract IOC orders against top-of-book sizes in the thousands (§22). The local L2 book with CRC32 checksums (§11.6) has a real failure surface (sequence gaps, checksum resyncs) and no consumer in v1. It is removed from v1 scope and deferred to whenever a maker or market-making strategy is admitted. `ob_l1` gives best bid/ask. The §19 checklist items on `ob_updates` sequence and checksum apply only when that channel is consumed. Principles 2 and 6: a component with no trading responsibility is pure risk.

Two smaller structural rules:

- **Research is folder `00_research`.** It is offline, never on the write path, and runtime code may never import it.
- **Pure core / io split inside a step.** A step that needs both pure logic and I/O (09, 11, 13, 15) keeps the pure logic in `deltabot.<pkg>` and the I/O in `deltabot.<pkg>.io`. import-linter and ruff's banned-API rule enforce that non-`io` modules never import `httpx`, `websockets`, `sqlite3`, `asyncio`, `threading`, `time`, or call `datetime.now`.

### 2.5 The final parts

| Step | Package | Owns (single responsibility) | Pure? |
|---|---|---|---|
| `00_research` | `deltabot.research` | Edge evidence: data, screen, spec | offline |
| `01_foundation` | `deltabot.foundation` | Config, secrets, time units, Decimal, ids, logging | pure + config I/O |
| `02_domain` | `deltabot.domain` | Shared types, events, commands, ports, error taxonomy, contract math, fees, validation | pure |
| `03_journal` | `deltabot.journal` | Durable write-ahead journal, SQLite projections, replay | I/O |
| `04_rest` | `deltabot.rest` | Signed REST, rate limiting, skew, typed endpoints, error mapping | I/O |
| `05_ws` | `deltabot.ws` | WS lifecycle and decoding | I/O |
| `06_market_data` | `deltabot.market_data` | Market view: quotes, mark, bars, freshness, product and system status | pure |
| `07_account_state` | `deltabot.account` | Exchange's view of our orders, positions, fills, balances | pure |
| `08_portfolio` | `deltabot.portfolio` | Our books: PnL, equity, HWM, trade ledger, metric definitions | pure |
| `09_reconciler` | `deltabot.reconciler` | Local vs REST truth; repair policy | pure + io |
| `10_risk` | `deltabot.risk` | Sizer and per-trade checks | pure |
| `11_safety` | `deltabot.safety` | Permission, KillState, kill CLI, DMS service, external watchdog | pure + io |
| `12_sim` | `deltabot.sim` | Simulated exchange (test double, chaos, backtest fills) | pure + io adapter |
| `13_execution` | `deltabot.execution` | OMS: order lifecycle, protection, tactics, unknown outcomes | pure + io |
| `14_strategy` | `deltabot.strategy` | S1, indicators, orphan policy, exerciser | pure |
| `15_engine` | `deltabot.engine` | Deterministic core `Engine.handle`; sequencer | pure + io |
| `16_backtest` | `deltabot.backtest` | Event-driven backtest, walk-forward, parity harness | offline |
| `17_monitoring` | `deltabot.monitoring` | System metrics, alerts, trading evaluation reports | I/O |
| `99_orchestration` | `deltabot.runtime` | Wiring, lifecycle, supervision, E2E/chaos/demo tests | I/O |

---

## 3. Rulings on every open dispute

### 3.1 D1 — Dead Man Switch policy for S1

**Ruling: `dms.policy = "off"` for bracket-only strategies in every phase. The stop-sparing external watchdog is mandatory. `armed` is mandatory for any strategy that rests orders without an attached bracket.**

Reasoning. The exchange DMS cancels pending stops (§14, tested). For a strategy whose positions are protected by exchange stops, the DMS firing is exactly the event that removes protection at the moment the bot cannot restore it. A liveness-gated ack (needed to make the DMS meaningful on a hang) makes this *more* likely during a hang. The risk the DMS exists to prevent — stale resting entries filling while the bot is dead — is (a) bounded at 1R for S1, because every entry carries an attached bracket, and (b) close to zero under the 12A entry tactic, because IOC entries never rest. The external watchdog's `DELETE /v2/orders/all` with only `cancel_limit_orders: true` spares pending stops (§24.5), so it removes the stale-entry risk without the fatal side effect. Priority 1 (never die) decides it.

Binding conditions:
- The watchdog sends `cancel_limit_orders: true, cancel_stop_orders: false, cancel_reduce_only_orders: false` per traded product. S1 uses **no take-profit limit legs** (§4, `14_strategy`), so no protective order is a plain limit order. The 11 gate re-verifies on demo that a pending stop **and** a resting reduce-only limit both survive this call.
- The watchdog is itself watched: it writes its own heartbeat row; the bot alerts if that row is stale for > 120 s. Under 12A a stale watchdog only alerts. Under 12B (resting entries) a stale watchdog **blocks entries**.
- The DMS service is fully built and tested (11 gate on demo with throw-away orders, plus one chaos-on-demo scenario in 99 on the exerciser symbol, attended).
- The ack thread design (separate thread, acks only if core liveness is < 5 s old, checks `process_enabled == true` on every ack, §14) is built as specified so that `armed` is ready the day a resting-order strategy is admitted.

### 3.2 D2 — Entry tactic

**Ruling: 12A (IOC limit at `entry_price_cap` with attached bracket) is the S1 entry tactic for all of M8 and M9. 12B (post-only chase) is built behind a flag and exercised only by the exerciser during M9. The decision to enable 12B for S1 is taken at M10 entry.**

Reasoning. Protection outranks cost (priority 1 over 3). Five behaviours on the protection path are unverified (listed as V1–V6 under `13_execution`). At $198 and 1 contract the maker saving is about $0.02 per trade. Running 12B for S1 during M9 would also break the frozen-window rule (A4): a tactic switch mid-window restarts the clock. Running it on the exerciser symbol produces the maker-share and missed-fill data needed for the M10 decision without touching S1's evidence. The edge verdict (Verdict B) is computed with **taker entries**; if S1 only works with maker entries, it does not work (QT-S D2a).

Fallback if V3 fails (IOC is not accepted together with `bracket_*` fields): the entry becomes a **GTC limit at `entry_price_cap` with attached bracket**, which is marketable and fills immediately against the book, followed by an OMS cancel of any remainder after 3 s. This keeps the bracket attached at fill time. The simulator and backtest model it identically (remainder cancelled, no chase).

IOC remainder rule (QT-S D2c): a partial fill is kept; the stop leg must cover exactly the filled size (see V1); the remainder is never chased.

### 3.3 D3 — Source of the signal bar

**Ruling: the REST-fetched closed bar is the decision source, with QT-S's three conditions, made exact here.**

Reasoning. On 1h bars, a delay of seconds costs nothing measurable, and "parity by construction" (the live bot reads the same series the backtest reads) is stronger than "parity by test". Priority 2.

Exact rules (implemented in `06_market_data.ClosedBarResolver`):
1. **Trigger.** A WS `candlestick_1h` message with a new `cst` (§11.6) for the traded symbol emits `BarRolled(symbol, series, closed_bar_start)`. If no rollover is seen by close + 10 s (quiet market), the 1 Hz timer emits it.
2. **Fetch.** The engine issues `FetchClosedBar` for each series it needs (`BTCUSD`, `MARK:BTCUSD`, and likewise for ETH), requesting `start = bar_start − 3×res`, `end = bar_start + 2×res` so that the forming bar is included. Retries at +5, +15, +30, +60, +90 s after close.
3. **Finality.** The fetched bar is final only if the response also contains the next bar (time = bar_start + res), **or** the fetch ran at ≥ close + 5 s and its OHLC equals the WS-built bar exactly.
4. **Deadline.** At close + 90 s with no final REST bar, the WS-built bar is used **only if** it was built from an uninterrupted stream for the whole hour (no reconnect, no gap > 15 s, not dirty). Otherwise the decision for that bar is **skipped** and journaled as `BarSkipped(reason)`.
5. **Cross-check.** WS-built vs REST bar: a difference greater than 1 tick in any of OHLC is logged; more than 3 per UTC day raises an alert.
6. **4h bars** are fetched the same way at 4h boundaries (00, 04, 08, 12, 16, 20 UTC). The 4h series is **never** aggregated locally from 1h bars in live unless the S1 spec says so and research does the identical aggregation.
7. **Dirty bars.** Bars overlapping a maintenance window, an auction, or a feed gap > 60 s are flagged `dirty`; S1 takes no entry decision on a dirty bar (exits and stop trails still run on the last clean information).

### 3.4 D4 — When the research verdict gates infrastructure

**Ruling:** `S1_SPEC.md` (R3, frozen and hashed) gates the **start of `14_strategy`**. The R2 edge verdict gates **M8** (strategy promotion). The R2 verdict MUST be **delivered** before **M5 exits**. A negative or "insufficient data" verdict triggers an immediate judge scope review with exactly the two options in QT-S D4: (i) a second strategy family goes through R1–R3 while S1's M8 is on hold; or (ii) the deliverable is declared "Verdict A only" and M8/M9 still run to prove mechanics, with every report labelled accordingly.

Reasoning. A protected, idempotent OMS is required even for an honest "no proven edge" outcome, so blocking M5 on research only serialises work. But building M6–M7 for weeks around an untested strategy is waste. The OMS does not need the spec to start, because this plan already fixes the semantics the OMS needs: bracket SL only (no TP leg), mark-price triggers, trail by amend on bar close only, tighten-only, no pyramiding, IOC-at-cap entries, reduce-only exits.

### 3.5 D5 — Unknown error codes

**Ruling: QT-S's tiered table is adopted for all phases, made exact, together with A11's registry.**

| Where the unknown code appears | Action |
|---|---|
| Read (GET) | Treat as `Transient`: retry with backoff (0.5, 1, 2, 4 s, max 4). Log, add to registry. No block. |
| Entry write (place) | Outcome `UNKNOWN` → resolve by cid (§8.8). Block entries on that product for a cooling-off of **4 closed 1h bars**. Alert. Recover automatically only if the cid is resolved and the next reconcile is clean. |
| Cancel of a non-protective order | Resolve the order's state by cid lookup; reconcile. No block unless unresolved after 60 s, then as entry write. |
| Protective path (stop place / amend, exit, flatten) | Apply A2 immediately (re-place, then flatten, then LOCK). |
| The **same** unknown code a second time within 24 h, or **any 3** unknown codes within 24 h | KillState `LOCKED`; operator classifies the code into `config/error_codes.toml` (A11). |

Reasoning. The developer is right that the correct response to an unknown code is unknown; the trader is right that a single odd testnet reply must not end every unattended night, because a rung that stops nightly never accumulates its required days. A repeat is the evidence of a systematic cause, and that is the moment a human is needed. On a 1h strategy a 4-bar cooling-off costs at most a few signals. The developer's stricter "operator ack on first occurrence" is **not** adopted for any phase: during attended phases the alert achieves the same human attention without stopping data collection.

### 3.6 Amendments A1–A11

| # | Ruling | Reasoning |
|---|---|---|
| **A1** Daily-loss latch | **Adopted.** KillState gains `DAY_STOP`. Entry permission = `Permission.entries AND KillState == NORMAL`. Day PnL is mark-to-market (realised + unrealised, after fees and funding) against equity at 00:00 UTC, from `08_portfolio`. `DAY_STOP` clears automatically at 00:00 UTC, journaled. | A loss limit is a decision about the day, not about health. If it lived in the health-driven permission, a reconnect would clear it. |
| **A2** Naked-position action | **Adopted with exact numbers.** At 5 s without a confirmed `pending` stop (clock starts at the WS `positions` create event): re-place the stop (journaled level; else 2×ATR(14,1h) from mark). At 15 s still unconfirmed: flatten with reduce-only IOC limit at mark ∓ 1% (sell below / buy above), up to 3 attempts 2 s apart. Still open after that: KillState `LOCKED` + alert. If the product is `disrupted_cancel_only`, flattening is impossible: alert every 60 s and LOCK; stops cannot be placed either, so the operator must be told. | An invariant without an action is a log line. |
| **A3** Tighten-only stops | **Adopted** as a domain validation rule on every stop amend: long → new ≥ old; short → new ≤ old. A loosening attempt is rejected and journaled as `InvariantViolation`. The only exception is the operator kill CLI. | Loosening trailing stops is the classic way 1R becomes 3R. |
| **A4** Freeze and version | **Adopted.** Spec version + content hash, parameter-file hash, dataset hash, code identity (git SHA, clean tree) on every backtest result and every live decision; trial log; holdout opened once; any change inside an M8/M9 window restarts the window unless a replay proves the trade list is unchanged. **The project MUST become a git repository at step 01** (it is not one today). A dirty tree is inadmissible at any gate. | Without provenance, parity and frozen-window results mean nothing. |
| **A5** Numeric gates | **Adopted.** All gates in §6 are numeric. | A gate the judge cannot measure is not a gate. |
| **A6** Data QA and provenance | **Adopted** as specified in QT-S §3.3. Suspect bars are flagged, never fixed; the backtest skips decisions on flagged bars just as live skips dirty bars. | Every edge verdict rests on this data. |
| **A7** Funding-time guard | **Adopted.** No new entry in the 10 min before `nfr` if the side would pay funding. Mirrored in backtest. | Small, free, and it keeps live and backtest identical. |
| **A8** Mechanics exerciser | **Adopted with restrictions.** The exerciser runs on a symbol that S1 does not trade (default `SOLUSD`, configurable; must be a live, operational perpetual). 1 contract. Scripted cycle: entry → bracket confirmed → one trail amend → exit, on a timer during configured attended hours. It goes through the full pipeline (Sizer, risk, permission, OMS) with `strategy_id = "exerciser"`. Its trades count towards the M9 mechanics count and are excluded from every performance metric. S1 still needs ≥ 15 of its own round trips. | A separate symbol avoids conflicts with "one position per symbol" and with `bracket_order_position_exists` (§24.5). |
| **A9** Cap in the spec | **Adopted.** `entry_price_cap` = breakout level ± 0.25 × ATR(14,1h) (+ for longs, − for shorts) unless R2 evidence supports another value, decided before the spec freezes. The cost hurdle assumes taker entry and taker stop exit. | Makes the OMS strategy-free and slippage bounded by construction. |
| **A10** Retirement rule | **Adopted, required at M8 start** (not M10): it needs only the backtest bootstrap distribution, which exists after 16. Breach → `LOCKED`, strategy returns to research. | Pre-registered so nobody argues it mid-drawdown. |
| **A11** Error-code registry | **Adopted.** Unknown codes are journaled with full body; the operator classifies them into `config/error_codes.toml`, loaded at startup only. | Turns D5 into a process. |

### 3.7 Additional judge rulings (not disputed, but needed for precision)

1. **Sizing at $198.** The Sizer computes `floor(risk_budget_usd / per_contract_risk_usd)`. It **never rounds up**. If the result is 0, the trade is skipped and journaled (`Skip(size_zero)`). During M8–M9 a hard cap of **1 contract per position** applies. "Audit mode" means the Sizer additionally journals the size it would have produced at a reference equity of $10,000, so the risk framework is exercised even when the account cannot express it. (This settles an ambiguity between QT-O §3 "never round up by > 50%" and JP "always round down": always round down.)
2. **Freshness thresholds** (correcting QT-O §4.6, because `ob_l1` legitimately publishes only every ≤ 5 s when unchanged, §11.6): mark ≤ 6 s, `ob_l1` ≤ 10 s, WS heartbeat ≤ 15 s on each socket, last clean reconcile ≤ 120 s, clock skew ≤ 2 s (warn > 1 s), loop lag ≤ 2 s.
3. **Index-divergence guard** (mirrors the research QA flag): if |last traded − index| / index > 1% on a symbol, entries on that symbol are blocked.
4. **Strategy exits** (Donchian exit, regime flip, max hold, orphan time-out) use the **ExitTactic**: reduce-only IOC limit at the reference price ∓ 0.5%; if unfilled or partly filled, up to 2 more attempts at ∓ 1%; then reduce-only market. Stops remain exchange stop-market orders on mark (§10.5).
5. **Leverage.** Set explicitly to 5x at startup for each traded product (§10.2). If a position is open and the current leverage differs, do **not** change it; block entries on that product and alert.
6. **Fees in the books.** `08_portfolio` books a provisional fee from the GST-inclusive model at fill time and finalises it from `/v2/fills` `commission` during reconcile. A difference > 1e-6 USD alerts.
7. **WS channels in v1.** Public: `ob_l1`, `mark_price` (explicit `MARK:` symbols), `candlestick_1h` (traded and `MARK:`), `funding_rate`, `spot_price` (index symbols), `system_status`. Private: `orders`, `positions`, `v2/user_trades`, `margins`, `product_updates`. Not used: `ob_updates`, `ob_l2`, `trades`, `user_trades`, every legacy channel (§11.1).
8. **Journal retention.** Market events reaching the engine are conflated to at most 1 per second per (channel, symbol) before journaling, and market-event segments roll daily into compressed files. Account, execution, command and control records are kept forever.

---

## 4. The final ordered list of build steps

**Conventions for every step:**
- Folder `NN_name/` contains `CLAUDE.md`, `pyproject.toml`, `src/deltabot/<pkg>/`, `tests/`. There is **no** `src/deltabot/__init__.py` (PEP 420 namespace, see §8).
- "Universal gate" for every step: all its tests green; `ruff`, `mypy --strict` (for pure packages) and `lint-imports` green; the public interface frozen in its `CLAUDE.md`; if the step touches the exchange, the relevant `exchange_tests/` suite is re-run and shows no new surprises; git tree clean.
- Reviewer: the Trader reviews 02, 08, 10, 11, 13, 14, 16; the Developer reviews the rest; the Tester reviews every gate.
- All money and prices are `Decimal`. Floats are allowed only inside smoothing indicators (ATR, EMA) and research code.
- Signatures below are the frozen public interface. Private helpers are free.

---

### 00_research — Edge evidence (parallel from day 1, offline)

- **Purpose.** Answer "is there an edge worth trading?" early, and produce the frozen `S1_SPEC.md`.
- **What to build.**
  - `deltabot.research.download`: `download_candles(symbol: str, resolution: str, start_s: int, end_s: int, out: Path) -> DatasetManifest`. Public REST only (`GET /v2/history/candles`, weight 3), pages backwards by `end` in 4000-row windows, sorts ascending, drops the forming bar, de-duplicates (§7.1, §24.2 #1, #3, #25). Series: `BTCUSD`, `ETHUSD`, `MARK:BTCUSD`, `MARK:ETHUSD`, `.DEXBTUSD`, `.DEETHUSD` at 1h and 4h; `FUNDING:BTCUSD`, `FUNDING:ETHUSD` at 1h.
  - `deltabot.research.qa`: `qa_report(df) -> QaReport` — missing hours, duplicate timestamps, zero-volume bars, OHLC violations, > 8σ jumps vs index, traded/index divergence > 1%. Flags are columns, never corrections.
  - `deltabot.research.manifest`: SHA-256 of every Parquet file; `DatasetManifest(series, start, end, rows, sha256, qa_summary)`; the **holdout** (last 6 months) in separate files whose hashes are recorded at R1 and which the screen refuses to open until `S1_SPEC.md` is frozen (an explicit `--open-holdout --spec-hash=<hash>` flag; opening is journaled in `trials.jsonl`).
  - `deltabot.research.screen`: vectorised S1 (pandas/numpy), an **independent** implementation from `14_strategy` (independence is the point of the parity cross-check). Costs: taker 0.059% per side, 2 bp slippage per taker fill, gap stops at the worse of stop and open plus 0.1%, funding 0.01% per 8 h applied to the side that pays, integer contracts. It may import `deltabot.domain` fee and contract math once 02 exists, and `deltabot.portfolio.metrics` once 08 exists.
  - `deltabot.research.walkforward`: rolling 12-month train / 3-month test; robustness grid ≤ 3 parameters × 3 values; every run appended to `trials.jsonl` with (spec hash, param hash, dataset hash, git SHA).
  - Deliverables in the folder: `HYPOTHESIS.md` (written **before** the first backtest), `S1_SPEC.md` (semantic version + content hash), `reports/R2_verdict.md`.
- **How.** Scripts with CLIs (`python -m deltabot.research.download ...`), not notebooks. Notebooks are allowed for exploration but are **inadmissible as evidence**. httpx sync client with `User-Agent`; reads the REST base URL from `01_foundation` config once it exists (demo by default; production public URL only if the user answers Q4 "yes", via a research-only config key). Data goes to `data/` (git-ignored).
- **S1_SPEC.md must state:** bar source for every input (traded vs `MARK:`), N for Donchian, EMA length for the 4h regime, ATR length and percentile window for the vol gate, stop multiple (2.5×ATR), chandelier multiple (3×ATR), Donchian exit length, max hold, `entry_price_cap` formula (A9), funding guard (A7), dirty/flagged bar rule, orphan policy, the exact decision timing used by the backtest (decision at bar close; fill reference = the next bar's open in the screen, capped at `entry_price_cap`), and "no take-profit leg".
- **Dependencies.** None to start. Uses 01/02/08 when available.
- **Deliverables.** Parquet datasets + manifests; QA reports; `trials.jsonl`; `HYPOTHESIS.md`; `S1_SPEC.md` (hashed); `R2_verdict.md`.
- **Exit gates.** R1: datasets + QA + hashes, holdout sealed. R3: `S1_SPEC.md` frozen → unblocks `14_strategy`. R2: verdict delivered **before M5 exits**, judged against Verdict B criteria 1–3 (§6) — "pass", "fail" or "insufficient data".
- **Parallel with.** Everything.

---

### 01_foundation — Config, secrets, time, numbers, ids, logging

- **Purpose.** The stable base every other part imports; nothing domain-specific.
- **What to build.**
  - `config.py`: `class Settings(BaseModel, frozen=True)` with `env: Literal["demo","live"]`, `rest_url`, `ws_public_url`, `ws_private_url`, `api_key: SecretStr`, `api_secret: SecretStr`, `user_agent`, `symbols`, `exerciser_symbol`, `risk: RiskLimits`, `safety: SafetyConfig`, `dms: DmsConfig`, `execution: ExecutionConfig`, `paths: Paths`. `load_settings(toml_path: Path, env_file: Path | None) -> Settings`. In `demo`, any URL not under `*.testnet.deltaex.org` is a fatal error. `live` additionally requires `--live-i-understand` and a separate `config/live.toml` (neither used in this plan).
  - `timeutil.py`: `from_unix_s`, `from_ms`, `from_us`, `from_iso`, `parse_order_ts` (accepts µs string or ISO, §24.5), `to_us`, `floor_to_resolution(ts_us, res) -> int`. All return tz-aware UTC (§4.2).
  - `numbers.py`: `D(x) -> Decimal | None` (`Decimal(str(x))`, handles `"9.11E+3"`); `json_loads = partial(json.loads, parse_float=Decimal)`; `json_dumps_compact(obj) -> str` (`separators=(",",":")`, Decimal → str).
  - `clock.py`: `class Clock(Protocol): def now_ns(self) -> int; def monotonic_ns(self) -> int`; `RealClock`; `FixedClock`/`ManualClock` for tests.
  - `ids.py`: `CidGenerator(bot_tag: str, run_id: int, start_seq: int)`, `next() -> str` — format `{bot_tag:3}{run_id base36:6}{seq base36:≥6}`, ≤ 32 chars (§8.1, §24.5), never reused.
  - `logging_setup.py`: `configure_logging(level, json: bool, log_dir: Path) -> None` — `QueueHandler`/`QueueListener`, JSON formatter, **redaction filter** (drops `api-key`, `signature`, any 64-hex string, the secret's value), `key_fingerprint(key) -> str` (sha256[:8]).
- **How.** pydantic v2 (settings only), python-dotenv, `tomllib`. Root `config/demo.toml` created here with every limit in §3 and §4 `10_risk`/`11_safety`. Initialise the git repository here (A4).
- **Dependencies.** None.
- **Deliverables.** Package; `config/demo.toml`; `.env.example` updated; `scripts/dev_install.ps1`; root `pyproject.toml` (tool config) and `constraints.txt`; git init.
- **Exit gate.** Timestamp tests for s, ms, µs, ISO; `D("1.43224E+6") == Decimal("1432240")`; JSON numbers parse to `Decimal`; demo config refuses a non-testnet URL; a redaction test proves key and secret never reach any handler; cids unique across 1,000 simulated restarts, all ≤ 32 chars.
- **Parallel with.** 00.

---

### 02_domain — Shared contracts and pure rules

- **Purpose.** The lingua franca of live, sim, replay and backtest, plus every pure rule on orders and contracts.
- **What to build.**
  - `types.py` (frozen, slotted dataclasses): `Instrument` (product_id, symbol, tick_size, contract_value, position_size_limit, maker_fee, taker_fee, **GST factor 1.18 applied**, state, trading_status, price_band, settling_asset), `Side`, `OrderState` (`PENDING_NEW, SENT, OPEN, PARTIAL, PENDING_CANCEL, PENDING_AMEND, PENDING_TRIGGER, FILLED, CANCELLED, REJECTED, UNKNOWN`), `OrderIntent`, `StopSpec(trigger: Literal["mark_price"], stop_price, size)`, `TargetRisk(strategy_id, symbol, direction: Literal[-1,0,1], risk_fraction, stop_price, entry_price_cap, max_hold_until_ns, decision_bar_start_us, reason, spec_hash, param_hash)`, `SizedPlan`, `Skip(reason)`, `Order`, `Fill(fill_id, order_id, cid, symbol, side, size, price, role, position_after, ts_us, reason)`, `Position`, `Bar(series, start_us, res, o, h, l, c, v, final, dirty, source)`, `Quote`, `WalletBalance`.
  - `events.py`: the closed union `Event` — market (`QuoteUpdate`, `MarkUpdate`, `IndexUpdate`, `FundingUpdate`, `BarRolled`, `ClosedBarFetched`, `SystemStatusEvent`, `ProductStatusEvent`), account (`OrderUpdate`, `FillEvent`, `PositionUpdate`, `MarginUpdate`, `AccountSnapshot`), execution results (`OrderAck`, `OrderRejected(code, category, context)`, `OrderUnknown`, `CidResolved`, `CancelAck`, `AmendAck`), `ReconcileResult`, `ConnectionState(feed, state)`, `HealthSample` (skew, loop lag), `Tick(now_ns)`, `OperatorCommand`, `ShutdownRequested`. Every event carries `recv_ns` (adapter time) and, where present, `exch_ts_us`.
  - `commands.py`: the closed union `Command` — `PlaceOrder(cid, payload_intent)`, `AmendOrder(order_id, cid, new_stop|new_price, size)`, `CancelOrder(order_id|cid)`, `CancelAll(product_id, limit, stop, reduce_only)`, `ResolveByCid(cid)`, `FetchClosedBar(series, start_us, res)`, `RequestReconcile(reason)`, `SetLeverage(product_id, lev)`, `JournalNote(kind, payload)` (strategy context, decisions, skips), `RaiseAlert(level, msg)`.
  - `ports.py` (Protocols, async): `RestPort` (the typed endpoint subset used by executor, reconciler, safety, startup), `PublicStreamPort` and `PrivateStreamPort` (async iterators of decoded `Event`s plus connection-state events), `JournalPort` (`append`, `append_durable`). Implemented by 03/04/05 (live) and by `12_sim` (sim).
  - `errors.py`: `ErrorCategory` (`FATAL_CONFIG, CLOCK, RATE_LIMIT, TRANSIENT, MAINTENANCE, UNKNOWN_OUTCOME, FIXABLE, RISK, LIQUIDITY, ALREADY_DONE, MARKET_MODE, SCHEMA, UNEXPECTED`), `classify(code: str, http: int) -> ErrorCategory` covering every code in §12.2, §12.3, §12.4, §12.5, §24.6, plus `load_operator_codes(path)` (A11). Exceptions: `DeltaError(code, http, category, context, raw)` and subclasses `FatalConfig, ClockSkew, RateLimited, Transient, MaintenanceError, UnknownOutcome, Rejected`.
  - `contracts.py`: `notional`, `pnl`, `per_contract_risk(entry, stop, cv) -> Decimal`, `contracts_for_risk(risk_usd, per_contract_risk) -> int` (floor), `round_price(p, tick, side, passive) -> Decimal` (§20.2).
  - `fees.py`: `fee(notional, role, inst) -> Decimal` GST-inclusive (§10.3); `round_trip_cost(...)`; `funding_payment(position, rate, mark) -> Decimal` (§10.4).
  - `validation.py`: `validate_intent(i, inst, mark, cfg) -> list[str]` — price > 0, on tick, inside ±5% of mark for limits and ±15% for stops, stop side vs mark (§8.3, §24.5 `immediate_execution_stop_order`), integer size ≥ 1 and ≤ `position_size_limit`, no price on market orders, tif ∈ {gtc, ioc}, post_only only on gtc limit, exits `reduce_only`; `validate_stop_amend(old, new, side) -> list[str]` (**A3** tighten-only).
  - `payload.py`: `to_order_payload(i, inst, cid) -> dict` — `product_id` only (never with symbol, §24.5), prices as strings, size int, bracket fields with `bracket_stop_trigger_method: "mark_price"`, trailing sign rule (§8.2).
  - `bars.py`: the bar-close rule (new `cst` finalises the previous bar, §11.6) and `ClosedBarFinality` rules of §3.3 as pure functions.
  - `strategy_api.py`: `class Strategy(Protocol): strategy_id: str; def warmup(self, history: Mapping[str, Sequence[Bar]]) -> None; def on_bar(self, bar: Bar, ctx: StrategyContext) -> Sequence[TargetRisk]; def on_position_event(self, ev, ctx) -> Sequence[TargetRisk]; def snapshot(self) -> dict; def restore(self, ctx: dict) -> None`.
- **How.** stdlib only (`dataclasses`, `decimal`, `enum`, `typing`). hypothesis for properties.
- **Dependencies.** 01.
- **Deliverables.** Package; `ERROR_CODES.md` table generated from `classify`.
- **Exit gate.** Properties (≥ 10,000 examples each): rounding never more aggressive than intended; `contracts_for_risk` never exceeds budget and returns 0 instead of rounding up; payload never carries both id and symbol, never a price on a market order, never a non-tick price. Validation rejects every dangerous §24.5 input (`"0"` price, off-tick, symbol+id, market+price, 3× mark, wrong-side stop). Fee model reproduces 0.03577878 commission on 60.642 notional (§10.3) to 8 dp. A lint test fails if any code in §12.3/§12.4/§24.6 classifies as `UNEXPECTED`. Trader signs `TargetRisk`, the bar rules and `validate_stop_amend`.
- **Parallel with.** 00. **Unblocks** 03, 04, 05, 06, 07, 12.

---

### 03_journal — Durable write-ahead journal

- **Purpose.** Crash-safe record of every inbound event, every command, every cid (before send), strategy context, KillState and permission transitions; projections for queries; replay.
- **What to build.**
  - `Journal(path)`: `append(rec: JournalRecord) -> int` (ordered, non-blocking), `async append_durable(rec) -> int` (resolves after commit with `synchronous=FULL`; used for cids and KillState), `replay(run_id: int | None) -> Iterator[JournalRecord]`, `new_run() -> RunInfo`.
  - `Store`: `upsert_order`, `insert_fill(f) -> bool` (False = duplicate fill id), `strategy_context(strategy_id, symbol) -> dict | None`, `kill_state() -> KillStateRecord`, `last_stop_level(symbol) -> Decimal | None`, `error_registry_add(code, body)`, `cid_counter(run_id) -> int`.
  - `Heartbeat`: `write(component: str, now_ns, status)`, `read(component)` — rows used by the watchdog and the bot (bot every 5 s; watchdog every 10 s; "clean stop" marker).
  - Daily rollover of market-event segments to compressed files (§3.7.8).
- **How.** `sqlite3` WAL mode, **one writer thread** fed by a `queue.Queue`; readers use separate connections. JSONL mirror for grep. DB under `var/` (git-ignored).
- **Dependencies.** 01, 02.
- **Deliverables.** Package; schema migration v1; `python -m deltabot.journal.dump` CLI.
- **Exit gate.** 100 kill-during-write iterations leave the DB consistent and every `append_durable` that returned is present; replay reproduces records byte-identically; the cid counter never repeats across restarts; a persisted `LOCKED` survives restart; heartbeat rows readable by a separate process while the writer runs.
- **Parallel with.** 04, 05, 06, 07, 12.

---

### 04_rest — Signed REST client

- **Purpose.** The only code that speaks HTTP to Delta.
- **What to build.**
  - `signer.py`: `sign(secret: bytes, method: str, ts: str, path: str, query: str, body: str) -> str` (§5.2).
  - `transport.py`: `RestTransport(settings, limiter, skew, clock)`; `async request(method, path, *, params: list[tuple[str,str]] | None, body: dict | list | None, auth: bool, weight: int, lane: Lane, idempotent: bool) -> RestResult`. Builds the query string itself; serialises the body once and sends `content=` bytes; fresh timestamp per attempt; `User-Agent` always; parses JSON, HTML or plain text (§24.2 #6–8); maps errors via `deltabot.domain.errors.classify`; **writes are never auto-retried** (timeouts and 5xx on writes raise `UnknownOutcome`); reads retry with 0.5/1/2/4 s backoff; `expired_signature` retried once with a fresh timestamp, then `ClockSkew` (§5.4).
  - `limiter.py`: `WeightLimiter` — token bucket 50 weight/s plus fixed window 18,000 per 300 s (10% headroom on 20,000, §13); lanes `EMERGENCY > CANCEL > ORDER > READ`; `on_429(reset_ms)` freezes all lanes except EMERGENCY for `reset_ms + jitter`.
  - `skew.py`: `SkewEstimator.update(t_send_ns, t_recv_ns, request_in_time_us)`, `skew_s`; measured on an unauthenticated `GET /v2/orders` (401, uncached, §24.3).
  - `endpoints.py`: `DeltaRest` implementing `RestPort`: `products()`, `product(symbol)`, `candles(symbol, res, start_s, end_s) -> list[Bar]` (sorted ascending, forming bar flagged), `ticker(symbol)` (null-checked, §7.1), `balances()`, `positions(product_id)`, `positions_margined()`, `open_orders(product_ids)`, `order_by_cid(cid)`, `order_by_id(id)`, `orders_history(...)`, `fills(...)` (page_size ≤ 50), `place(payload)`, `amend(payload)`, `cancel(product_id, id|cid)`, `cancel_all(product_id, limit, stop, reduce_only)`, `set_leverage(product_id, lev)`, `get_leverage(product_id)`, `heartbeat_create(...)` (`default_ttl` required), `heartbeat_ack(id, ttl_ms) -> HeartbeatAck` (raises if `process_enabled` is not true, §14), `close_all(user_id)`, `rate_quota()`, `wallet_transactions(...)`.
  - A small **sync** client `DeltaRestSync` with the same signer and error mapping, for the DMS thread, the watchdog and the kill CLI.
- **How.** httpx 0.28 `AsyncClient` (HTTP/1.1 keep-alive, connect 5 s, read 10 s); port the verified logic of `exchange_tests/common.py`; respx for tests. §5, §6, §7, §8, §12, §13, §20.1.
- **Dependencies.** 01, 02.
- **Deliverables.** Package; `scripts/check_auth.py`; `scripts/smoke_order.py` (far post-only buy 10% below mark, lookup by cid, cancel, §20.3).
- **Exit gate.** Signer reproduces the §5.2 worked prehash; respx tests for every error shape (JSON object, string error, HTML 403, plain-text 404, `bad_schema` with several `schema_errors`, `expired_signature` with context, 429 with `X-RATE-LIMIT-RESET`); a write timeout raises `UnknownOutcome` and is never retried; a property test shows the limiter never exceeds either budget; demo smoke passes 3 consecutive times with 0 orders left open.
- **Parallel with.** 03, 05, 06, 07, 12.

---

### 05_ws — WebSocket lifecycle and decoders

- **Purpose.** Connection lifecycle and turning raw frames into domain events, never their meaning.
- **What to build.**
  - `connection.py`: `WsConnection(url, *, name, auth: WsAuth | None, subscriptions: list[ChannelSub], on_event: Callable[[Event], None], budget: ConnectBudget, clock)`; `async run_forever()`; `state ∈ {DISCONNECTED, CONNECTING, AUTHENTICATING, SUBSCRIBING, LIVE}`; emits `ConnectionState` on every transition. Behaviour: `enable_heartbeat`, 15 s receive watchdog (§11.3, §24.2 #12); `key-auth` (prehash `GET{ts}/live`, §11.4) and subscribe only after success; every WS auth failure → `FatalConfig` except `request_expired` (one retry) and `internal_server_error` (backoff); **one channel per subscribe message**; every `subscriptions` reply checked for `error`; `type:error` whole-message reject detected (§11.5); per-symbol "first data within 10 s" alarm; never `"all"` for `mark_price` or `ticker` (§24.2 #17–18); backoff 1, 2, 4 … 60 s + jitter; `ConnectBudget` ≤ 120 connects per 5 min per IP (§11.1).
  - `decode_public.py`: decoders keyed by `(endpoint="public", channel)` for `ob_l1`, `mark_price`, `candlestick_<res>` (with `cst`), `funding_rate`, `spot_price` (number `p`, null `ts`; use `recv_ns`), `system_status`.
  - `decode_private.py`: `(endpoint="private", channel)` for `orders` (order id field is `id`; fills and cancels both arrive as `delete`, distinguished by `state` and `reason`, §24.5), `positions`, `v2/user_trades` (`s` may be a string, `se` per symbol), `margins`, `product_updates`. Unknown fields ignored.
  - `SeqTracker` for `v2/user_trades.se` and `orders.seq_no` (reset after maintenance is expected, §11.7) → emits `SequenceGap` events.
- **How.** `websockets` 17 (`ping_interval=None`, `user_agent_header`); `json_loads` with Decimal; a fake WS server (`websockets.serve`) in tests; recorded payloads from `exchange_tests/results/*.json` as fixtures. §11, §20.4, §24.2, §24.5.
- **Dependencies.** 01, 02.
- **Deliverables.** Package; fixtures; `scripts/ws_soak.py`.
- **Exit gate.** Every recorded payload decodes; fake-server tests: watchdog reconnect, auth-fatal, subscribe-error detection, whole-message reject, connect-budget enforcement; **30-minute demo soak with 3 forced disconnects**: 0 lost subscriptions, each reconnect LIVE within 10 s, ≤ 120 connects.
- **Parallel with.** 03, 04, 06, 07, 12.

---

### 06_market_data — The market view

- **Purpose.** One consistent, freshness-aware market picture per symbol, and closed bars of known quality.
- **What to build.**
  - `MarketState`: `apply(ev: Event) -> None`; `quote(sym) -> Quote | None`; `mark(sym)`; `index(sym)`; `funding(sym) -> (rate, next_ts)`; `age_s(sym, feed, now_ns) -> float`; `is_fresh(sym, now_ns) -> bool` (thresholds §3.7.2); `index_divergence(sym) -> Decimal`.
  - `ProductStatusBook`: `trading_status(sym)`, `system_status()`, `maintenance_window() -> (start, finish) | None`, `auction_ended_bars(sym) -> int` (§15).
  - `BarAssembler`: `on_candle_tick(ev) -> list[Event]` (emits `BarRolled` and a WS-built `Bar` with `continuous: bool` and `dirty` flags).
  - `ClosedBarResolver`: `on_rolled(ev, now_ns) -> list[Command]` (FetchClosedBar), `on_fetched(ev, now_ns) -> list[Event]` (final `Bar` or nothing), `on_tick(now_ns) -> list[Command | Event]` (retries, deadline, fallback or `BarSkipped`) — exactly §3.3.
  - `BarHistory`: ring buffers per (series, res) with warm-up from REST.
- **How.** Pure Python, `bisect`; §7.1, §11.6, §15, §24.2.
- **Dependencies.** 02.
- **Deliverables.** Package; `scripts/bar_parity_probe.py` (runs 24 h against demo, compares WS-built and REST bars).
- **Exit gate.** Unit tests for every §3.3 rule including the forming-bar boundary; freshness flags flip within 1 s of their thresholds; **24 h demo probe: 24/24 bars equal for each of the 4 series (traded and MARK, BTC and ETH)**, or every inequality explained by a journaled feed gap.
- **Parallel with.** 03, 04, 05, 07, 12.

---

### 07_account_state — The exchange's view of us

- **Purpose.** Orders, positions, fills and balances as the exchange reports them.
- **What to build.** `AccountState`: `apply(ev) -> list[Anomaly]` (snapshot replaces, delta applies; accepts events for cids it has not seen acknowledged, §24.5); `position(sym) -> Position` (signed size, entry); `open_orders(sym=None)`; `pending_stops(sym)`; `order_by_cid(cid)`; `balance(asset="USD") -> WalletBalance`; `fills_since(ts)`. Fill de-duplication by fill id. Position source priority: REST `/v2/positions` > WS `positions` > `po` from fills (§10.6).
- **How.** Pure Python. §7.3–7.5, §9, §11.7, §24.5.
- **Dependencies.** 02.
- **Deliverables.** Package; scripted sequences from §24.5 as fixtures.
- **Exit gate.** The §24.5 market-buy sequence (orders create → user_trade → orders delete → positions create → margins ×2), both with WS-before-REST and REST-before-WS orderings, yields identical final state; duplicate fills are ignored; an `se` reset after a `maintenance_finished` is not an anomaly while a mid-session gap is.
- **Parallel with.** 03, 04, 05, 06, 12.

---

### 08_portfolio — Our books

- **Purpose.** PnL, equity and the inputs of every loss limit, plus the metric definitions shared by research, backtest and monitoring.
- **What to build.**
  - `Portfolio`: `on_fill(f, inst)`, `on_funding(sym, amount)`, `on_mark(sym, mark)`, `finalise_fee(fill_id, commission)`, `equity() -> Decimal` (USD wallet balance + unrealised), `sod_equity()`, `day_pnl_mtm()`, `hwm()`, `drawdown()`, `open_risk(direction) -> Decimal` (R units), `trade_ledger() -> list[TradeRecord]` (strategy_id, symbol, entry/exit times and VWAPs, initial R in USD, fees, funding, R-multiple, signal-bar close, arrival price, exerciser flag).
  - `metrics.py` (pure functions on the ledger and the daily equity curve): every definition in QT-S §3.1 — R-multiple, expectancy and t-stat, hit rate/payoff, Sharpe/Sortino (√365), max drawdown and time under water, implementation shortfall, stop slippage, fee ratio, maker share, funding PnL in R, live/sim ratio, protection coverage.
- **How.** Pure Decimal. §4.4, §7.4, §10.3, §10.4.
- **Dependencies.** 02, 07.
- **Deliverables.** Package; `METRICS.md` (definitions, the single source for 00/16/17).
- **Exit gate.** After a scripted 1-contract round trip on demo, equity change equals the `wallet/balances` change within 1e-6 USD, and fees equal the wallet `commission` transactions (with GST) within 1e-6; metric functions pass golden tests on a hand-computed ledger.
- **Parallel with.** 09, 10, 11 once done; starts after 07.

---

### 09_reconciler — Truth reconciliation

- **Purpose.** Compare local state with REST truth periodically and on triggers; decide repairs.
- **What to build.**
  - Pure: `diff(local: AccountSnapshot, remote: AccountSnapshot, inflight: Mapping[str, int], now_ns) -> ReconcileReport` (in-flight cids younger than 10 s ignored); `ReconcilePolicy.decide(history: Sequence[ReconcileReport]) -> list[Command | Event]` — a diff counts only if present in **2 consecutive** reports; transient diffs auto-repair (adopt remote); orphan stop with flat position → `CancelOrder`; persistent unexplained position mismatch → `KillTrigger(LOCKED, "position_mismatch")`.
  - `io.fetcher`: `async fetch_remote(rest: RestPort, product_ids) -> AccountSnapshot` (`/v2/orders`, `/v2/positions?product_id=` per product, `/v2/wallet/balances`, `/v2/fills` since last cursor).
  - Triggers: every 45 s; reconnect; `SequenceGap`; `OrderUnknown`; `UNEXPECTED` code; loop stall; `maintenance_finished`.
- **How.** §10.6, §11.7, §18.4, §19.
- **Dependencies.** 02, 07, 08 (04 via `RestPort` in `io`).
- **Deliverables.** Package.
- **Exit gate.** Fault-injection tests (missing fill, phantom order, position drift, orphan stop, wallet drift) each detected within 2 cycles; 0 false positives over 1,000 randomized in-flight interleavings; a REST weight budget of ≤ 25 per cycle for 2 products.
- **Parallel with.** 10, 11.

---

### 10_risk — Sizer and per-trade checks

- **Purpose.** Turn `TargetRisk` into an integer-contract plan, or say no.
- **What to build.**
  - `Sizer.size(t: TargetRisk, inst, equity, acct, mkt, streak) -> SizedPlan | Skip`: risk budget = 0.75% × equity × `risk_fraction` × loss-streak multiplier (0.5 after 6 consecutive losers until the next winner); per-contract risk = `|entry_ref − stop| × cv` + round-trip taker fees; contracts = floor; 0 → `Skip(size_zero)`; hard cap `max_contracts_per_position` (1 during M8–M9); audit field `would_size_at_reference_equity`; `direction = 0` → exit plan.
  - `RiskChecks.check(plan, acct, portfolio, mkt, now_ns) -> Approved | Rejected(reasons)`: cost hurdle (round-trip taker cost ≤ 15% of 1R); entry band (cap within ±2% of mark); stop band (±15%); liquidation buffer (`|entry − est_liq| ≥ 3 × |entry − stop|` at 5x isolated); gross notional ≤ 3× equity; per-symbol ≤ 2×; correlated same-direction open risk (BTC+ETH) ≤ 1.5R; one position per symbol per strategy; no pyramiding; no entry onto an orphan position; `available_balance` sufficient for margin + fees (§7.4); funding guard (A7). Exits bypass the cost hurdle, bands for entries, and the daily block, but never the runaway guard.
  - `RunawayGuard`: > 10 placements per minute per symbol, or > 3 consecutive identical rejects → `KillTrigger(LOCKED)`.
- **How.** Pure Decimal. QT-O §4, JP §0.
- **Dependencies.** 02, 06, 07, 08.
- **Deliverables.** Package; `RISK_TABLES.md` (Trader-authored table tests).
- **Exit gate.** 100% of Trader table tests, including: $198 equity with a 2% BTC stop → `Skip(size_zero)`; never rounds up; correlated cap skips the second symbol; cost hurdle skips low-volatility setups; loss-streak halving.
- **Parallel with.** 09, 11.

---

### 11_safety — Permission, KillState, kill CLI, DMS, watchdog

- **Purpose.** Decide whether the bot may trade at all, latch losses and integrity failures, and provide out-of-band protection.
- **What to build.**
  - Pure `PermissionEvaluator.evaluate(health: HealthSnapshot, status: ProductStatusBook, now_ns) -> Mapping[str, Permission]` where `Permission(entries: bool, exits: bool, amends: bool, reasons: tuple[str, ...])`. Entries require every predicate in §5.4. Exits require `trading_status != disrupted_cancel_only` and a working write path; in `disrupted_post_only` only stops act (no IOC or market). Permission is stateless except for recovery hysteresis (a clean reconcile after any feed or skew fault).
  - Pure `KillStateMachine` with states `NORMAL | DAY_STOP | FLATTENING | LOCKED`; `on_trigger(trigger, now_ns) -> list[Command | Event]`; `on_day_rollover()`; `on_operator_unlock(reason)`. Transition table in §5.4. Persisted via `append_durable`.
  - `NakedPositionRule` (A2) as a pure timer-driven rule consumed by 13.
  - `UnknownCodePolicy` (§3.5 table).
  - `io.kill_cli`: `python -m deltabot.safety.kill [--product SYM] [--flatten] [--unlock --reason TEXT]`. Default: cancel non-protective orders only (`cancel_limit_orders` only). `--flatten`: reduce-only close then cancel all including stops. Works with the bot not running (sync client). `--unlock` writes an `OperatorCommand` to the journal that the running bot reads.
  - `io.dms`: `DmsService(policy, rest_sync, liveness: Callable[[], int])` — create with `default_ttl`, ack every 10 s with ttl 30 s (`armed`) or ack every 30 s with ttl 180 s (`armed_long`), only when core liveness < 5 s old; `process_enabled` checked on every ack; `ttl: 0` on clean shutdown when positions remain (JP §3.4). Policy `off` → never created.
  - `io.watchdog`: separate process `python -m deltabot.safety.watchdog`; every 10 s reads the bot heartbeat row; if stale > 60 s and no "clean stop" marker and the bot PID is gone or its liveness is stale: `cancel_all(product, limit=True, stop=False, reduce_only=False)` for each configured product, alert, write its own heartbeat. Never touches stops.
- **How.** Pure state machines; `threading` + `DeltaRestSync` for DMS; Task Scheduler for watchdog start-up. §14, §15, §24.5.
- **Dependencies.** 02, 03, 06, 07, 08 (04 sync client in `io`).
- **Deliverables.** Package; `SAFETY_STATES.md` (transition tables).
- **Exit gate.** Model-based tests over all transitions: data faults → entries blocked → auto-recover after clean reconcile; −2.5% → `DAY_STOP` → clears at 00:00 UTC; −4% → `FLATTENING` → `LOCKED`; `LOCKED` survives restart and leaves only by operator; **no transition emits a command that cancels a protective stop while its position is open**. Demo checks: limit-only cancel-all spares a pending stop and a resting reduce-only limit; DMS create/ack shows `process_enabled` true and fires after a simulated core stall (throw-away order); kill CLI works with the bot stopped.
- **Parallel with.** 09, 10.

---

### 12_sim — Simulated exchange

- **Purpose.** One simulator, used as the OMS test double, the chaos-test exchange and the backtest fill engine.
- **What to build.**
  - `SimExchange(instruments, fee_model, fill_model, latency_model, rng_seed)` — synchronous and deterministic: `submit(cmd: Command, now_ns) -> list[Event]`; `on_market(ev, now_ns) -> list[Event]` (triggers stops on mark, fills resting orders); `on_funding(now_ns) -> list[Event]`; `snapshot() -> AccountSnapshot`. Models: real Delta error codes; tick truncation; post-only reject (`immediate_execution_post_only`); IOC remainder cancelled with `order_size_not_available_in_orderbook` (HTTP 200); reduce-only clipping (§24.5); attached brackets created on fill (leg sizing per V1 answer, configurable); `bracket_order_position_exists`; orphan stops left pending after a market close (§24.5); GST fees; funding every 8 h; mark-triggered stops; `duplicate_client_order_id`; WS-before-REST ordering.
  - `FillModel` (pessimistic, QT-R b2): passive fills only on trade-through by ≥ 1 tick; gap stops at worse of stop and open plus 0.1%; taker slippage 2 bp.
  - `FaultInjector`: write timeouts after the order was accepted (UNKNOWN), 5xx storms, 429s, dropped WS messages (sequence gaps), feed disconnects, maintenance and auction transitions, clock skew, loop stalls (via clock).
  - `io.adapter`: `SimRestAdapter` implementing `RestPort` and `SimStreams` implementing both stream ports, with simulated latency (median 230 ms REST, 100 ms WS), so the full runtime can run against the sim.
- **How.** Pure Python; seeded `random.Random`. §8, §9, §10, §24.5.
- **Dependencies.** 01, 02.
- **Deliverables.** Package; `SIM_FIDELITY.md` (each modelled behaviour with its § citation and its demo-verification status).
- **Exit gate.** Behaviour tests for every row of `SIM_FIDELITY.md`; determinism (same seed and inputs → identical event stream); after 13's demo scenario suite runs, the same scenarios against the sim produce the same terminal states.
- **Parallel with.** 03–11.

---

### 13_execution — The OMS

- **Purpose.** Turn approved plans into exchange orders; keep every position protected; make unknown outcomes boring.
- **What to build.**
  - Pure `OrderManager`: `on_plan(plan: SizedPlan, perm: Permission, now_ns) -> list[Command]`; `on_event(ev, now_ns) -> list[Command]`; `on_tick(now_ns) -> list[Command]`. Order state machine per §2 `OrderState`; cid allocated and recorded (command `PlaceOrder` carries it; the executor makes it durable before sending); events accepted before acks (match by cid, §24.5); `open_order_not_found` on cancel/amend → `ResolveByCid`, then treat as done (§8.5); batch never used in v1.
  - `EntryTactic`: `IocAtCap` (12A, default): IOC limit at `entry_price_cap` with `bracket_stop_loss_price` (mark trigger); fallback per V3 (§3.2). `PostOnlyChase` (12B, flag): post-only at best bid/ask, ≤ 2 reprices by amend, ≤ 1 bar, then IOC at cap for `target − filled` (from fills, never order size).
  - `ExitTactic` per §3.7.4.
  - `StopManager`: owns the invariant "exactly one pending, reduce-only, mark-triggered stop sized to the position"; trails by `AmendOrder` (`PUT /v2/orders {id, product_id, size, stop_price}`, §24.5) only on bar close and only via `validate_stop_amend` (A3); resizes on partial fills; runs `NakedPositionRule` (A2).
  - `OrphanCleaner`: after flat is confirmed by REST `/v2/positions` (§10.6), cancel own stops and reduce-only orders on that product (§24.5).
  - `UnknownResolver`: `UNKNOWN` → `ResolveByCid` → history → WS; no new order for that intent until resolved; re-send only with a new cid (§8.8).
  - `NakedPositionSweep`: startup routine producing commands for each position lacking a stop (journal level → 2×ATR → flatten).
  - `io.executor`: `CommandExecutor(rest: RestPort, journal: JournalPort, post: Callable[[Event], None])` — per-product FIFO (commands on one product run in issue order; products run concurrently); for `PlaceOrder` it awaits `journal.append_durable(cid record)` **before** the HTTP send; outcomes posted back as events.
- **[VERIFY] items that MUST be answered on demo and recorded in §24 of the reference before M5 exits:**
  - V1: After a **partial** fill of a bracketed entry, what size are the bracket legs, and do they resize on later fills?
  - V2: A post-only **amend** that would cross: is it rejected leaving the original, or is the order cancelled?
  - V3: Is IOC accepted together with `bracket_*` fields?
  - V4: Does amending a bracketed entry's price keep its bracket?
  - V5: After an attached-bracket entry fills, does the SL leg appear as its own pending order (id visible on WS `orders`), and can it be amended with `PUT /v2/orders`?
  - V6: Is a resting reduce-only limit spared by `cancel_all` with only `cancel_limit_orders: true`? (needed by D1)
- **How.** Pure state machines + async executor; hypothesis stateful testing against `12_sim`. §8, §9, §10.5, §12, §24.5.
- **Dependencies.** 02, 03, 07, 10, 11, 12 (04 via `RestPort`).
- **Deliverables.** Package; `scripts/demo_scenarios.py`; V1–V6 answers appended to the reference.
- **Exit gate.** Stateful property tests (≥ 2,000 runs with faults) show 0 invariant violations (no duplicate position, no naked position > 15 s of sim time and the A2 re-place always issued at 5 s, no loosened stop, no stop cancelled while its position is open). **Demo scenario suite at 1 contract, each scenario 3 times:** (1) entry with bracket → fill → stop pending; (2) trail amend; (3) strategy exit → orphans cleaned → flat via REST; (4) stop triggered → flat → orphans cleaned; (5) forced write timeout → UNKNOWN → resolved by cid, no duplicate; (6) kill -9 with position open → restart → sweep confirms or re-places stop within 15 s; (7) IOC miss (cap below market) → no position, journaled; (8) partial-fill handling per V1. Every scenario ends flat with 0 open orders. V1–V6 recorded.
- **Parallel with.** 14 (once R3 exists).

---

### 14_strategy — S1, indicators, orphan policy, exerciser

- **Purpose.** Pure decision logic, exactly as specified in `S1_SPEC.md`.
- **What to build.**
  - `indicators.py`: `donchian_high/low(bars, n) -> Decimal` (tick-rounded Decimal, comparisons in Decimal), `atr(bars, n) -> float`, `ema(values, n) -> float`, `percentile_rank(...)`. Incremental and batch forms; batch form used by golden tests.
  - `s1.py`: `S1(params, spec_hash, param_hash)` implementing `Strategy`. Emits `TargetRisk` with `stop_price` (2.5×ATR), `entry_price_cap` (A9), `max_hold_until_ns`; chandelier trail as a new `stop_price` on an existing direction (consumed by `StopManager`, tighten-only); exits as `direction = 0`. Funding guard (A7). No decision on dirty or flagged bars. `snapshot()/restore()` carry entry time, initial R, highest high/lowest low since entry, current stop.
  - `orphan.py`: `OrphanPolicy` — keep existing stop or 2×ATR; exit on next opposite Donchian signal or after 24 h; blocks new entries on that symbol (QT-S §3.5).
  - `exerciser.py`: `Exerciser(schedule)` — scripted cycle for A8 on the exerciser symbol; `strategy_id = "exerciser"`; may select 12B on its own symbol by config.
  - `paper.py`: nothing more than a config flag consumed by the runtime (paper = executor replaced by a logger); listed here so the strategy's `CLAUDE.md` documents that strategies cannot tell.
- **How.** Pure Python; numpy is not used in runtime code.
- **Dependencies.** 02, 06; `S1_SPEC.md` (R3).
- **Deliverables.** Package; `tests/golden/` with bars and expected decisions derived from the spec.
- **Exit gate.** Unit tests from every rule in `S1_SPEC.md`; golden test: indicator values equal the 00 screen's within 1e-9 relative (float) and exactly (Decimal breakout levels) on the same bars; `restore(snapshot())` round-trips.
- **Parallel with.** 13.

---

### 15_engine — The deterministic core and the sequencer

- **Purpose.** The single owner of ordering. The same `Engine` object runs live, paper, replay and backtest.
- **What to build.**
  - Pure `Engine(cfg, instruments, market, account, portfolio, reconcile_policy, sizer, risk, permission, kill, oms, strategies, clock_from_events)`; `handle(ev: Event) -> list[Command]` — the only entry point; synchronous; no I/O. Fixed order per event (§5.1).
  - `HealthAggregator`: builds `HealthSnapshot` from connection states, freshness, skew, loop lag, reconcile age, unknown orders, DMS/watchdog status.
  - `io.sequencer`: `Sequencer(engine, journal, executor, clock)`; `async run()`; `post(ev)` (thread-safe via `call_soon_threadsafe` for producer threads); critical FIFO queue, coalesced timer, market conflation slots (§5.2); journals every event before `handle`; hands commands to the executor; stamps `liveness_ns` every iteration.
  - `io.replay`: `replay(journal, run_id) -> list[Command]` for golden tests.
- **Dependencies.** 02, 06–11, 13, 14 (03 for the sequencer).
- **Deliverables.** Package; recorded golden journals.
- **Exit gate.** Golden replay: a recorded journal produces a byte-identical command stream (10 recorded sessions, including one with a reconnect and one with an UNKNOWN); priority test: account and execution events are never delayed behind market events by more than one handle call; conflation never drops an account event; the engine raises no exception under a 1-hour randomized event fuzz.
- **Parallel with.** 17.

---

### 16_backtest — Event-driven backtest and parity

- **Purpose.** Run the real engine over history through the simulator; compare with research.
- **What to build.**
  - `HistoricalEventSource(manifest, series, start, end)`: merges 1h and 4h bars and synthesises the event stream the live bot would see at each bar boundary (`BarRolled`, `ClosedBarFetched`, `MarkUpdate` at bar open/close, `FundingUpdate` every 8 h, `Tick`s), honouring QA flags as `dirty`.
  - `BacktestRunner.run(source, engine_factory, sim) -> BacktestResult` (trade ledger, equity curve, provenance tuple).
  - `WalkForward.run(...)` using the runner; `Bootstrap.distribution(ledger, n)` for A10 and Verdict B criterion 4.
  - `ParityHarness.compare(engine_ledger, screen_ledger) -> ParityReport`.
- **Dependencies.** 02, 12, 14, 15; 00 datasets and screen.
- **Deliverables.** Package; `reports/parity_S1.md`; `reports/bootstrap_S1.json` (used by A10).
- **Exit gate.** **Parity: 100% identical entry bars and sides** between the engine run and the 00 screen over the full non-holdout dataset (12A, chase disabled); per-trade PnL difference ≤ 0.1 bp of notional; total PnL difference ≤ 0.5%. Every result carries the full provenance tuple.
- **Parallel with.** 17.

---

### 17_monitoring — Metrics, alerts, evaluation reports

- **Purpose.** System health for operators and trading evaluation for the judge.
- **What to build.** `MetricsRegistry` (loop lag, queue depths, WS msgs/s, staleness, REST weight used, order round-trip latency, reconcile diffs, permission and KillState transitions); `Alerter` (console + rotating file by default; Telegram optional and **off** by default); `HealthFile` (`var/health.json`, every 5 s); `DailyReport` (`python -m deltabot.monitoring.daily --date`) using `deltabot.portfolio.metrics` per strategy, per symbol and total, exerciser excluded, plus the skipped-trade log; `TradeWhy` (for any trade: the bar, the indicator values, the TargetRisk, the Sizer output, the checks, the commands, the fills).
- **Dependencies.** 02, 03, 08, 15.
- **Exit gate.** On a replayed day, "why did we lose money yesterday?" is answerable from the report and `TradeWhy` in under 5 minutes (Tester-timed); every QT-S §3.1 metric present.
- **Parallel with.** 15, 16, 99 slices.

---

### 99_orchestration — Wiring, lifecycle, supervision, end-to-end tests

- **Purpose.** Assemble one running bot and prove it survives.
- **What to build.** `Runtime(settings, mode: Literal["paper","live_demo","sim"])` composing ports; `startup()`, `reconnect` handling, `shutdown()` (§5.3); `__main__`: `python -m deltabot run --mode paper|live_demo|sim`; single-instance lock (`msvcrt.locking` on `var/bot.lock`); Windows signal handling (`signal.signal` for SIGINT/SIGBREAK → `call_soon_threadsafe(post, ShutdownRequested)`); loop-lag watchdog thread; skew monitor (every 5 min); `supervise.py` (a Python supervisor restarting on exit 1 with backoff 5/10/20/60 s, never on 2); Task Scheduler XML templates for supervisor and watchdog; tests in `tests/e2e_sim/`, `tests/chaos/`, `tests/demo/` (opt-in `-m demo`, fee budget $2 per run).
- **Dependencies.** Everything.
- **Exit gate.** See §5.6 (integration order) and M7 in §6.
- **Parallel with.** Slices I1–I4 begin as soon as their parts exist (§5.6).

---

### 4.1 Build-order summary

```
Day 1 ─► 00_research (R1 → R3 → R2) ───────────────────────────────────────────────┐
         01 ─► 02 ─┬─► 03 ─────────────┐                                            │
                   ├─► 04 ─────────────┤                                            │
                   ├─► 05 ─────────────┤                                            │
                   ├─► 06 ─────────────┤                                            │
                   ├─► 07 ─► 08 ─┬─► 09 ┤                                           │
                   │             ├─► 10 ┤                                           │
                   │             └─► 11 ┤                                           │
                   └─► 12 ─────────────┴─► 13 ─┐                                    │
                         R3 ─► 14 ─────────────┴─► 15 ─► 16 ◄────────────────────────┘
                                                    └─► 17
                                         99 slices I1..I8 as parts complete
```

---

## 5. Orchestration design

### 5.1 Event flow: tick → signal → sizer → risk → OMS → fill → position → PnL

Inside `Engine.handle(ev)` the order of work is **fixed** for every event:

1. **Update state.** `MarketState`, `ProductStatusBook`, `BarAssembler`/`ClosedBarResolver`, `AccountState`, `Portfolio` apply the event (whichever are relevant).
2. **Health.** `HealthAggregator` recomputes `HealthSnapshot`.
3. **Kill and permission.** `KillStateMachine` processes any triggers produced in steps 1–2 (loss limits from `Portfolio`, mismatch from reconcile policy, liquidation/ADL fills). `PermissionEvaluator` computes per-product permissions.
4. **Protection first.** `StopManager` checks the stop invariant and A2 on every account event and every tick, independent of permission and KillState (except `disrupted_cancel_only`).
5. **Strategy** (only on a final closed `Bar` or a position event, and only if KillState ∉ {LOCKED, FLATTENING}): `strategy.on_bar` → `TargetRisk[]`. The decision, with indicator values, is emitted as `JournalNote`. The strategy context snapshot is emitted after every decision.
6. **Sizer** → `SizedPlan | Skip` (skip journaled with its reason).
7. **Risk checks** → `Approved | Rejected` (journaled).
8. **Permission gate.** Entries need `perm.entries and KillState == NORMAL`. Exits need `perm.exits` (allowed in DAY_STOP and FLATTENING). Trailing amends need `perm.amends` and KillState ≠ LOCKED.
9. **OMS** → `Command[]`.
10. Return commands. The sequencer hands them to the executor.

A full S1 entry, concretely (times are illustrative):

```
12:59:59.9  ob_l1 / mark updates arrive                → MarketState (conflated, ≤ 1/s/symbol)
13:00:00.3  WS candlestick_1h new cst for BTCUSD       → BarRolled(BTCUSD, 12:00)
            Engine → FetchClosedBar(BTCUSD 1h 12:00), FetchClosedBar(MARK:BTCUSD 1h 12:00)
13:00:05.4  executor → GET /v2/history/candles (×2)    → ClosedBarFetched events
            ClosedBarResolver: next bar present → Bar(final)
            S1.on_bar → TargetRisk(+1, stop=59,100.0, cap=61,020.0, risk_fraction=1)
            Sizer → SizedPlan(+1 contract) ; RiskChecks → Approved ; Permission → entries OK
            OMS → PlaceOrder(cid=db1…, IOC limit 61,020.0, bracket SL 59,100.0 mark)
13:00:05.5  executor: journal.append_durable(cid) → POST /v2/orders
13:00:05.7  WS orders create / v2/user_trades (po=1) / orders delete(fill) / positions create
            (may precede the REST reply, §24.5) → AccountState → Portfolio.on_fill (provisional fee)
            StopManager: position open, naked-clock starts
13:00:05.8  WS orders: SL leg pending (bracket) → StopManager: protected; naked-clock stops
13:00:05.8  REST reply (OrderAck, state closed)        → OMS reconciles by cid
13:00:50    reconcile cycle: /v2/fills commission      → Portfolio.finalise_fee
14:00:05    next closed bar: S1 chandelier → TargetRisk(same dir, stop=59,400.0)
            OMS/StopManager → validate_stop_amend (tighten) → AmendOrder(SL leg)
```

### 5.2 Sequencer and queues

- **One consumer task** (`Sequencer.run`) owns the engine. Nothing else calls `Engine.handle`.
- **Inputs, by priority:**
  1. `control` FIFO: `ShutdownRequested`, `OperatorCommand`.
  2. `critical` FIFO: private account events, executor results (`OrderAck`, `OrderRejected`, `OrderUnknown`, `CidResolved`, fetched bars), `ConnectionState`, `SequenceGap`, `ReconcileResult`, `HealthSample`.
  3. `timer`: a 1 Hz `Tick`, coalesced (at most one pending).
  4. `market` conflation slots keyed by `(channel, symbol)`, holding only the latest event. `BarRolled` and `system_status`/`product_updates` events are **not** conflated; they go to `critical`.
- **Drain rule:** take from the highest non-empty priority; market slots are drained when 1–3 are empty and at least once per second regardless (anti-starvation).
- **Journal before handle:** every event is appended (non-durable, ordered) before `handle`. Commands are journaled after `handle`. cid records are made durable by the executor before the HTTP send.
- **Executor:** per-product FIFO; products run concurrently; every outcome comes back as an event on `critical`. The core never awaits I/O.
- **Liveness:** the sequencer writes `liveness_ns` after every handle; the loop-lag thread and (when armed) the DMS thread read it; the heartbeat row is written every 5 s from it.
- **Backpressure:** if `critical` exceeds 1,000 pending events, entries are blocked (health predicate) and an alert is raised.

### 5.3 Startup, reconnect and shutdown sequences

**Startup** (§18.5 hardened; any failure before step 12 leaves entries blocked):
1. Take the single-instance lock. Load config. Print the banner: `ENV=DEMO`, URLs, key fingerprint, spec/param hashes, git SHA, DMS policy, entry tactic. Open the journal; start a new run id; load KillState (`LOCKED` stays `LOCKED`).
2. Clock skew on an uncached call; |skew| > 2 s → entries stay blocked and the bot re-measures every 30 s.
3. `GET /v2/products` → instruments; each traded symbol must be `live` and `operational`.
4. Signed `GET /v2/wallet/balances` (auth, IP, clock in one call). `FatalConfig` → exit 2.
5. DMS: if policy is `armed`/`armed_long`, create if missing and **ack immediately** with the stable id. (Skipped when `off`.)
6. REST `positions` per product and `open_orders`; REST candle warm-up (last 300 1h bars and 300 4h bars per series, sorted ascending, forming bar dropped).
7. **Naked-position sweep** (13) for every non-zero position: confirm one pending reduce-only mark stop of the right size; else re-place (journal level → 2×ATR); else flatten. Wait for confirmation (≤ 15 s per A2).
8. Leverage: set 5x where flat; where a position exists and leverage differs, do not change it, block entries on that symbol, alert.
9. Private WS: connect → heartbeat → key-auth → subscribe `orders`, `positions`, `v2/user_trades`, `margins`, `product_updates` one per message → snapshots replace local state.
10. REST reconcile: adopt positions and their stops; cancel resting non-protective orders; restore strategy context from the journal (adopted stop is a floor, A3); positions with no context go to the orphan policy.
11. Public WS: subscribe the v1 channels (§3.7.7) one per message; wait for first data per symbol (10 s alarm).
12. `strategy.warmup`; first heartbeat row; start the watchdog-liveness check; entries open when every predicate in §5.4 is green and KillState is `NORMAL`.

**Reconnect** (either socket, §18.6):
1. The connection posts `ConnectionState(DISCONNECTED)`. Permission: private down → entries blocked on all products; public down → entries blocked on affected symbols. Exits and amends continue where data and write path allow. Stops are never touched.
2. Backoff 1, 2, 4 … 60 s + jitter within the connect budget; re-auth; resubscribe one channel per message.
3. Snapshots replace local state; a `RequestReconcile(reason="reconnect")` runs.
4. Recovery to entries-allowed is automatic once the reconcile is clean and all predicates are green. No human.
5. After `maintenance_finished`: reset sequence trackers, run the naked-position sweep again, mark bars overlapping the window dirty, and wait for the auction to end plus 2 closed clean bars.

**Shutdown:**
1. `ShutdownRequested` → entries blocked (permission predicate `shutting_down`).
2. Strategy stops receiving bars; cancel resting non-protective orders; **keep protective stops**.
3. Flatten only if the operator passed `--flatten`.
4. If the DMS is armed and any position remains, send `ttl: 0` **after** the entries are cancelled.
5. Write the "clean stop" heartbeat marker (the watchdog stands down).
6. Close sockets; drain the executor (10 s); flush and close the journal; release the lock; exit 0.
Each step has a 10 s timeout; a hung step is logged and the next one runs.

### 5.4 Permission predicates and KillState transitions

**Entries on product P are allowed only if all hold:** KillState `NORMAL`; P `live` and `operational`; `system_status ∈ {live, api_fallback, degraded_mode}`; not within 30 min before a scheduled maintenance; ≥ 2 clean closed bars since the last auction or maintenance; mark age ≤ 6 s; `ob_l1` age ≤ 10 s; both sockets `LIVE` with heartbeat age ≤ 15 s; last clean reconcile ≤ 120 s old; |skew| ≤ 2 s; loop lag ≤ 2 s; no `UNKNOWN` order on P; no D5 cooling-off on P; no orphan position on P; index divergence ≤ 1%; leverage verified; executor `critical` backlog < 1,000; not shutting down; under 12B only, watchdog heartbeat ≤ 120 s old; when DMS is armed, the last ack had `process_enabled == true`.

**KillState transitions:**

| From | Trigger | To | Exit |
|---|---|---|---|
| NORMAL | day MTM PnL ≤ −2.5% of 00:00 UTC equity | DAY_STOP | automatic at 00:00 UTC |
| NORMAL, DAY_STOP | day MTM PnL ≤ −4%; liquidation buffer < 3× stop distance and an `add margin` (+ `change_margin`, §7.3) fails; A2 step 2 | FLATTENING | when flat is confirmed → LOCKED |
| any | drawdown ≤ −12% from HWM; liquidation or ADL fill (§10.5); reconcile position mismatch persisting 2 cycles; D5 repeat rule; runaway guard; A2 step 3; retirement rule (A10) | LOCKED | operator `--unlock --reason` only |

In every state, protective stops stay in place. LOCKED means protection only: A2 remains active; no strategy actions, no trailing, no entries.

### 5.5 Supervision and the watchdog

**Inside the process** (`asyncio.TaskGroup`): `sequencer`, `executor`, `ws_public`, `ws_private`, `reconcile_timer`, `skew_monitor`, `metrics`. Threads: `journal_writer`, `log_listener`, `loop_lag_watchdog`, and `dms_ack` (only when armed).
- **Adapters are restartable.** A WS or executor failure becomes a `ConnectionState` event; entries are gated; the adapter restarts with backoff.
- **The sequencer is not.** An exception in `Engine.handle` is a bug: log it, block entries, exit 1 (the journal plus the exchange are the recovery source; "let it crash").
- **Loop-lag watchdog thread:** if `liveness_ns` is older than 2 s, post a `HealthSample(stall)` (entries blocked, reconcile on recovery); older than 30 s, `os._exit(1)` so the supervisor restarts the process.

**Outside the process:**
- `python -m deltabot.runtime.supervise` (started by Task Scheduler at logon) runs the bot as a child; exit 1 → restart with backoff 5, 10, 20, 60 s; exit 2 (`FatalConfig`: auth, IP whitelist, signature, CDN 403) → no restart, alert; exit 0 → no restart.
- The external watchdog (separate Task Scheduler entry; §4 `11_safety`) cancels only non-protective limit orders if the bot is dead or hung for > 60 s, and alerts.
- Exit codes: `0` clean, `1` restartable crash, `2` fatal configuration.

### 5.6 How sim and live share the engine

| Port (in `02_domain.ports`) | Live adapter | Sim adapter | Backtest |
|---|---|---|---|
| `PublicStreamPort` | `05_ws` public | `12_sim.io.SimStreams` | `16_backtest.HistoricalEventSource` (synchronous) |
| `PrivateStreamPort` | `05_ws` private | `12_sim.io.SimStreams` | `SimExchange` events (synchronous) |
| `RestPort` | `04_rest.DeltaRest` | `12_sim.io.SimRestAdapter` | `SimExchange.submit` (synchronous) |
| `JournalPort` | `03_journal` SQLite | `03_journal` SQLite or in-memory | in-memory |
| `Clock` | `RealClock` | `ManualClock` driven by the sim | time taken from events |

`15_engine.Engine` and everything it composes (06–11, 13, 14) are **the same objects** in every mode. Paper mode = live adapters with the executor replaced by a logging executor that answers every `PlaceOrder` with a synthetic rejection `paper_mode` (so the OMS never thinks it holds a position). The paper-signal parity test (M8) compares the journaled `TargetRisk` stream with a `16_backtest` run over the same window.

### 5.7 Integration order in 99_orchestration

Each slice is a runnable configuration with its own test. A slice is not started until the previous one passes.

| Slice | Connected parts | Mode | Test that must pass |
|---|---|---|---|
| **I1 Skeleton** | 01, 03, 04 | demo | Startup steps 1–4: banner, skew, products, balances; exit 2 on a deliberately wrong key; exit 0 on Ctrl+C. |
| **I2 Market observer** | + 05 public, 06, 15 sequencer (engine with only market state) | demo | 24 h run: bar parity probe passes; freshness predicates flip correctly when the network is cut; no memory growth > 50 MB. |
| **I3 Account observer** | + 05 private, 07, 08, 09 | demo (read-only) | Manual 1-contract round trip in the demo UI is reflected exactly: AccountState = REST, Portfolio = wallet within 1e-6, reconcile clean within 2 cycles. |
| **I4 Guarded idle** | + 10, 11, 17 (permission, KillState, watchdog, kill CLI) | sim then demo | All permission predicates exercised via sim faults; KillState transitions; watchdog run against a killed bot; kill CLI with the bot stopped. No orders from the bot. |
| **I5 Execution with exerciser** | + 12, 13, 14 exerciser only | sim, then demo at 1 contract | The 13 demo scenario suite driven through the runtime by the exerciser; every scenario ends flat with 0 orders; chaos subset (kill -9 with position, WS drop mid-entry, write timeout). |
| **I6 Full engine in sim** | + 14 S1, 16 | sim / backtest | S1 over 3 months of history through the **runtime** with `SimStreams` equals the `16_backtest` result trade-for-trade. |
| **I7 Chaos suite** | everything | sim (+ two attended demo scenarios) | The M7 chaos matrix (§6). |
| **I8 Paper on demo** | everything, paper executor | demo | Enters M8. |

---

## 6. Milestones and release ladder

| M | Steps | Gate (all numeric conditions must hold) |
|---|---|---|
| **M1 Foundation** | 01, 02, 03 | All step gates; ≥ 10,000 hypothesis examples per sizing/rounding property, 0 failures; fee model exact to 8 dp; 100/100 kill-during-write runs consistent; 0 cid collisions over 1,000 restarts. |
| **M2 Gateway** | 04, 05 | 100% of §12.3/§12.4/§24.6 codes classified (0 `UNEXPECTED`); 100% of recorded payloads decode; demo REST smoke 3/3; WS soak 30 min, 3/3 reconnects ≤ 10 s, 0 lost subscriptions, ≤ 120 connects. |
| **M3 State** | 06, 07, 08, 09 | 24/24 bars × 4 series equal (or explained by journaled gaps); account state = REST after scripted round trip; portfolio vs wallet ≤ 1e-6 USD; reconciler: 100% fault detection within 2 cycles, 0 false positives over 1,000 interleavings. |
| **M4 Limits** | 10, 11 | 100% Trader table tests; 100% transition coverage; 0 transitions that cancel a protective stop; demo: stop and reduce-only limit survive limit-only cancel-all (V6); DMS `process_enabled` true and fires on stall. |
| **M5 Protected execution** | 12, 13 | ≥ 2,000 stateful runs, 0 invariant violations; demo scenarios 8 × 3 runs, 24/24 end flat with 0 orders; max naked time on demo ≤ 5 s; every UNKNOWN resolved ≤ 60 s; V1–V6 recorded in the reference. **R2 verdict delivered.** |
| **M6 Parity** | 14, 15, 16 | Golden replay byte-identical on 10/10 journals; engine vs screen: 100% identical entry bars and sides, per-trade PnL diff ≤ 0.1 bp, total ≤ 0.5%; runtime-in-sim = backtest trade-for-trade (I6). |
| **M7 Runtime and chaos** | 17, 99 | Chaos matrix: {kill -9 flat, kill -9 with position, hang 45 s, hang 10 min, WS public drop, WS private drop, 5xx storm 2 min, 429 burst, sequence gap, write timeout (UNKNOWN), maintenance + auction, clock skew 3 s, laptop sleep 5 min} × 20 seeded runs each: **100%** end with every open position protected by exactly one stop, 0 duplicate orders, 0 loosened stops; transient causes return to entries-allowed ≤ 120 s after the cause clears; watchdog cancels resting entries ≤ 90 s with stops untouched; "why" report ≤ 5 min. Attended demo: kill -9 with position → protected within 15 s of restart. |
| **M8 Paper on demo** | — | Entry condition: R2 verdict "pass" (or the judge's scope ruling, §3.4); A10 armed; spec/param/code hashes frozen. Over **≥ 14 consecutive days**: data-path uptime ≥ 95%; **100% decision parity** (every closed bar: the same `TargetRisk` or the same no-trade/skip as the backtest over the window); skipped-bar rate ≤ 2%; WS-vs-REST bar mismatches > 1 tick ≤ 3/day; 0 reconcile diffs unresolved after 2 cycles; daily report produced 14/14 days. |
| **M9 One contract on demo (Verdict A)** | — | Over **≥ 28 days**, with 1 contract cap: ≥ 30 round trips (exerciser included) and ≥ 15 S1 round trips; protection coverage 100% and no naked position > 15 s; 0 duplicate orders; 0 UNKNOWN unresolved after 60 s; 0 reconcile diffs unresolved after 2 cycles; portfolio = wallet within 1e-6 USD at 28/28 daily closes; fee ratio in [0.98, 1.02]; median stop slippage ≤ model + 5 bp; 0 LOCKED events of unknown cause; frozen window respected (A4). Also: one attended armed-DMS session on the exerciser symbol (D1). |
| **M10 Full demo size (Verdict B evaluation)** | — | Entry: user top-up answered "yes" and done; Verdict A held; 12B decision taken from exerciser data and V1–V5. Over **≥ 8 weeks** at the full risk framework (cap lifted to the Sizer's output, hard ceiling `max_contracts_per_position` = 20): Verdict A conditions keep holding; live R-multiples' mean inside the backtest 90% bootstrap interval; live/sim ratio in [0.8, 1.2]; A10 not breached. The final report states Verdict A and Verdict B explicitly. |

**Verdict B criteria** (QT-S §3.4, adopted): (1) walk-forward OOS after taker costs and pessimistic fills: expectancy > 0 with t ≥ 2.0 on ≥ 100 OOS trades pooled over BTC and ETH with the same parameters; OOS Sharpe ≥ 0.5 and ≥ 50% of IS Sharpe; max drawdown ≤ 20% at 0.75% risk; (2) ≥ 70% of the parameter neighbourhood with positive OOS expectancy; (3) holdout, opened once, expectancy > 0; (4) live consistency over M9 (and M10): live mean R inside the backtest's 90% bootstrap interval for the same n; live/sim ratio in [0.8, 1.2]. The number of trials is reported next to every result.

**Retirement rule (A10):** LOCKED and back to research if drawdown exceeds 1.5× the backtest's 95th-percentile max drawdown, or the rolling 50-trade expectancy falls below the 5th percentile of the backtest bootstrap.

Live money is **not** a rung of this plan.

---

## 7. Tech stack

**Runtime: CPython 3.14.7** — the existing `D:\projects\trading_bot\.venv` (`pyvenv.cfg`: `version = 3.14.7`, home `...\Python314`), standard GIL build. Reasons: it is installed and already runs the verified `exchange_tests`; `asyncio.TaskGroup` and `asyncio.timeout` give structured concurrency; `python -m asyncio ps <pid>` / `pstree` help inspect a hung bot. The free-threaded build is **not** used: we want a single-threaded, deterministic core.

| Concern | Choice | Status | Justification |
|---|---|---|---|
| HTTP | `httpx` 0.28.1 | installed | Async + sync clients with the same API (the DMS thread, watchdog and CLI need sync); explicit timeouts; `content=` bytes for signature exactness (§5.2); `respx` mocking. |
| WebSocket | `websockets` 17.4 | installed | asyncio-native; `user_agent_header`; `ping_interval=None` (we use app heartbeats, §11.3); `websockets.serve` doubles as the fake server in tests. |
| Secrets | `python-dotenv` 1.2.4 | installed | `.env` read once, in `01_foundation`. |
| Config validation | `pydantic` v2 | add | Settings only; domain uses dataclasses. If no 3.14 Windows wheel is available at step 01, fall back to dataclasses + manual validation (decision recorded in 01's `CLAUDE.md`). |
| Config format | TOML via stdlib `tomllib` | stdlib | No YAML dependency; config is printed and immutable at runtime. |
| JSON | stdlib `json` with `parse_float=Decimal` | stdlib | Correctness; ~15 msgs/s (§24.4) makes speed irrelevant. |
| Numbers | `decimal.Decimal` | stdlib | §4.1. |
| Persistence | `sqlite3` (WAL), single writer thread | stdlib | Transactional, inspectable, no server on Windows. |
| Research data | `pyarrow` (Parquet), `pandas`, `numpy` | add | Only in `00_research` and `16_backtest` reports; import-linter forbids them elsewhere. |
| Logging | stdlib `logging` + `QueueHandler` + JSON formatter | stdlib | Non-blocking, no extra dependency. |
| Testing | `pytest`, `pytest-asyncio`, `respx`, `hypothesis` (incl. stateful) | add | The five risky areas: signing, decoding, state machines, determinism, sizing. |
| Static checks | `ruff` (incl. banned-API), `mypy --strict` on pure packages, `import-linter` | add | Enforce layering and purity mechanically. |
| Packaging | `hatchling` build backend, editable installs | add | §8. |
| Not used | `ccxt`, `delta-rest-client` (hide brackets/DMS, lag the API, §17); `orjson` (no Decimal); `structlog`, `aiosqlite`, `sortedcontainers`, `pywin32`, NSSM (not needed; fewer moving parts and nothing downloaded from outside PyPI). |

Versions: every added package is pinned in `constraints.txt` at step 01 to a release at least two weeks old that ships a CPython 3.14 Windows wheel. `pip install -c constraints.txt` is the only install path.

---

## 8. Shared package and repo layout

```
D:\projects\trading_bot\
├─ CLAUDE.md                     # root rules: priorities (§1.5), layering, Decimal, secrets, how to run tests, step order
├─ DELTA_DEMO_BOT_REFERENCE.md   # source of truth (V1–V6 answers appended to §24 by step 13)
├─ pyproject.toml                # NOT a distribution: tool config only (pytest, ruff, mypy, import-linter)
├─ constraints.txt               # pinned third-party versions
├─ .env / .env.example / .gitignore   # .gitignore adds var/, data/
├─ config\
│  ├─ demo.toml                  # URLs, symbols, exerciser symbol, risk, safety, dms, execution
│  ├─ strategies\s1.toml         # S1 parameters (hashed, A4)
│  └─ error_codes.toml           # operator-classified codes (A11)
├─ scripts\dev_install.ps1       # installs constraints, then each step editable, in order
├─ exchange_tests\               # unchanged; the exchange contract tests
├─ brainstorm\                   # this debate
├─ data\                         # research Parquet + manifests (git-ignored)
├─ var\                          # journal DB, logs, health.json, bot.lock (git-ignored)
├─ 00_research\   (CLAUDE.md, pyproject.toml, src\deltabot\research\, tests\, HYPOTHESIS.md, S1_SPEC.md, reports\)
├─ 01_foundation\ (src\deltabot\foundation\)
├─ 02_domain\     (src\deltabot\domain\)
├─ 03_journal\    (src\deltabot\journal\)
├─ 04_rest\       (src\deltabot\rest\, scripts\)
├─ 05_ws\         (src\deltabot\ws\, tests\fixtures\)
├─ 06_market_data\(src\deltabot\market_data\)
├─ 07_account_state\ (src\deltabot\account\)
├─ 08_portfolio\  (src\deltabot\portfolio\)
├─ 09_reconciler\ (src\deltabot\reconciler\  + io\)
├─ 10_risk\       (src\deltabot\risk\)
├─ 11_safety\     (src\deltabot\safety\  + io\)
├─ 12_sim\        (src\deltabot\sim\  + io\)
├─ 13_execution\  (src\deltabot\execution\  + io\)
├─ 14_strategy\   (src\deltabot\strategy\)
├─ 15_engine\     (src\deltabot\engine\  + io\)
├─ 16_backtest\   (src\deltabot\backtest\)
├─ 17_monitoring\ (src\deltabot\monitoring\)
└─ 99_orchestration\ (src\deltabot\runtime\, tests\e2e_sim\, tests\chaos\, tests\demo\)
```

**How the folders form one package.**
- `deltabot` is a **PEP 420 namespace package**: no step ships `src/deltabot/__init__.py`; each ships `src/deltabot/<pkg>/__init__.py`.
- Each step's `pyproject.toml` declares a distribution named `deltabot-<pkg>` (hatchling, `packages = ["src/deltabot"]`), its third-party `dependencies`, and, under `[tool.deltabot] depends_on = [...]`, the steps it imports. Steps are not on any index, so `scripts/dev_install.ps1` runs `pip install -c constraints.txt <third-party set>` and then `pip install --no-deps -e NN_name` for each step **in numeric order**. A check script verifies `depends_on` against actual imports.
- Every module imports by absolute name: `from deltabot.domain import TargetRisk`, `from deltabot.rest import DeltaRest`. Never relative imports across steps, never `sys.path` hacks.
- **Layering contract** (import-linter, root `pyproject.toml`), top may import bottom, never the reverse:
  `runtime` → `monitoring`, `backtest` → `engine` → `strategy`, `execution` → `safety`, `risk`, `reconciler` → `portfolio` → `account`, `market_data` → `rest`, `ws`, `journal`, `sim` → `domain` → `foundation`.
  `sim` may be imported by production code only in `backtest` and `runtime` (sim mode); other steps use it in `tests/` only.
  Additional contracts: pure packages (`domain`, `market_data`, `account`, `portfolio`, `risk`, `strategy`, and the non-`io` modules of `reconciler`, `safety`, `sim`, `execution`, `engine`) may not import `deltabot.rest`, `deltabot.ws`, `deltabot.journal`, `httpx`, `websockets`, `sqlite3`, `asyncio`, `threading`; `pandas`, `numpy`, `pyarrow` only in `research` and `backtest`; nothing imports `deltabot.research` except `backtest` (for the parity harness); ruff banned-API forbids `time.time`, `time.monotonic`, `datetime.now`, `random` (unseeded) in pure packages.
- Tests run per step (`pytest NN_name/tests`) with `--import-mode=importlib` so equal test file names in different steps do not collide; the root `pytest` run executes all steps; `-m demo` tests are opt-in.
- Each step's `CLAUDE.md` contains: purpose, frozen public interface, invariants, reference sections, dependencies, exit gate, out-of-scope list, and "do not" rules. It is generated from §4 of this plan.

---

## 9. Questions requiring the user's decision

| # | Question | Why it matters | Default if unanswered |
|---|---|---|---|
| **Q1** | **Can you top up or reset the demo USD balance to about $10,000?** (§23.6, §24.5: currently ≈ $198 virtual) | At $198 one BTCUSD contract (~$60 notional) is ~30% of equity; the risk framework degenerates to "1 contract or skip", and many S1 signals will be skipped. | **Assume no.** The bot runs with strict floor sizing and a 1-contract cap; audit mode journals the reference-equity size. M10 (and the live-consistency part of Verdict B) is not reachable; the final report says so. |
| **Q2** | **Is a static-IP machine (VPS or broadband with fixed IP) available for unattended runs?** (§3, §24.3: NAT64 mobile network, shared changing IPs) | When the IP changes, every signed call fails with `ip_not_whitelisted_for_api_key` (exit 2). The watchdog uses the same key and also fails, but under 12A nothing rests and exchange stops stay in place. | **Assume no.** Runs happen on this PC; all IPs seen in errors are whitelisted; an IP change ends the run safely (exit 2, alert). M8/M9 count calendar days but require ≥ 95% (M8) data-path uptime, so runs must be mostly attended or restarted promptly. |
| **Q3** | **May the Windows Time service be enabled?** (§24.3: service stopped; one admin command: `Set-Service w32time -StartupType Automatic; Start-Service w32time; w32tm /resync`) | Signatures expire after 5 s (§5.3). A drifting clock eventually blocks trading. | **Assume no; the panel will not change system settings.** The bot measures skew at startup and every 5 min, warns > 1 s, blocks entries > 2 s, and retries `expired_signature` once. |
| **Q4** | **May `00_research` read *production* public candles (no key, read-only) to extend history?** | Verdict B needs ≈ 3 years of clean 1h history (§1.4). Demo traded-price history may be shorter or broken by testnet resets. | **Assume no.** Research uses demo traded and `MARK:` series, with the demo index series (`.DEXBTUSD`, `.DEETHUSD`) as the fallback for signal research. If the history is insufficient, the R2 verdict is "insufficient data" and §3.4 applies. The downloader is built source-agnostic; enabling production public data is one research-only config key and never affects runtime code. |

Two assumptions the panel makes without asking, because they have no external effect: the project becomes a local git repository at step 01 (A4), and alerts go to console and a log file only (Telegram stays off unless the user configures it).

