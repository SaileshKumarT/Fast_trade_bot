# Step 14 — Strategy: S1, indicators, orphan policy, exerciser

**Mission.** Write the pure decision logic exactly as `../00_research/S1_SPEC.md` specifies it:
- shared indicators;
- the S1 Donchian/ATR breakout with a 4h EMA regime filter and an ATR-percentile volatility gate, on BTCUSD and ETHUSD;
- the orphan policy for positions that have no strategy context;
- the scripted **exerciser** that proves the mechanics on a third symbol.

Strategies output **risk, not contracts** (`TargetRisk`). They never do I/O and never place orders.

**Where it sits.** Pure. The engine (15) calls `on_bar` with **final** closed bars from the resolver (06), and `on_position_event` with account changes. The output goes to the Sizer (10). Context snapshots are journaled through `JournalNote` commands.

## Why this is a separate part

- **Strategy is pure** (§18.4.2). It is the single owner of the *signal* risk. Sizing, permission and execution live elsewhere, so a bad trade has exactly one owner.
- **Same code everywhere.** Backtest (16), replay and live run this exact code. The independent research screen (00) cross-checks it trade-for-trade.
- **No placeholder strategy.** The Trader won D1 of the openings: a placeholder SMA on 1m bars would have driven the design the wrong way (QT-R b1, SD-R a2).

## Prerequisites

- `02_domain` and `06_market_data` green.
- **`S1_SPEC.md` frozen and hashed (R3).** This step must not start without it.
- Every spec rule has an id `S1-Rnn`.
- The tests are written **from the spec text, by someone other than the implementer**, before the code.

## What to build

Package `deltabot.strategy`.

### `indicators.py`

**Functions** (batch and incremental forms):

| Function | Returns | Notes |
|---|---|---|
| `donchian_high(bars, n)` / `donchian_low(bars, n)` | `Decimal` | tick-rounded |
| `atr(bars, n)` | `float` | |
| `ema(values, n)` | `float` | seed rule per spec |
| `percentile_rank(window, x)` | — | tie rule per spec |

**Comparison rules**
- Breakout comparisons (close vs level) are **Decimal on tick-rounded prices**.
- Only smoothing (ATR, EMA) uses float.
- A float is never compared with a Decimal level.
- Insufficient warm-up returns `None`. A `None` means no decision.

### `s1.py`

`S1(params, spec_hash, param_hash, inst_map)` implements the `Strategy` protocol.

**`warmup(history)`.** Needs 300 bars of 1h and 4h for each series.

**`on_bar(bar, ctx)`.** Runs only for final bars of the signal series named in the spec (traded or `MARK:`, per the overlap rule). Entry (long; short mirrors):
- 1h close > prior-N Donchian high (N per spec, baseline 48);
- 4h close > EMA(50) on the **last closed** 4h bar;
- ATR(14,1h)/price is between the 10th and 90th percentiles over 60 days.

**Entry output.** Emits a `TargetRisk` with:
- `direction`, `risk_fraction = 1` (spec);
- `stop_price = entry_ref − 2.5×ATR` for a long;
- `entry_price_cap = breakout level + 0.25×ATR` for a long, or `− 0.25×ATR` for a short (A9);
- `max_hold_until_ns` (10 days);
- `reason`, `spec_hash`, `param_hash`, `decision_bar_start_us`.

**Trailing (chandelier).**
- New stop = highest high since entry − 3×ATR.
- Emitted only when it is **tighter** (INV-3).
- Evaluated on bar close only.

**Exits** emit `direction = 0`:
- opposite Donchian of N/2;
- regime flip;
- max hold reached.

**Guards.**
- Funding guard (A7): no entry in the 10 min before `nfr` if the side pays.
- No entry decision on a dirty or flagged bar. Exits and trailing continue.
- A duplicate bar produces one decision only.

**`snapshot()` / `restore()`.** Carry:
- entry time;
- initial R;
- highest high or lowest low since entry;
- current stop.

On restart:
- the adopted exchange stop is a **floor**; the strategy only tightens from it;
- the trail continues from the restored extremes.

### `orphan.py`

`OrphanPolicy` applies to a position with no journaled context:
- keep the existing stop, or set one at 2×ATR;
- exit on the next opposite Donchian signal or after 24 h;
- block new entries on that symbol until flat.

### `exerciser.py` (A8)

`Exerciser(symbol, schedule, attended_hours)` with `strategy_id = "exerciser"`.

**Scripted cycle:**
1. entry with bracket;
2. stop confirmed;
3. one trail amend (tighter);
4. exit.

**Rules:**
- Runs on a timer, only within attended hours.
- **Refuses** any S1 symbol (default `SOLUSD`).
- 1 contract.
- May use 12B by config on its own symbol only.
- Its trades are flagged and excluded from all performance metrics.

