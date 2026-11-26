# Step 02 — Domain: shared contracts and pure rules

**Mission.** Define the language every other part speaks, and every pure rule about contracts, fees, prices, sizes, payloads and errors:
- value types: `Instrument`, `Order`, `Fill`, `Bar`, `TargetRisk`, …;
- the closed `Event` and `Command` unions;
- the async **ports** that live and sim adapters implement;
- the error taxonomy that maps every exchange code to a category;
- contract math, GST-inclusive fees, rounding, client-side validation that is **stricter than the exchange**, order-payload building, the closed-bar rules, and the `Strategy` protocol.

**Where it sits.** Directly above `01_foundation`. Everything else depends on it. It has no I/O at all.

## Why this is a separate part

- **Without one owner of the shared types, every part re-invents `Order`, `Bar` and `Fill`** (SD-R c2). A µs-vs-ISO timestamp, a float or a string `size` then leaks in (§24.5: `v2/user_trades.s` is a string).
- **Backtest/live parity is impossible without shared contracts.**
- **The error taxonomy is pure.** The OMS and the safety layer must reason on categories without importing the REST client. That is why it lives here and not in `04_rest`.
- **The ports defined here are the sim/live parity mechanism** (J§5.6).
- **Debate outcome.**
  - The Trader originally had no such part (QT-O). He conceded after SD-R c2.
  - `TargetRisk` replaced the Developer's contract-count output (QT-R b7). Strategies output risk, and one Sizer (step 10) turns it into contracts.

## Prerequisites

- `01_foundation` is green: gate artifact `reports/gates/01_*.json` exists.
- `testkit/` core (clocks, builders) is built in parallel. Hypothesis strategies for this step live in `deltabot.testkit.strategies`.

## What to build

Package `deltabot.domain`. All types are `@dataclass(frozen=True, slots=True)`.

### `types.py`

**`Instrument`**
- Fields: `product_id: int`, `symbol: str`, `tick_size: Decimal`, `contract_value: Decimal`, `position_size_limit: int`, `maker_fee: Decimal`, `taker_fee: Decimal`, `state: str`, `trading_status: str`, `price_band: tuple[Decimal, Decimal] | None`, `settling_asset: str`.
- Fee fields hold the **GST-inclusive** rate: the raw commission rate × 1.18.
- Demo values (§22):
  - BTCUSD: id 84, tick 0.1, cv 0.001, size limit 5000.
  - ETHUSD: id 1699, tick 0.05, cv 0.01, size limit 4000.
  - Both: taker 0.0005, maker 0.0002 before GST.
- **Never hard-code these values.** Load them from `/v2/products`.

**Enums**
- `Side(StrEnum)` with `BUY = "buy"` and `SELL = "sell"`.
- `OrderState(StrEnum)` with `PENDING_NEW`, `SENT`, `OPEN`, `PARTIAL`, `PENDING_CANCEL`, `PENDING_AMEND`, `PENDING_TRIGGER`, `FILLED`, `CANCELLED`, `REJECTED`, `UNKNOWN`.

**Order intents and plans**
- `OrderIntent`: `symbol`, `side`, `size: int`, `kind: Literal["limit","market","stop_market","stop_limit"]`, `limit_price`, `stop_price`, `tif: Literal["gtc","ioc"]`, `post_only: bool`, `reduce_only: bool`, `bracket_sl: Decimal | None`, `tag: str`.
- `StopSpec`: `trigger: Literal["mark_price"]`, `stop_price: Decimal`, `size: int`.
- `TargetRisk`: `strategy_id: str`, `symbol: str`, `direction: Literal[-1,0,1]`, `risk_fraction: Decimal` (in [0,1]), `stop_price: Decimal | None`, `entry_price_cap: Decimal | None`, `max_hold_until_ns: int | None`, `decision_bar_start_us: int`, `reason: str`, `spec_hash: str`, `param_hash: str`.
  - Direction 0 means "be flat" (an exit).
  - The same direction with a new `stop_price` means "trail".
- `SizedPlan`: `target`, `delta_contracts: int`, `stop: StopSpec`, `entry_cap`, `audit_size_at_reference_equity: int`.
- `Skip`: `reason: str`. Reasons are enumerated: `size_zero`, `cost_hurdle`, `band`, `liq_buffer`, `gross_cap`, `symbol_cap`, `correlated_cap`, `one_position`, `orphan`, `balance`, `funding_guard`.

