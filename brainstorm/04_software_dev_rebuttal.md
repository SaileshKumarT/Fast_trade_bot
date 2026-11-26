# 04 — Senior Software Developer: Rebuttal (Round 2)

Responds to: `01_quant_trader_opening.md` (cited as **T§x**). My opening is `02_software_dev_opening.md` (**D§x**). The reference is cited as **§x**.

The trader and I agree on more than either opening suggests. We both put "never die" and "know your state" ahead of edge. We both want a pure strategy, one writer, server-side stops, and backtest/live parity. Our real disagreements are narrow: the Dead Man Switch, where to cut the system into parts, and how fancy entry execution should be in v1. In several places the trader is right and I change my position below.

---

## (a) What I agree with and adopt

**Philosophy and strategy**
1. **Demo validates mechanics and costs. History validates edge** (T§1, T§D6). I said the same in D§0. I adopt the trader's wording as a project rule.
2. **S1 (1h Donchian/ATR breakout, 4h EMA regime filter, ATR-percentile vol gate, BTCUSD + ETHUSD) is the first and only v1 strategy** (T§3). As an engineer I like it. It trades rarely, decides on closed bars, and runs every safety-critical path we need to prove: entry, bracket, stop edit, exit, orphan cleanup and multi-day holds across funding and maintenance. A placeholder SMA on 1m bars would push the design the wrong way. **The trader is right on D1, and I drop the placeholder idea.**
3. **S2 only after S1 clears rung 6. S3 is research-only. S4 (market making/grid) is rejected.** Agreed. It also means v1 has no resting quotes, which matters for the DMS decision below.
4. **The strategy outputs a target in risk units and does no sizing** (T§P4). This is better than my `target_positions: Mapping[str, int]` (D§2 Part 10). That design leaked contract counts into the strategy. **I adopt `TargetIntent(symbol, direction, conviction, stop_price, take_profit?, max_holding_time, urgency)`**, plus one field I need, described in (b4): `max_entry_price` or `entry_price_cap`.
5. **Trading-flow rules in T§6, all adopted:** decide on closed bars only; turn intents into a target diff so re-issuing the same intent does nothing (this is my idempotency principle at the strategy level); "protection before celebration", meaning a position counts as naked until its stop leg is seen `pending`; exits get priority, skipping the cost hurdle and the daily block but never the runaway guard; after an exit, cancel orphan stops and confirm flat via `/v2/positions`; trailing stops move only on bar close.

**Risk framework (T§4): adopted as written**, with these engineering notes:
- 1R = 0.75% of equity including round-trip fees. Contracts always round **down**, and **skip** the trade if the result is 0. Cost hurdle: reject if cost exceeds 15% of 1R. Sanity bands: limit within ±2% of mark, stop within ±15%. These go straight into `validate_intent` / risk checks, and they are stricter than my ±5% band. **I adopt the trader's numbers.**
- Leverage 5x set explicitly; `|mark − liq| ≥ 3 × |mark − stop|`; `auto_topup` off; gross ≤ 3× equity, per-symbol ≤ 2×; correlated BTC+ETH ≤ 1.5R; one position per symbol per strategy; no pyramiding. No pyramiding also helps the engineering, because an entry with an attached bracket fails with `bracket_order_position_exists` when a position already exists (§24.5).
- Daily −2.5% → REDUCE_ONLY, −4% → FLATTEN → HALTED, −12% drawdown → HALTED, halve size after 6 losing trades in a row, runaway guard (more than 10 placements/min/symbol or more than 3 identical rejects).
- **Limits cannot change while running; a restart is required.** Agreed. It is also what the deterministic-core design needs: config is part of the replay input.
- **Liquidation or ADL fill → HALTED + post-mortem** (T§4.5). Agreed.

