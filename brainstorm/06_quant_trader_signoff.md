# Round 3: Quant Trader sign-off on the joint proposal

> This reviews `05_joint_proposal.md` (cited as **JP**) and `04_software_dev_rebuttal.md` (cited as **SD-R**). My earlier documents are cited as **QT-O** and **QT-R**. Reference sections are cited as **§x**.

---

## 1. Verdict

**I sign the joint proposal, on condition that the six BLOCKER amendments below are adopted.**

The blockers are small. None of them changes the architecture. Each one closes a gap where the proposal is correct as engineering but leaves a trading decision either undefined or non-numeric, and a gate the judge cannot measure is not a gate. The nice-to-haves can be decided by the judge or deferred.

The developer drafted the proposal faithfully. Every trader requirement from QT-R is present: the research track, the Sizer and `TargetRisk`, the separate `08_portfolio`, the two state machines, parity between the vectorised and event-driven backtests, the pessimistic fill rules, the naked-position sweep, and the validation ladder as release gates. I also accept the developer's points in SD-R (c): REST and WS are separate parts, `02_domain` and `03_journal` come first, and the sequencer and runtime each have an owner. My ten-part list was missing all four of those.

### 1.1 Amendments

| # | Amendment | Where in JP | Class |
|---|---|---|---|
| **A1** | **Loss-limit blocks are latched until the next UTC day and are not recovered by health.** JP §0 maps "daily −2.5% → REDUCE_ONLY", but REDUCE_ONLY sits inside **TradingPermission**, which recovers automatically when health is green. As written, the daily-loss block could clear itself 30 seconds later after a reconnect. Fix: add a KillState value `DAY_STOP` (no entries; exits and stop amendments allowed; clears automatically at 00:00 UTC, journaled). The entry gate becomes `TradingPermission == RUNNING AND KillState == NORMAL`. Daily PnL is measured mark-to-market (realised plus unrealised, after fees and funding) against equity at 00:00 UTC, taken from `08_portfolio`. | §0 risk numbers; 11_safety | **BLOCKER** |
| **A2** | **Define what happens to a naked position, not just its severity.** JP §0 calls a position with no stop for more than 5 s "severity-1" but specifies no action. The rule: (1) at 5 s, re-place the stop (mark-triggered, reduce-only, at the journaled stop level, or 2×ATR if there is none); (2) if the stop is still not confirmed `pending` by 15 s, flatten with a reduce-only IOC limit at mark ±1% of mark, repeated up to 3 times; (3) if the position is still open after that, KillState `LOCKED` and alert. This must be an engine rule tested in `99` chaos, not operator judgement. | §0 invariant; 12_execution; 14_engine | **BLOCKER** |
| **A3** | **Stops may only tighten, and this is enforced in code.** JP states it only for adopted positions (§0 startup adoption). It must be a validation rule on *every* stop amend: for a long, new stop ≥ old stop; for a short, new stop ≤ old stop. Any loosening is rejected and journaled as a bug. The single exception is the operator CLI. A trailing-stop bug that loosens stops is the most common way a trend bot turns a 1R loss into a 3R loss. | 02_domain `validate_intent`; 12_execution | **BLOCKER** |
| **A4** | **Freeze and version parameters** (detailed in §3.2): a content hash for every spec and parameter set, journaled on every decision; no parameter changes inside an M8/M9 window; any change restarts the window's clock. Without this, a 100% paper-parity result over 2 weeks means nothing if someone tweaked N mid-window. | R3; 13_strategy; 03_journal; M8/M9 | **BLOCKER** |
| **A5** | **Put numbers on the M8/M9/viability gates** (§3.1 and §3.4). JP M9 says "costs within tolerance" and "live/sim PnL ratio ≈ 1". Those need numbers. | Release rungs | **BLOCKER** |
| **A6** | **Research data pipeline QA and provenance** (§3.3): a gap and duplicate report, maintenance-hole flags, a dataset hash recorded with every backtest result, and a stated fallback if demo history is shorter than 2 years. Every edge verdict rests on this data. | R1 | **BLOCKER** |
| A7 | A **funding-time guard**: do not open a new position in the 10 minutes before `nfr` if the side would pay funding (QT-O S3). The backtester applies the same rule. On demo the rate is pinned at 0.01%/8h, so this is small but free. | 13_strategy | nice-to-have |
| A8 | **M9 mechanics exerciser.** At S1's 3–8 trades per month per symbol, "≥ 30 round trips" means 2–5 months. Allow a tagged, 1-contract **scripted exerciser** (entry, bracket, trail, exit, run on a timer during attended hours) to count towards the *mechanics* count. Exerciser trades are **excluded** from every performance metric. S1 still needs ≥ 15 of its own round trips before M9 closes. | Release rungs | nice-to-have (strongly recommended) |
| A9 | The **S1 spec states `entry_price_cap` explicitly** (my proposal: breakout level + 0.25×ATR(14,1h)), and the **cost hurdle in the spec assumes taker entries**, consistent with the 12A default (see D2). | R3 / S1_SPEC.md | nice-to-have (needed by R3 anyway) |
| A10 | A **strategy retirement rule** (§3.4) wired into KillState: breaching it sets `LOCKED`, and the strategy goes back to research. | 11_safety, 16_monitoring | nice-to-have for v1, BLOCKER before M10 |
| A11 | Every newly seen error code is recorded in an **"error codes seen" registry** in the journal. Once the operator classifies a code, it becomes a known category in a config file loaded at startup (so it cannot change while running). This turns D5 from a recurring argument into a process. | 04_rest, 11_safety | nice-to-have |