**Exchange objects**
- `Order`, which includes `cid`, `order_id`, `state`, `size`, `unfilled_size`, `avg_fill_price`, `stop_price`, `reduce_only`, `bracket_order`.
- `Fill`: `fill_id`, `order_id`, `cid`, `symbol`, `side`, `size: int`, `price: Decimal`, `role`, `position_after: int | None`, `ts_us`, `reason`.
- `Position`: signed `size` and `entry_price`.
- `Quote`, `WalletBalance`.

**Bars**
- `Bar`: `series: str` (e.g. `BTCUSD`, `MARK:BTCUSD`), `start_us: int`, `res_s: int`, `o`, `h`, `l`, `c`, `v: Decimal | None`, `final: bool`, `dirty: bool`, `continuous: bool`, `source: Literal["rest","ws"]`.

### `events.py`

The closed union `Event`. Every member carries `recv_ns: int`, plus `exch_ts_us: int | None` where the exchange supplies it.

| Group | Members |
|---|---|
| Market | `QuoteUpdate`, `MarkUpdate`, `IndexUpdate`, `FundingUpdate`, `CandleTick`, `BarRolled`, `ClosedBarFetched`, `BarClosed`, `BarSkipped(reason)`, `SystemStatusEvent`, `ProductStatusEvent` |
| Account | `OrderUpdate`, `FillEvent`, `PositionUpdate`, `MarginUpdate`, `AccountSnapshot`, `SequenceGap` |
| Execution results | `OrderAck`, `OrderRejected(code, category, context)`, `OrderUnknown`, `CidResolved`, `CancelAck`, `AmendAck` |
| Reconcile and cashflow | `ReconcileResult`, `ExternalCashflow(amount, source)` (U-Q1) |
| Runtime and control | `ConnectionState(feed, state)`, `HealthSample(kind, value)`, `Tick(now_ns)`, `OperatorCommand(kind, payload)`, `ShutdownRequested` |

### `commands.py`

The closed union `Command`:
- `PlaceOrder(cid, intent)`
- `AmendOrder(order_id, cid, size, new_stop_price | new_limit_price)`
- `CancelOrder(product_id, order_id | cid)`
- `CancelAll(product_id, limit, stop, reduce_only)`
- `ResolveByCid(cid)`
- `FetchClosedBar(series, start_us, res_s)`
- `RequestReconcile(reason)`
- `SetLeverage(product_id, leverage)`
- `JournalNote(kind, payload)`, for decisions, skips, strategy context and invariant violations
- `RaiseAlert(level, msg)`
- `KillTrigger(state, reason)`

### `ports.py` (async Protocols)

- **`RestPort`:**
  - `products`, `candles`, `balances`, `wallet_transactions`, `positions(product_id)`, `open_orders(product_ids)`
  - `order_by_cid`, `order_by_id`, `orders_history`, `fills`
  - `place`, `amend`, `cancel`, `cancel_all`, `set_leverage`, `get_leverage`
  - `heartbeat_create`, `heartbeat_ack`, `close_all`, `rate_quota`, `measure_skew`
  - `trading_preferences` and `set_margin_mode(mode, user_id)` (ruling C4)
  - There is deliberately **no** `change_margin`: v1 never adds margin (ruling C3).
  - `HealthSample` kinds include `margin_mode` and `liq_buffer`.
- **`PublicStreamPort`** and **`PrivateStreamPort`:** `async def events(self) -> AsyncIterator[Event]` plus `ConnectionState`.
- **`JournalPort`:** `append(rec) -> int` and `async append_durable(rec) -> int`.

Live implementations are steps 03, 04 and 05. Sim implementation is `12_sim`.

### `errors.py`