**The mode ladder RUNNING → REDUCE_ONLY → FLATTEN → HALTED, where HALTED needs a human to reset it (T§P9).** I adopt it and **correct my own design**. In D§1.4 I used "HALTED" for two different things:
- **A latched bot mode** (the trader's ladder). It is entered by policy breaches and leaves HALTED only through an explicit operator command, journaled.
- **An automatic entry gate**: a pure predicate over health (feeds fresh, auth OK, clock skew under 2 s, reconcile clean, product `operational`, no maintenance window). It closes and reopens by itself, for example during a WS reconnect.

The startup state is "gate closed" in mode RUNNING, not HALTED. Otherwise every restart would need a human, and that defeats a supervisor restart after a crash. The trader's market-status rules (T§4.6) become gate predicates, including no entries within 30 min of scheduled maintenance, 2 closed bars after an auction, and "dirty" bars excluded from signals.

**The validation ladder (T§5.1), adopted in full** as the release gates of the orchestration step (see d). The 100% trade-for-trade paper-signal parity target is exactly the determinism property I argued for in D§1.5. A mismatch is a bug, never noise.

**The account split (T§P6 vs T§P7).** "The trader never marks his own book." I accept the principle in its engineering form: **the execution step owns order lifecycle state, the account step owns positions, fills, PnL and equity, and each is written by exactly one component.** I had already separated them (D§2 Parts 07 and 09). We agree.

**Other agreements:** no ccxt (T§D7); BTC + ETH only (T§D8); vol-scaled sizing (T§D4, I never argued for fixed sizing); attached brackets on entry when flat, and if the bracket fails, flatten at market.

---

## (b) Point-by-point debate

### b1. Dead Man Switch: I concede for S1 v1, with a replacement that spares stops

The trader's argument is stronger than mine for S1. The key fact I underweighted: **every S1 entry carries an attached bracket** (`bracket_stop_loss_price`, §8.2). If the bot dies and a stale entry fills, the exchange creates the stop on fill, so **the stale-entry risk the DMS exists to prevent is already bounded**. Meanwhile a DMS firing would cancel the protective stops on positions we already hold (§14, §24.5). Arming the DMS for S1 trades a small, bounded risk for a large, unbounded one. **Conceded: the DMS is built and tested in v1 but not armed for S1** (`dms.enabled = false` in the S1 config). It becomes mandatory when S2 or any resting-quote strategy runs, as the trader says.

The trader asked for "a design where DMS kills only entries" (T§D2). One exists, just not inside the exchange's DMS. **§24.5 shows that `DELETE /v2/orders/all` with `cancel_limit_orders: true` (and `cancel_stop_orders: false`, `cancel_reduce_only_orders: false`) left the 4 pending stops untouched.** So I propose a **"software DMS" in the external watchdog**:
- It is a tiny separate process (Task Scheduler / NSSM) that reads the bot's heartbeat row in SQLite (written every 5 s).
- If the heartbeat is older than 60 s **and** the bot PID is gone or hung, it calls `cancel_all(product, limit=True, stop=False, reduce_only=False)` for each traded product and sends an alert. It never touches stops or reduce-only exits.
- It cannot help if the whole machine or network dies. In that case exchange stops stay in place (good), and stale entries remain but are bracketed (acceptable).
- It reuses `04_rest` and the same secret handling. It must be a separate process, because the point is to survive the bot.

Conditions for this concession, which I want as hard requirements:
1. Entries never go out without attached bracket fields while flat.
2. Every entry has a bot-side expiry (≤ 1 bar), journaled.
3. On startup the bot re-protects or flattens **before** the entry gate can open ("every position has exactly one reduce-only stop").
4. **[VERIFY on demo before step 11 closes]:** what size are the bracket legs after a **partial** fill of a bracketed limit entry, and do they resize on later fills? If the legs are created for the full order size, a partially filled position has an oversized reduce-only stop. That is harmless because reduce-only clips (§24.5), but must be modelled. If they are sized for the filled part and do not resize, the OMS must amend them. This is the one unknown the whole S1 protection story rests on.

### b2. Backtester and research in parallel from day one: agreed, split into two tracks

The trader is right that without a backtest we cannot know whether the bot should trade at all, and that §21 treating it as "optional step 13" is wrong. My worry is narrower: **a backtester built on day one before the shared types exist will re-implement the strategy**, and that is the exact failure the trader fears most (T§P3). So:

- **Research track R (day 1, no dependencies):** history downloader (public `/v2/history/candles`, 4000/call paged by `end`, ascending sort, drop forming bar, §7.1/§24.2) to Parquet; hypothesis written down; holdout locked; vectorised S1 screening in notebooks. It can be throwaway code and it never touches the write path. Nothing in it is ever promoted.
- **Promotion-grade backtester (step 13a)** starts as soon as step 02 freezes the contracts (`Bar`, `TargetIntent`, the `Strategy` protocol, the bar-close rule, the fee model with GST). It imports the **same** `deltabot.strategy.s1` and `deltabot.risk.sizing` code that live uses. That is days into the project, not weeks. S1 runs on 1h bars, so a bar-level fill model is enough for rungs 2–4. It needs no order-book simulator. The event-level `SimExchange` (13b) comes after execution exists, because its main jobs are testing the OMS and chaos tests.

**An engineering simplification that guarantees parity by construction:** for a 1h strategy, a few seconds of latency at bar close are irrelevant. So the **signal bar is the REST-fetched closed bar** (`/v2/history/candles` for the just-closed hour, retried until it appears and matches the WS `cst` rollover). That is the same source the backtester uses. The WS-built bar becomes a fast cross-check and the trigger, and the trader's "live bar == REST history" test (T§P2) becomes a runtime invariant instead of a hope. Cost: weight 3 per symbol per hour, which is negligible.

### b3. Ten parts (P1–P10) vs my 13 steps

Details in (c). In short: the trader's criterion for separating parts ("different failure mode, different clock, different owner of truth") is a good one and I adopt it. **Applied consistently, it gives more parts than ten, not fewer.**
- **Reconciler separate from account state (P8): conceded.** It has its own clock, does its own I/O, and its testing method is fault injection. It becomes its own step (08) rather than a function inside account state, as I had it.
- **Safety separate from risk (P9 vs P5): conceded.** Per-trade judgement and the bot-mode state machine fail differently. My opening put mode inside risk. I split it: `09_risk_sizing` and `10_safety`.
- **Where I hold firm:** P1 must be two steps (REST, WS). The trader's list is missing five things that each carry real risk: shared domain contracts, the write-ahead journal, the event sequencer, the simulated exchange as a test double, and the runtime lifecycle. They are not "extra modules". Each is a place where bugs live if nobody owns it.

### b4. Post-only entries that chase, then fall back to IOC: agreed on economics, staged in build

The fee saving is real even on demo (§10.3), and I won't fight it. The engineering risk is that "chase" hides **five unverified exchange behaviours and two races**:
1. Repricing by `PUT /v2/orders` keeps the id (§8.4), but **what happens when an edit of a post-only order would cross?** Is the edit rejected with the original left resting, or is the order cancelled? [VERIFY]
2. **Does editing a bracketed entry keep its bracket fields?** If we must cancel and replace instead, we need a new cid **and** must re-attach the bracket. [VERIFY]
3. **Is IOC allowed together with `bracket_*` fields?** If not, the IOC fallback lands unprotected for ~1 s until the OMS places a separate stop. [VERIFY]
4. The partial-fill bracket sizing from b1. [VERIFY]
5. Race: chase-cancel against fill. Cancel returns `open_order_not_found` because the order just filled. The OMS must treat that as "verify, then probably filled" (§8.5).
6. Race: partial fill during the chase. The IOC fallback size must be `target − filled`, computed from **fills**, never from the order's original size, or we over-fill.
7. "IOC if the breakout is still valid" would make the OMS call back into the strategy, which breaks the one-way flow. **Fix:** the intent carries `entry_price_cap` (for example breakout level + k·ATR, chosen by the strategy). The fallback is an **IOC limit at the cap**, never a market order. The OMS then needs no strategy knowledge, and slippage is bounded by construction.

**Proposal:** step 11 ships in two milestones. **11A:** entry = IOC limit at `entry_price_cap` with attached bracket. It is simple, deterministic, and fully covers the safety path. **11B (behind a flag):** post-only chase as an explicit, bounded `EntryTactic` state machine (at most 2 reprices, at most 1 bar, then IOC limit at the cap for the remainder). It is enabled only after the four [VERIFY] items pass on demo and the backtester models it identically: maker fill only if price trades through by at least 1 tick, otherwise taker at the cap (the trader's own rule, T§S2). At S1's 3–8 trades/month/symbol on a $198 account, the saving is cents per month. Shipping 11A first costs almost nothing and removes most of the execution risk from the first live-demo rung.

### b5. The ~$198 balance: full agreement, plus engineering consequences

I agree with the trader's ask: **the judge should ask the user to top up or reset the demo balance (§23.6, unknown whether possible)** to roughly $5–10k before rung 6. Until then: 1 contract or skip, and the risk engine runs in **audit mode** (it logs what it would have sized). What it means for engineering:
- The risk engine's skip-on-zero path is the **normal** path at $198, so it must be first-class and journaled, not an edge case.
- Each exchange-test run costs about $0.38 in fees (§24.5). The demo test suite needs a fee budget, and destructive demo tests stay opt-in (`-m demo`).
- Equity tolerance in the reconciler ("matches to the cent", T§P7) is right, but rounding has to be specified. Wallet values are Decimal strings, and GST is split into `amount_without_gst` + `gst` (§24.5). We compare at full precision and alert above 1e-6 USD.

### b6. Smaller points

- **`config.yaml` vs TOML:** not a hill. I prefer `tomllib` (stdlib, no extra dependency). The trader's requirement is "loaded at startup, printed, immutable", and both formats satisfy it.
- **"Naked for more than 5 s is severity-1":** agreed. The clock starts at the position-create event (WS `positions`), not the REST reply, because events can arrive first (§24.5).
- **Exit path bypasses the daily block:** agreed. It must also bypass the **entry gate** but **not** the `disrupted_cancel_only` guard, because exits get rejected there anyway (T§4.6).

---

## (c) Why the bot should be divided this way, and where the trader's split hides risk

**My criteria for a part.** A part is a unit that can be **verified on its own**: it has a frozen interface in its `CLAUDE.md`, its own acceptance test, and a done-condition that does not depend on later parts. I add the trader's criterion: **different failure mode, different clock, or different owner of truth ⇒ separate part.** Together these give the merged list in (d). Where the trader's split hides risk:

1. **P1 "Exchange Gateway" bundles two failure domains.** REST fails as *request/response with unknown outcomes* (timeouts on writes, 429s, CDN HTML, clock skew). WS fails as *stream lifecycle*: silent stalls, one bad channel rejecting the whole subscribe, wrong-schema-per-endpoint (§11.1, §24.2 #16/#19), sequence gaps, a connection budget of 150 per 5 min. The tests are different too (respx vs a fake WS server plus recorded payloads). By the trader's own criterion this is two parts. Bundled, it becomes the largest and riskiest step with the vaguest done-condition.
2. **There is no shared-contracts part.** If P2, P4, P5, P6 and P7 each define "Order", "Bar" or "Fill", we get the classic integration failure: a µs-vs-ISO timestamp (§24.5), a float that slipped in, a `size` that was a string (§24.5 `v2/user_trades.s`). The trader's parity requirement (P3 shares P4/P5) **cannot be met unless the contracts exist first.** `02_domain` is what makes it possible.
3. **The journal is buried in P10 "Monitoring".** The write-ahead record of each `client_order_id` (persisted **before** sending) is on the **crash-recovery critical path** of execution (§8.8). It is not an observability nice-to-have. Built last, as P10 would be, the OMS ships without durable idempotency, and a restart can reuse or forget cids.
4. **No part owns concurrency and ordering.** The trader's flow diagram (T§6) has arrows but no owner of *when* things happen. What happens if a fill event and a bar-close event arrive in the same millisecond? If the strategy reads account state while a fill is half-applied? If a reconcile correction lands mid-decision? Without a **single sequencer** (my `engine`), these races exist in every component and can't be reproduced. With it, every run is a replayable event sequence. That is also how 100% paper parity becomes achievable rather than aspirational.
5. **P3 bundles research, backtest and simulated exchange.** The research notebook (throwaway), the promotion backtester (shared code) and the event-level sim exchange (the **test double the OMS needs**) have different consumers and different deadlines. Bundled, either the OMS waits for research tooling, or research waits for exchange simulation.
6. **No runtime/lifecycle part.** The startup sequence (§18.5), reconnect (§18.6), graceful shutdown, supervisor exit codes, single-instance lock and Windows signal handling belong to nobody in P1–P10. P9 claims "graceful shutdown", but shutdown means orchestrating *every* part. These sequences are where real bots lose money (they start trading before reconciling, or shut down with half-cancelled orders). They need an owner and chaos tests.
7. **P9 mixes policy with runtime machinery.** The mode ladder and gate are pure policy. DMS heartbeats, the watchdog process and kill-switch REST calls are I/O. I keep the policy pure in `10_safety` and put the I/O services in the same step but behind ports, so the policy is unit-testable and replayable.

**The rule underneath all of this:** the *pure* parts (domain, market data, account, reconciler diff, risk, safety policy, OMS logic, strategy, engine) never import network or clock code. That is enforced by import-linter and is what makes live, paper, replay and backtest the same program.

---

## (d) Merged list of parts and build steps, with exit gates

Every step folder has a `CLAUDE.md` (purpose, frozen interface, invariants, reference sections, acceptance tests, out-of-scope), its own `pyproject.toml`, and tests. It is installed editable into the shared `.venv` as part of the `deltabot` namespace package.

**Universal gate for every step:** all tests green; import-linter green (no upward imports); public interface frozen in `CLAUDE.md` and reviewed by the other side (trader for 02, 09, 10, 12, 13; dev for the rest); the relevant `exchange_tests/` suites re-run with no new surprises if the step touches the exchange.

| Step | Part (trader's P#) | Exit gate before the next dependent step starts |
|---|---|---|
| **R** `research/` (from day 1, parallel, not promoted) | P3-research | Hypothesis for S1 written; 2–3 years of 1h BTC/ETH traded + `MARK:` candles in Parquet; holdout (last 6 months) locked and hashed; vectorised S1 screen done. No gate on production steps. |
| **01** `foundation`: config, secrets, time units, Decimal, ids, logging | (P1 base) | Timestamp tests for s/ms/µs/ISO incl. ISO order times (§24.5); `Decimal` of `"1.43224E+6"`; JSON numbers parse to Decimal; demo config **refuses** non-testnet URLs; log-redaction test proves the key/secret never appear; cid generator ≤ 32 chars and unique across simulated restarts. |
| **02** `domain`: types, contract math, fees (GST), rounding, validation, **bar-close rule**, `Strategy` protocol, `TargetIntent` (+`entry_price_cap`) | contracts for P2–P7 | Hypothesis properties: sizing never exceeds the risk budget, rounds down, skips at 0; prices always on-tick and in band; `to_order_payload` never sends both `product_id` and symbol, never a price on market orders. **Trader signs off `TargetIntent` and bar rules → unblocks 12 and 13a.** |
| **03** `journal`: write-ahead journal, SQLite (WAL) store, replay | (P10 journal part) | Kill-during-write test leaves the DB consistent; replay reproduces records exactly; cid counter never repeats after restart. |
| **04** `rest`: signer, transport, weight limiter, skew estimator, error taxonomy, typed endpoints | P1-REST | Signer matches the §5.2 prehash example; respx tests for every error shape (JSON object, string error, HTML 403, plain-text 404, `bad_schema`, `expired_signature`); writes never auto-retried; limiter respects budget under a property test; **demo smoke:** signed balances + far post-only place → lookup by cid → cancel. |
| **05** `ws`: connection lifecycle, heartbeat watchdog, backoff + connect budget, one-channel subscribes, decoders by (endpoint, channel) | P1-WS | All payloads in `results/*.json` decode; fake-server tests for watchdog reconnect, auth failure → fatal, subscribe-error detection, whole-message reject; **demo soak** 30 min with 3 forced disconnects, zero lost subscriptions. |
| **06** `market_data`: L1/mark/funding, `ob_updates` book with CRC32, candle builder, REST closed-bar fetch, staleness | P2 | Book checksum property test; **trader's parity test:** 24 h of live-built 1h bars == REST history bar-for-bar; staleness flags flip within threshold. |
| **07** `account_state`: orders/positions/fills/balances, snapshots + deltas, gap detection | P7 | Scripted §24.5 sequences (market buy order: create → user_trade → delete → positions → margins; WS-before-REST) produce correct state; fill dedupe by fill id; `se` reset after maintenance is not flagged. |
| **08** `reconciler`: periodic + triggered REST comparison, pure diff, repair policy | P8 | Fault-injection tests: missing fill, phantom order, position drift, orphan stop → each detected; two-consecutive-snapshot rule avoids false positives on in-flight orders; position mismatch emits "halt entries". |
| **09** `risk_sizing`: per-intent checks and sizing | P5 | Table tests authored by the trader: 1R sizing, skip-on-zero, cost hurdle, liquidation buffer, correlated cap, gross/per-symbol caps, loss-streak halving, audit mode at $198. |
| **10** `safety`: mode ladder (latched HALTED), automatic entry gate, market-status guard, kill switch (+ standalone CLI), DMS module (built, off for S1), **external watchdog with stop-sparing cancel-all** | P9 | State-machine tests incl. "HALTED leaves only via operator command"; **demo re-verification** that `cancel_all(limit only)` spares pending stops and reduce-only orders; kill CLI works with the bot not running; DMS arm/ack/`process_enabled` check passes on demo. |
| **11** `execution` (OMS): order state machine, write-ahead cid, unknown-outcome resolution, attached brackets, stop trailing via `PUT /v2/orders`, orphan cleanup. **11A:** IOC-limit-at-cap entries. **11B (flag):** post-only chase | P6 | Stateful hypothesis tests against a scripted fake; **demo scenario suite** (1 contract): entry + bracket, stop trail edit, exit, orphan cleanup, forced timeout → resolved by cid; every scenario ends flat with 0 orders. **The 4 [VERIFY] items in b1/b4 answered and recorded in §24 before 11B is enabled.** |
| **12** `strategy`: S1 implementation (pure), paper mode | P4 | Unit tests from the trader's spec; S1 runs unchanged in 13a and in paper mode. |
| **13** `backtest`. **13a:** bar-level backtester on shared strategy + sizing + fee code. **13b:** event-level `SimExchange` (real Delta error codes, tick truncation, post-only reject, IOC remainder, reduce-only clipping, GST fees, latency, WS-before-REST) | P3 | 13a: trader's rungs 2–4 (in-sample, robustness grid, walk-forward OOS ≥ 50% IS) **pass or S1 is not promoted**. 13b: the OMS scenario suite also passes against SimExchange, with identical outcomes to demo for the same scenarios. |
| **14** `engine`: deterministic sequencer composing 06–12 | (missing in P-list) | Golden replay: the same journal produces a byte-identical command stream; parity: the engine over a historical window produces the same trades as 13a. |
| **15** `monitoring`: metrics, alerts, trade journal ("why"), execution report (arrival vs fill, maker share), model-vs-reality report, daily report | P10 | The trader's test: "why did we lose money yesterday?" answerable from the journal alone in under 5 min on a replayed day. |
| **99** `orchestration`: runtime wiring, startup (§18.5 hardened), reconnect (§18.6), shutdown, supervisor, single-instance lock, Windows signals | (missing) | **Chaos suite on SimExchange:** kill -9, WS drop, REST 5xx storm, fake maintenance/auction, clock skew, loop stall → 100% end in a known safe state with every position stopped. Then the trader's ladder as release gates: **rung 5** paper parity ≥ 2 weeks at 100%; **rung 6** 1-contract live-demo ≥ 4 weeks / ≥ 30 round trips with zero unexplained reconcile diffs and 100% stop coverage; **rung 7** full demo size (after the balance decision). |

**What can run in parallel:** R from day 1. After 02: {03, 04, 05, 06, 12, 13a (with a sizing stub until 09)}. After 07: {08, 09, 10}. 13b after 11. 14 after 11 + 12. 15 alongside 14. 99 last.

**What I need the judge to rule on:**
1. DMS off for S1 v1, replaced by the stop-sparing watchdog (my concession, with the conditions in b1).
2. Entry tactic shipped as 11A first, 11B behind a flag after the [VERIFY] items.
3. Ask the user to top up or reset the demo balance before rung 6.
4. REST-fetched closed bars as the signal source, for parity by construction.
5. Adopt the 15 + 99 step list above as the merged plan.