---

## 2. Closing arguments on D1–D5

### D1. Dead Man Switch for S1: **I CONCEDE to the developer (`off`, with the stop-sparing watchdog).**

Our positions crossed during the debate. My opening said "do not arm it for S1" (QT-O §4.4). In QT-R I moved to "armed while we are watching" as a compromise. The developer has since closed the one gap I had left open in QT-O, a mechanism that kills only entries. §24.5 shows that `DELETE /v2/orders/all` with only `cancel_limit_orders: true` left the pending stops alone. The external watchdog does exactly what I wanted the DMS to do, without its fatal side effect. His second argument also holds: a liveness-gated ack makes the exchange DMS *more* likely to fire during a hang, which is precisely when stops are needed most.

Ruling I ask for:
- `off` for bracket-only S1 in every phase.
- The DMS is armed once, in a single attended M9 session, to test the mechanism.
- `armed` is mandatory for any strategy that rests orders without an attached bracket.

**Two conditions:**
- (a) **The watchdog is a gated component.** Its liveness is itself checked: the bot alerts if the watchdog's own heartbeat row goes stale. The `99` chaos suite includes "bot hung" and "bot dead", and checks that resting entries are cancelled within 90 s with stops untouched.
- (b) **The entry expiry is enforced by the exchange-facing path, not only by the strategy.** Every entry is IOC under 12A, so nothing rests anyway. Under 12B, a resting post-only entry older than 1 bar is cancelled by the OMS timer *and* falls under the watchdog's scope.

### D2. Entry style in v1: **I CONCEDE 12A (IOC limit at `entry_price_cap`) as the M9 default.**

The developer is right on the numbers. At $198 and 1 contract, the maker saving is about $0.02 per trade. The four [VERIFY] behaviours (partial-fill bracket size, post-only edit that would cross, whether an edit keeps the bracket, IOC combined with `bracket_*`) are real unknowns sitting on the protection path. Protection outranks cost in our own priority order (JP §0). I would be violating my own hierarchy to insist.

**Conditions:**
- (a) **The S1 edge verdict is computed with taker entries.** R2 and the S1 spec use the taker-entry cost (round trip ≈ 0.118% plus 2×2 bp slippage). Under 12A the backtest must not credit maker savings we do not take. If S1 only works with maker entries, it does not work.
- (b) **12B has a deadline.** The four [VERIFY] items are answered during M5, as JP already requires. 12B is built in M5 behind its flag, and is **evaluated in a side-by-side window during M9** on one symbol. The decision to make 12B the default is taken before M10, when the full size makes the saving material, and it is based on measured maker share and missed-trade rate.
- (c) **The IOC remainder.** If an IOC fills only partly at the cap, the bot keeps the partial position with its bracket resized to the filled size (pending the [VERIFY] answer). It does not chase the rest.

### D3. Source of the signal bar: **I CONCEDE the REST-fetched closed bar as the decision source**, with three conditions.