- `ErrorCategory`: `FATAL_CONFIG`, `CLOCK`, `RATE_LIMIT`, `TRANSIENT`, `MAINTENANCE`, `UNKNOWN_OUTCOME`, `FIXABLE`, `RISK`, `LIQUIDITY`, `ALREADY_DONE`, `MARKET_MODE`, `SCHEMA`, `UNEXPECTED`.
- `classify(code: str, http: int) -> ErrorCategory` covers **every code** in §12.2, §12.3, §12.4, §12.5 and §24.6.
  - `FATAL_CONFIG`: `invalid_api_key`, `Signature Mismatch`, `UnauthorizedApiAccess`, `ip_not_whitelisted_for_api_key`, `unauthorized`, HTTP 403 HTML.
  - `CLOCK`: `expired_signature`, `SignatureExpired`.
  - `RATE_LIMIT`: 429. `TRANSIENT`: 5xx. `MAINTENANCE`: 503.
  - `ALREADY_DONE`: `open_order_not_found`, `order_already_filled`, `no_position_for_reduce_only`, `no_position_left_for_reduce_only`, `close_order_position_unavailable`, `no_open_position`.
  - `RISK`: `insufficient_margin`, `insufficient_commission`, `risk_limits_breached`, `account_risk_limits_breached`, `immediate_liquidation`, `position_under_liquidation`, `liquidation_risk_limits_breached`.
  - `LIQUIDITY`: `order_size_exceed_available`, `order_size_not_available_in_orderbook`, `no_liquidity_for_market_order`, `unsupported`.
  - `MARKET_MODE`: `trading_blocked`, `reduce_only_orders_allowed`, `only_reduce_only_orders_allowed`, `self_matching_disrupted_post_only`.
  - `FIXABLE`: `immediate_execution_post_only`, `immediate_execution_stop_order`, `out_of_bankruptcy`, `less_than_order_min_size`, `order_max_size_exceeded`, `leverage_limit_exceeded`, `max_leverage_exceeded`, `bracket_order_exists`, `bracket_order_position_exists`, `duplicate_client_order_id`, `negative_order_size`, `max_orders_count_exceeded`.
  - `same_margin_mode` is classified `ALREADY_DONE`: it means "confirmed isolated" (ruling C4).
  - `SCHEMA`: `bad_schema`, `invalid_contract`.
  - `UNEXPECTED`: everything else.
  - If a code above appears in more than one list, the more conservative class wins. Document every choice in `ERROR_CODES.md`, which is **generated** from `classify` and never hand-edited.
- `load_operator_codes(path) -> Mapping[str, ErrorCategory]` (A11). It may **only** reclassify codes that `classify` returns as `UNEXPECTED`. It never downgrades a fatal code.
- Exceptions: `DeltaError(code, http, category, context, raw)` and its subclasses `FatalConfig`, `ClockSkew`, `RateLimited(reset_ms)`, `Transient`, `MaintenanceError`, `UnknownOutcome`, `Rejected`.

### `contracts.py` (§4.4)

- `notional(size, cv, price)`
- `pnl(side, size, cv, entry, exit)`
- `per_contract_risk(entry, stop, cv) -> Decimal`
- `contracts_for_risk(risk_usd, per_contract_risk) -> int` uses **floor** and returns 0 rather than rounding up.
- `round_price(p, tick, side, passive: bool) -> Decimal` (§20.2):
  - a passive buy rounds down and a passive sell rounds up;
  - an aggressive price never moves beyond the cap.

### `fees.py` (§10.3, §10.4)

- `fee(notional, role, inst) -> Decimal` is GST-inclusive. Effective taker is 0.059% and maker about 0.0236%.
- `round_trip_cost(...)`
- `funding_payment(position_size, cv, mark, rate_pct) -> Decimal`. A positive rate means longs pay. Demo shows `0.01`, i.e. 0.01% per 8 h.

### `validation.py` (§8.3, §24.5, stricter than the exchange)

`validate_intent(i, inst, mark, cfg) -> list[str]` rejects:
- a price ≤ 0 (the exchange stores `"0"` as `0.1`!);
- an off-tick price (the exchange silently truncates);
- an intent that names both a symbol and a product id (the id silently wins);
- a price on a market order (the exchange executes it as market);
- a limit beyond ±5% of mark (the exchange accepted 3× mark; demo price band is 100%);
- a stop beyond ±15%;
- a stop on the wrong side of mark (the exchange answers `immediate_execution_stop_order`);
- size not an int ≥ 1, or size above `position_size_limit`;
- tif not in {gtc, ioc} (no `fok`);
- `post_only` on anything other than a gtc limit;
- an exit without `reduce_only`;
- a cid longer than 32 chars.

`validate_stop_amend(old_stop: Decimal, new_stop: Decimal, position_side: Side) -> list[str]` (A3, INV-3):
- For a long, new ≥ old. For a short, new ≤ old.
- An equal level is a no-op, not a violation.

### `payload.py`

`to_order_payload(i, inst, cid) -> dict`:
- `product_id` only, never `product_symbol` as well;
- prices as strings rounded to tick; `size` as an int;
- no `limit_price` on market orders;
- bracket SL as `bracket_stop_loss_price` with `bracket_stop_trigger_method: "mark_price"`;
- **no take-profit fields**;
- stops: `stop_order_type: "stop_loss_order"`, `stop_trigger_method: "mark_price"`, `reduce_only: true`;
- trailing sign rule: `trail_amount` is negative for sell stops (§8.2). It is not used by S1.
- The result is serialised only through `json_dumps_compact`.