### Paper mode

Strategies cannot tell paper from live. There is no flag visible to them.

## How to build

- **Pure Python.** No numpy or pandas (`test_no_numpy_pandas_import`).
- **Implement from the spec only.** Any ambiguity found means a spec version bump in 00. Never "resolve it in code".
- **Reference sections:**
  - §4.4 (tick rounding)
  - §7.1 (`time` is the bar open time)
  - §10.4 (funding, `nfr`)
  - §11.6 (`funding_rate` fields)
  - §15 (dirty bars around maintenance and auctions)
- **Pitfalls:**
  - **Look-ahead.** The 4h regime at 13:00 must use the bar 08:00–12:00.
  - **Equality.** A close exactly equal to the level follows the spec's tie rule.

## Interfaces exposed to later steps

- `S1`, `Exerciser` and `OrphanPolicy`, all implementing `deltabot.domain.Strategy`.
- The indicator functions, used by 06/13 only via the ATR for 2×ATR fallbacks, exposed as `atr_latest(history)`.

## What to test

**Write first [pre].** These are written **from `S1_SPEC.md`**, by someone other than the implementer, and must be red before `s1.py` exists:
- `test_spec_traceability`
- every `test_s1.py` test
- `test_indicators_equal_screen_1e_9_and_levels_exact`

Each spec rule id `S1-Rnn` is tagged on its test with `@pytest.mark.ref("S1_SPEC:S1-Rnn")`.

### `test_spec_traceability`

Fails if any `S1-Rnn` id has no test.

### `test_indicators.py`

- `test_donchian_decimal_exact_tick_rounded`
- `test_atr_matches_handworked_and_screen_1e_9`
- `test_ema_seed_rule_per_spec`
- `test_percentile_rank_ties_per_spec`
- property `test_incremental_equals_batch`
- `test_insufficient_warmup_returns_none`

### `test_s1.py`

**Entries:**
- `test_long_breakout_uptrend_vol_ok`
- `test_short_mirror`
- `test_no_entry_regime_against`
- `test_no_entry_vol_gate_fail`
- `test_close_equal_to_level_per_spec`

**Stop, cap and trail:**
- `test_stop_2_5_atr`
- `test_cap_breakout_plus_0_25_atr_long_minus_short`
- `test_chandelier_emits_only_tighter` [INV-3]

**Exits:**
- `test_donchian_exit_direction_0`
- `test_regime_flip_exit`
- `test_max_hold_exit`

**Guards:**
- `test_funding_guard_paying_side_10min`
- `test_no_decision_on_dirty_or_flagged_bar`
- `test_duplicate_bar_one_decision`

**Restart:**
- property `test_restore_snapshot_roundtrip`
- `test_restart_mid_trade_continues_trail_from_restored_extremes`

### `test_orphan.py`

- `test_keep_existing_stop_else_2atr`
- `test_exit_on_opposite_signal_or_24h`
- `test_blocks_new_entries_on_symbol`

### `test_exerciser.py`

- `test_cycle_entry_bracket_trail_exit`
- `test_only_in_attended_hours`
- `test_refuses_S1_symbol`
- `test_strategy_id_exerciser`

### `test_golden.py`

- `test_indicators_equal_screen_1e_9_and_levels_exact`
- `test_decisions_equal_screen_on_golden_bars`

Golden bars come from non-holdout data and are stored in `tests/golden/`.

### `test_purity.py`

- `test_no_numpy_pandas_import`
- `test_strategy_cannot_see_paper_flag`

## Definition of done / exit gate

- `test_spec_traceability` 100%.
- Golden tests green.
- Mutation ≥ 85% on `s1` and `indicators`.
- `restore` property at 10,000 examples.
- Coverage 100% line.
- Artifact `reports/gates/14_<UTC>.json`.

## Red flags

- Tests written after reading the code.
- A spec ambiguity resolved in code without a spec version bump.
- A float compared with a Decimal level.
- Any I/O, clock read or contract count in strategy code.
- A trailing stop that loosens.

## Out of scope

- S2 mean reversion: only after S1 clears M9.
- Funding carry and market making: rejected.
- Sizing, permission and order placement.

## References

- `../00_research/S1_SPEC.md` (authoritative)
- `../brainstorm/01_quant_trader_opening.md` §3 S1
- `../brainstorm/07_judge_final_plan.md` §3.4, §3.6 (A7–A9), §4 "14_strategy"
- `../brainstorm/08_tester_strategy.md` §2.15
- `../DELTA_DEMO_BOT_REFERENCE.md` §4.4, §7.1, §10.4, §11.6, §15