"Parity by construction" beats "parity by test" on 1h bars, and a few seconds of delay on an hourly signal costs nothing measurable. My objection was about dependency, not principle: a decision should not wait indefinitely on a REST call.

**Conditions:**
1. **Hard deadline.** The bot fetches the just-closed bar from `/v2/history/candles` with retries until close + 90 s. If the bar is not final by then, it uses the WS-built bar **only if** that bar was built from an uninterrupted stream for the whole hour (no feed gap or reconnect, not dirty). Otherwise it **skips that bar's decision**, and the skip is journaled. Never trade on a bar of unknown quality.
2. **Finality rule.** A REST bar counts as final only when the response also contains the *next* bar's `time` (the forming bar), or the request runs after close + 5 s and the bar's OHLC equals the WS-built bar. This guards against fetching a bar that is still forming at the boundary (§7.1: the newest candle is the forming one).
3. **Which bars.** Traded-price bars drive Donchian and ATR signals. `MARK:` bars are fetched the same way and used for the regime and trailing references wherever the spec says mark. The S1 spec names the source of each input, and R2 uses the identical series. A mismatch between the WS and REST bars above 1 tick is logged; more than 3 mismatches in a day alerts.

### D4. When the research verdict gates the infrastructure: **I CONCEDE the gate placement, and hold a deadline.**

The developer's best argument is decisive: a protected, idempotent OMS is required even for an honest "execution-only, no proven edge" outcome, so blocking M5 on research only serialises work. I accept: **R3 (written spec) before step 12; the R2 edge verdict gates M8 (strategy promotion).**

**What I hold, and ask the judge to rule:**
- **The R2 verdict must be *delivered* before M5 *exits*.** It gates M8, but its date is fixed. This keeps the project from building M6–M7 for weeks around a strategy nobody has tested.
- **A negative verdict triggers an immediate scope review by the judge.** The options are:
  - (i) a second strategy family goes through R1–R3 (for example S1 on 4h bars, or a time-series-momentum variant), with M6 step 13 on hold for that strategy only;
  - (ii) the deliverable is declared "viable execution bot, no proven edge" (see §3.4), and M8/M9 still run to prove the mechanics, with the evaluation report labelled accordingly.
- **What is not allowed:** iterating parameters on the holdout until something passes. The holdout is spent the moment it is looked at (§3.2).

### D5. Unknown error codes: **I HOLD a modified position**, and offer the judge a middle path.

The developer is right that the correct policy for an unknown code is unknown. I am right that a single odd response on a *testnet* should not stall an unattended overnight run until morning. Both concerns are met by separating *where* the code appeared from *how often* it recurs:

| Situation | Action |
|---|---|
| Unknown code on a **read** | Retry as a transient fault, log it, record it in the registry (A11). No block. |
| Unknown code on an **entry** write | Treat the outcome as unknown and resolve by cid (§8.8). Block entries on that product for a **cooling-off of 4 closed 1h bars**. Auto-recover only if the reconcile is clean and the cid resolved. |
| Unknown code on a **protective path** (stop place or amend, exit) | Apply the naked-position rule A2 immediately (re-place, then flatten). It is integrity, not policy. |
| **Same unknown code a second time within 24 h**, or **any 3 unknown codes within 24 h** | KillState `LOCKED`, operator classifies the code (A11). |

Why this is better than "hold until an operator acknowledges":
- On a 1h strategy, a 4-bar cooling-off costs at most a few missed signals.
- A repeat is the evidence that the code is systematic, and *that* is when a human is needed.
- An operator block on the first occurrence would, on this NAT64/testnet setup, end most unattended nights early. A demo run that stops every night produces too little data to get through M9.

If the judge prefers the developer's stricter rule during **M8–M9 attended phases**, I accept that as a phase-specific setting. My table should then apply to unattended running.

---

## 3. Trading-critical items the joint proposal still misses

### 3.1 The performance report: metric definitions (feeds A5)

`16_monitoring` lists metric names. These are the **definitions**, computed in `08_portfolio`/`16_monitoring` and identically in R2/13 so live and backtest are comparable. Every metric is reported **per strategy, per symbol, and in total**. Exerciser trades (A8) are excluded.