### `bars.py` (J§3.3 as pure functions)

- A new `cst` finalises the previous bar (§11.6).
- `is_final_rest_bar(fetched_rows, bar_start, res, fetched_at_ns, ws_bar)`:
  - final if the next bar is present;
  - or if fetched at ≥ close + 5 s and the OHLC equals the WS bar exactly.
- `ws_fallback_allowed(bar)` requires `continuous and not dirty`.
- `dirty_if(maintenance_overlap, gap_s > 60)`.

### `strategy_api.py`

```python
class StrategyContext(Protocol):  # read-only views
    def position(self, symbol) -> Position: ...
    def history(self, series, res) -> Sequence[Bar]: ...
    def funding(self, symbol) -> tuple[Decimal, int]: ...

class Strategy(Protocol):
    strategy_id: str
    def warmup(self, history: Mapping[str, Sequence[Bar]]) -> None: ...
    def on_bar(self, bar: Bar, ctx: StrategyContext) -> Sequence[TargetRisk]: ...
    def on_position_event(self, ev: Event, ctx: StrategyContext) -> Sequence[TargetRisk]: ...
    def snapshot(self) -> dict: ...
    def restore(self, ctx: dict) -> None: ...
```

## How to build

- **Libraries.** Stdlib only (`dataclasses`, `decimal`, `enum`, `typing`). Hypothesis for the tests.
- **Purity.** No `time`, `asyncio` (except in the Protocol type hints in `ports.py`, guarded by `TYPE_CHECKING`), `httpx`, `sqlite3` or `random`.
- **Reference sections:**
  - §4: data conventions
  - §5.4 and §6.1: both error shapes
  - §8.1–§8.3: order fields and validation
  - §9: order states
  - §10.3 and §10.4: fees and funding
  - §11.6: `cst`
  - §12: errors
  - §20.2: rounding
  - §24.5 and §24.6: dangerous inputs and new codes
- **Pitfalls:**
  - GST is applied **once**.
  - `Decimal` comparison with floats is forbidden.
  - The `Event`/`Command` unions must be closed. Use `match` + `assert_never` in tests.

## Interfaces exposed to later steps

Everything above is frozen at the gate. Changing any public name or field afterwards needs a judge-approved interface change, plus updates to every dependent step's `CLAUDE.md`.

The Trader signs off `TargetRisk`, the bar rules and `validate_stop_amend` as **test tables** in `tests/SIGNOFF.md`.

## What to test

This is the most tests-first step in the project. Write every test in `test_contracts`, `test_fees`, `test_validation` and `test_payload`, plus `test_classify_every_documented_code`, **before** the implementation.

### `test_fees.py`

- `test_fee_reproduces_exchange_commission_0_03577878_on_60_642`: exact to 8 dp. The oracle is §10.3, not the formula.
- `test_gst_factor_1_18_applied_once`
- `test_maker_vs_taker`
- `test_round_trip_cost`
- `test_funding_payment_sign`
- `test_funding_zero_rate`

### `test_contracts.py`

- property `test_contracts_for_risk_never_exceeds_budget` [INV-8]
- property `test_contracts_for_risk_returns_0_not_1_when_budget_below_one_contract` [INV-8]
- `test_per_contract_risk_includes_cv`
- `test_pnl_long_short_sign`
- property `test_round_price_never_more_aggressive_than_intended`
- `test_round_price_matches_exchange_truncation_54586_87` [ref §24.5:off_tick_truncated]
- property `test_round_price_result_on_tick`

### `test_validation.py`

- Price:
  - `test_rejects_price_zero` [ref §24.5:limit_price_0]
  - `test_rejects_negative_price`
  - `test_rejects_off_tick`
  - `test_rejects_symbol_and_product_id` [ref §24.5:id_wins]
  - `test_rejects_price_on_market_order` [ref §24.5:market_with_price]
- Bands:
  - `test_rejects_limit_beyond_5pct_of_mark` [ref §24.5:3x_mark]
  - `test_rejects_stop_beyond_15pct`
  - `test_rejects_stop_wrong_side_of_mark` [ref §24.6:immediate_execution_stop_order]
- Size:
  - `test_rejects_size_0`
  - `test_rejects_size_1_5`
  - `test_rejects_size_above_position_size_limit`