| Metric | Definition | Used for |
|---|---|---|
| **R-multiple per trade** | net PnL (after fees and funding) ÷ initial 1R in USD at entry | everything below |
| **Expectancy** | mean R-multiple; with **t-stat** = mean ÷ (sd/√n) | edge verdict |
| **Hit rate / payoff** | % of trades with R > 0; mean win R ÷ mean loss R | consistency with backtest profile (35–45%, 2–3R) |
| **Sharpe / Sortino** | daily mark-to-market returns on equity, annualised √365 | edge verdict, comparison only |
| **Max drawdown, time under water** | peak to trough on the daily equity curve; days to recover | risk sanity, retirement rule |
| **Implementation shortfall** | (fill VWAP − signal-bar close) × side, in bp; separately for entries and exits | execution quality |
| **Stop slippage** | (stop fill − stop trigger price) × side, in bp | gap model check |
| **Fee ratio** | actual fees ÷ modelled fees (GST-inclusive) | cost model check |
| **Maker share** | % of entry notional filled as maker (0% under 12A by design) | 12B decision |
| **Funding P&L** | sum of funding per trade, in R | carry sanity |
| **Live/sim ratio** | live PnL ÷ sim PnL of the *same* signals over the same window, with sim fills replayed against real bar data | model-vs-reality |
| **Protection coverage** | seconds of position-time with a confirmed `pending` stop ÷ total position-time | safety |
| **Skipped-trade log** | signals skipped by the Sizer (size 0), the cost hurdle, gates, or bar quality, each with a reason | understanding the gap between the strategy on paper and what the bot actually trades |

### 3.2 Parameter freezing and versioning (A4)

1. **The `S1_SPEC.md` version** carries a semantic version plus a content hash. The **parameter file** (`config/strategies/s1.toml`) carries a content hash. The **dataset** carries a content hash (A6).
2. Every backtest result records **(spec hash, param hash, dataset hash, code git SHA)**. Results that lack this tuple are not admissible at any gate.
3. Every live decision journals (spec hash, param hash, code SHA). The startup banner prints them.
4. **Trial counting:** R2 keeps a log of *every* parameter set and variant tried, including failures. The number of trials is reported next to the selected result, so we know how many variants were searched before the winner was picked.
5. **Holdout:** the last 6 months are kept in a separate file whose hash is recorded at R1. It is opened **once**, after the spec is frozen. Its single result is recorded whether good or bad. If S1 is changed after that, the holdout is spent and the next validation can only use data that arrives after the freeze (live paper data).
6. **No changes inside a window:** any change to the spec, parameters or strategy code during M8/M9 restarts that rung's clock. Bug fixes that do not change the trade list (proven by a replay of the window so far) are exempt.
7. Limits and parameters are immutable at runtime (already in JP §0). This extends that rule to the research side.

### 3.3 The research data pipeline (A6)

- **Sources:** traded `BTCUSD`/`ETHUSD`, `MARK:` and `.DEXBTUSD`/`.DEETHUSD` at 1h and 4h, plus `FUNDING:` (expected to be constant on demo; stored anyway). Paging is newest-first in 4000-row windows by `end`, sorted ascending, with the forming bar dropped (§7.1, §24.2).
- **QA report:** missing hours, duplicate timestamps, zero-volume bars, OHLC violations (high < max(open, close)), jumps of more than 8σ against the index, and stretches where traded and index prices diverge by more than 1%. These are typical of a testnet book, and §16 warns that last-traded can diverge. Suspect bars are **flagged, never silently fixed**. The backtester skips decisions on flagged bars, the same way the live bot skips dirty bars.
- **History depth:** if the demo traded-price history is shorter than about 2 years, or proves unreliable (testnet resets), the fallback for **signal research only** is the index series (`.DEXBTUSD`), which tracks real spot. **Question for the judge:** may R1 also read *production public* candles (no key, read-only) to extend history? Prices are index-based on both, so this is legitimate for research. The bot itself still never touches production URLs.
- **Live data capture:** from M3 onward, the bot's own journal of WS bars becomes a research dataset, so later research gets the true demo series as the bot saw it.

### 3.4 Definition of a "viable trading bot"

The project should claim one of **two clearly separate verdicts** and never blur them.