- Order flags:
  - `test_rejects_tif_fok`
  - `test_rejects_post_only_on_ioc`
  - `test_rejects_exit_without_reduce_only`
  - `test_rejects_cid_33_chars`
- Over-rejection guard:
  - property `test_validate_accepts_every_generated_valid_intent`

### `test_stop_amend.py`

- `test_long_tighten_ok`
- `test_long_loosen_rejected`
- `test_short_tighten_ok`
- `test_short_loosen_rejected`
- `test_equal_level_is_noop_not_violation`
- property `test_tighten_only` [INV-3]

### `test_payload.py`

- Properties [INV-9, INV-10]:
  - `test_never_both_id_and_symbol`
  - `test_no_price_on_market`
  - `test_prices_are_strings_on_tick`
  - `test_size_is_int`
  - `test_payload_json_contains_no_float_token`
- Examples:
  - `test_bracket_trigger_method_mark_price`
  - `test_trailing_sign_rule`
  - `test_no_take_profit_fields_emitted`

### `test_errors.py`

- `test_classify_every_documented_code` (none may be `UNEXPECTED`)
- `test_fatal_config_set`
- `test_expired_signature_is_clock`
- `test_429_rate_limit`
- `test_5xx_transient`
- `test_503_maintenance`
- `test_already_done_set`
- `test_same_margin_mode_is_already_done` (ruling C4)
- `test_command_union_has_no_add_margin` (ruling C3: v1 never adds margin)
- `test_unknown_code_is_unexpected`
- `test_operator_codes_file_can_classify_unexpected_only`
- `test_error_codes_md_in_sync_with_classify`

### `test_bars.py`

- `test_new_cst_finalises_previous`
- `test_final_if_next_bar_present`
- `test_final_if_fetched_after_close_plus_5s_and_ohlc_equal`
- `test_not_final_if_ohlc_differs`
- `test_ws_bar_fallback_only_if_continuous`
- `test_dirty_if_overlaps_maintenance_or_gap_gt_60s`
- `test_forming_bar_boundary_exact_microsecond`

### `test_types_events.py`

- `test_all_types_frozen_and_slotted`
- `test_event_union_closed`
- `test_every_event_has_recv_ns`
- `test_command_union_closed`
- `test_strategy_protocol_conformance_with_dummy`

### How to write the tests

- Use hypothesis strategies from `testkit.strategies`:
  - `instruments()`, with ticks 0.1 / 0.05 / 0.01 and cv 0.001 BTC / 0.01 ETH
  - `prices(inst)`
  - `intents(inst, mark)`
  - `amend_sequences(side)`
- Oracles are written as **inequalities**, never as a re-implementation of the production formula.
- Markers: `unit`, `property`, `contract`. Tag each test with `ref("§…")` and `inv("INV-n")`.

## Definition of done / exit gate

- Every property passes ≥ 10,000 examples (profile `gate`, `derandomize=True`) with 0 failures and no suppressed health checks.
- The fee test is exact to 8 dp.
- 0 `UNEXPECTED` codes among the documented codes.
- Coverage: 100% line, ≥ 95% branch.
- Mutation score ≥ 90% on `contracts`, `fees`, `validation`, `payload` and `errors.classify`.
- `tests/SIGNOFF.md` carries the Trader's signature on the three tables.
- Gate artifact: `reports/gates/02_<UTC>.json`.
- This unblocks 03, 04, 05, 06, 07, 12 and the testkit strategies.

## Red flags

- `assume()` discards more than 20% of examples.
- Hypothesis health checks are suppressed.
- A property computes its expected value with `contracts_for_risk` itself.
- `ERROR_CODES.md` is hand-edited.
- A new code is added to `classify` without a `ref` test.
- Any float annotation appears on money.

## Out of scope

- I/O of any kind.
- Sizing policy: the risk budget and caps belong to step 10. Step 02 provides only the floor math.
- Strategy logic.

## References

- `../brainstorm/07_judge_final_plan.md`: §2, §3.6 (A3), §4 "02_domain"
- `../brainstorm/08_tester_strategy.md`: §1.4, §2.3
- `../brainstorm/10_judge_addendum.md`: §3.1 (ExternalCashflow)
- `../brainstorm/03_quant_trader_rebuttal.md`: b7
- `../brainstorm/04_software_dev_rebuttal.md`: c2
- `../DELTA_DEMO_BOT_REFERENCE.md`: §4, §5.4, §6.1, §8, §9, §10.3, §10.4, §11.6, §12, §20.2, §22, §24.5, §24.6