**Verdict A: a viable execution bot.** This proves the mechanics. It is reached at M9 if all of the following hold:
- 100% protection coverage. No naked position longer than 15 s, ever.
- Zero duplicate orders. Zero unresolved UNKNOWN orders after 60 s.
- Zero reconcile diffs left unresolved after 2 cycles.
- Portfolio equity equals `wallet/balances` within 1e-6 USD at every daily close.
- Fee ratio between 0.98 and 1.02. Stop slippage within model + 5 bp at the median.
- 100% M8 signal parity.
- Chaos suite passes 100%.
- ≥ 30 round trips (A8) over ≥ 4 weeks, with no LOCKED event of unknown cause.

**Verdict B: a viable trading bot.** This is Verdict A plus a demonstrated edge. All of the following must hold:
1. **Walk-forward out-of-sample, after taker costs and pessimistic fills:** expectancy > 0 with t-stat ≥ 2.0 on ≥ 100 OOS trades, pooled over BTC and ETH with **the same parameters**; OOS Sharpe ≥ 0.5; OOS Sharpe ≥ 50% of IS Sharpe; max drawdown ≤ 20% at 0.75% risk.
2. **Robustness:** ≥ 70% of the parameter neighbourhood shows positive OOS expectancy.
3. **Holdout** (opened once): expectancy > 0.
4. **Live consistency over M9:** S1's live R-multiples are consistent with the backtest distribution (live mean expectancy within the backtest's 90% bootstrap interval for the same number of trades), and the live/sim ratio is between 0.8 and 1.2. Demo can *falsify* the edge, for example through a bug or a cost model error. It can never *prove* it (§16).

If Verdict B fails but A passes, the honest deliverable is: "a safe, reconciled, protected execution bot. S1 shows no statistically demonstrated edge. Do not allocate real money." That is a legitimate and useful outcome, and the report must say exactly that.

**Retirement rule (A10).** In any phase, the strategy is set to `LOCKED` and sent back to research if either:
- (a) drawdown exceeds 1.5× the backtest's 95th-percentile max drawdown, or
- (b) the rolling 50-trade expectancy falls below the 5th percentile of the backtest's bootstrap distribution.

The rule is pre-registered now, so nobody argues it in the middle of a drawdown.

### 3.5 Smaller trading points

- **Cost hurdle under 12A:** 15% of 1R with taker entry and taker stop exit. At ATR-based BTC stops of about 2%, the cost is about 0.16/2.0 ≈ 8% of R. It passes, but on low-volatility days the gate will **skip** trades, which is intended. The skipped-trade log (3.1) makes this visible.
- **Correlated cap of 1.5R** with 1R = 0.75%: BTC and ETH in the same direction allow only one full-size trade plus half of another. At $198, with 1-contract granularity, the Sizer will often skip the second symbol. That is correct behaviour, but it must show up in the skipped-trade log, or M9 trade counts will surprise everyone.
- **Orphan policy (JP §0):** add "never pyramid onto an orphan". An orphan position blocks new entries on its symbol until it is closed.
- **Questions for the user (JP §4):** I add a fourth: *may research read production public candles for history depth?* (see §3.3).

---

## 4. Summary for the judge

- **Signed**, conditional on six blockers:
  - A1: the daily-loss block latches until 00:00 UTC through a new KillState `DAY_STOP`.
  - A2: a concrete naked-position action: re-place by 5 s, flatten by 15 s, then LOCK.
  - A3: stops may only tighten, enforced in code.
  - A4: parameter, spec and dataset hashes, plus frozen windows.
  - A5: numeric M8/M9 gates.
  - A6: data QA and provenance.
- **Conceded:**
  - D1: DMS off for S1, using the stop-sparing watchdog.
  - D2: 12A IOC-at-cap as the default, with the edge computed using taker entries.
  - D3: REST-fetched closed bars, with a 90 s deadline and a skip-on-doubt rule.
  - D4: the R2 verdict gates M8, but must be delivered before M5 exits.
- **Held:** D5, a tiered unknown-code policy: cooling-off on the first occurrence, LOCKED on a repeat, the naked-position rule on protective paths.
- **Added:** metric definitions, the parameter-versioning protocol, the data pipeline, and the two-verdict definition of viability (execution-viable vs. trading-viable) with a pre-registered retirement rule.
