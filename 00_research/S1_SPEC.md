# S1 specification

- **Version:** 1.0.0 (frozen at R3)
- **Content hash:** SHA-256 of this file with LF line endings, recorded in `reports/R3.json` (`spec_hash`).
  Any edit makes a new version and a new hash; trials and the holdout are bound to the hash.
- **Reference implementations:** `deltabot.research.screen` (vectorised, independent) and `deltabot.strategy`
  (14, event-driven). They must not share signal code. `14_strategy` tests trace to the rule ids below.
- **Pre-registration:** `HYPOTHESIS.md`. **Evidence:** `reports/R2_*.md`.

Notation: bar times are bar **open** times (Unix s, UTC). A 1h bar opening at `t` closes at `t + 3600`;
a 4h bar opening at `b` closes at `b + 14400`. `side` = +1 long, -1 short. "Short mirrors" means swap
highs/lows, `>`/`<`, `+`/`-`.

## 1. Instruments and bar sources

- **S1-R01 Instruments.** BTCUSD and ETHUSD perpetuals. Contract specs (demo, §22): BTCUSD contract value
  0.001 BTC, tick 0.1; ETHUSD contract value 0.01 ETH, tick 0.05. The same parameters are used for both.
- **S1-R02 Bar source of every input.** Chosen by the R1 overlap rule (U-Q4): the traded series failed
  (demo/prod 1h-return correlation 0.12 BTC, 0.003 ETH), so **every signal input uses `MARK:<SYM>` bars**:
  - 1h `MARK:<SYM>` bars: Donchian levels, ATR(14), volatility gate, exits, trail, stop trigger;
  - 4h `MARK:<SYM>` bars: EMA(50) regime;
  - `FUNDING:<SYM>` 1h series: funding guard and (research) funding cost.
  Research also uses MARK bars as the fill reference (entry/exit open). Live fills come from the exchange.
- **S1-R03 Decision timing.** Decisions are made only at a 1h bar **close**, on closed bars only (never on a
  forming bar). A 4h bar is usable only once it has closed: at decision time `d` the regime uses the latest 4h
  bar with `b + 14400 <= d` (at 13:00 that is the 08:00-12:00 bar, not 12:00-16:00).

## 2. Indicators

- **S1-R10 Donchian.** `upper_N(t)` = highest high of the **prior** N closed 1h bars (the bar being decided on
  is excluded); `lower_N(t)` = lowest low of the prior N bars. Baseline N = 48; grid {24, 48, 96}.
- **S1-R11 Regime (EMA seeding rule).** EMA(50) of 4h closes, **seeded with the simple mean of the first 50
  closes** (value defined from the 50th bar), then `ema = a*close + (1-a)*ema`, `a = 2/51`.
  `regime = sign(close_4h - ema_4h)`: +1 long-only, -1 short-only, 0 (exact tie, warm-up or flagged 4h bar)
  allows no entry.
- **S1-R12 ATR.** ATR(14) on 1h bars, Wilder: `TR = max(H-L, |H-prevC|, |L-prevC|)` (first bar `H-L`);
  seeded with the mean of the first 14 TRs, then `atr = (13*atr + TR)/14`. Floats are allowed here.
- **S1-R13 Volatility gate (percentile tie rule).** `x(t) = ATR(t)/close(t)`. `p10`, `p90` are the 10th and 90th
  percentiles (linear interpolation between order statistics) of `x` over the **previous 1440** 1h bars
  (60 days; the current bar excluded). Entry allowed iff `p10 <= x(t) <= p90` (**inclusive**: a value equal to
  a percentile passes).
- **S1-R14 Tick-rounded comparisons.** Every price comparison (close vs Donchian level, exits) is made on
  integer tick counts: `round_half_even(price / tick)`. (Live: Decimal `quantize(tick, ROUND_HALF_EVEN)`.)
- **S1-R15 Tie rule.** A breakout needs `close > level` strictly in ticks. `close == level` is **not** a
  breakout (no entry). Likewise an exit needs `close < exit level` strictly (long).
- **S1-R16 Warm-up.** No decision until ATR(14), `upper_N`/`lower_N`, the 1440-bar percentile window and the 4h
  EMA(50) all exist: at least 1441 1h bars plus 50 closed 4h bars (about 61 days of history).

## 3. Entry (long; short mirrors)

- **S1-R17 Entry conditions at the close of 1h bar t.** Flat on the symbol, and all of:
  1. `close(t) > upper_N(t)` (S1-R10, R14, R15);
  2. `regime = +1` (S1-R11, R03);
  3. volatility gate passes (S1-R13);
  4. bar t is clean (S1-R26), funding guard passes (S1-R35), cost hurdle passes (S1-R40), size >= 1 (S1-R36).

## 4. Stops and exits

- **S1-R20 Initial stop.** `stop0 = entry_fill - 2.5 * ATR(t)` (short: `+`), ATR of the decision bar. It is
  an exchange-side, reduce-only stop **triggered on mark price**.
- **S1-R21 Chandelier trail.** At each 1h close while in the position: `HH` = highest high since entry
  (including the entry bar); `trail = HH - k * ATR(close bar)`, k = 3.0 baseline (grid {2.5, 3.0, 3.5});
  `stop = max(stop, trail)`: it ratchets **tighter only**, and is updated **on bar close only**
  (never intrabar). The new stop is effective from the next bar.
- **S1-R22 Opposite Donchian exit.** Long exits when `close < lower_{N/2}` (prior N/2 bars, strict, ticks).
- **S1-R23 Regime flip exit.** Long exits when the regime (S1-R11, R03) becomes -1.
- **S1-R24 Max hold.** Exit once `bar close time - entry time >= 10 days`.
- **S1-R25 No take-profit leg.** There is no take-profit order.
- **S1-R26 Dirty/flagged bar rule.** A 1h bar flagged by QA (gap before it, duplicate timestamp, OHLC
  violation, NaN, 8-sigma jump, index divergence) or whose regime 4h bar is flagged gives **no entry decision**.
  On a flagged bar the trail and the signal exits (R21-R23) are **not updated**: they keep the last clean
  information. The exchange-side stop stays active; the max-hold exit (R24) still applies.
- **S1-R27 Exit ordering inside a bar.** The stop is checked first against the bar's range (mark high/low). A
  signal exit (R22-R24) decided at a close is executed at the next bar open; if that open is already beyond
  the stop, it is treated as a gap stop (R33).

## 5. Execution and fill rule (G9; also the backtest fill rule of `SimExchange fill_mode="backtest_bar"`)

- **S1-R30 Fill rule.** Decision at bar close; entry fill = **next bar open + 2 bp** in the trade direction.
- **S1-R31 `entry_price_cap`.** `cap = breakout level + 0.25 * ATR(t)` (short: `level - 0.25*ATR`). If the
  next bar open is beyond the cap (long: `open > cap`), the entry is a **miss** (no position, no retry).
- **S1-R32 Order type.** Entries are taker: IOC limit at the cap (ruling D2), with the stop attached.
- **S1-R33 Stop fills.** Non-gap stop: fill at the stop -/+ 2 bp slippage. Gap stop (the bar opens beyond the
  stop): fill at the **worse of stop and bar open, plus 0.1%** (i.e. open -/+ 0.1%).
- **S1-R34 Position count.** At most one position per symbol. Entries are decided only when flat at the bar
  close; there is no same-bar reversal.
- **S1-R35 Funding guard.** No entry in the **10 minutes before the next funding time (`nfr`)** if this side
  pays at the current rate (long pays when the rate > 0, short pays when < 0). The rate used is the latest one
  whose timestamp is <= the decision time.
- **S1-R36 Sizing.** Risk 0.75% of equity per trade; `contracts = floor(risk_usd / (2.5*ATR * contract_value))`
  (integer, floor, never rounded up). Size 0: skip the entry.

## 6. Costs and cost hurdle

- **S1-R40 Cost hurdle.** Assumes a **taker entry and a taker stop exit**:
  `cost_R = (2*0.059% + 2*0.02%) * price / (2.5*ATR)`. Skip the entry if `cost_R > 0.5`.
- **S1-R41 Fee.** Taker 0.059% per side (0.05% + 18% GST, §10.3) on notional; maker rebates are never credited.
- **S1-R42 Slippage.** 2 bp per taker fill.
- **S1-R43 Gap stops.** As S1-R33.
- **S1-R44 Funding.** At each 8h settlement T with `entry_time < T <= exit_time`, the paying side pays
  `|rate|% * contracts * contract_value * price`, rate = latest FUNDING value with timestamp <= T. Received
  funding is never credited. Research uses production funding history; M8 parity uses demo funding.
- **S1-R45 Contracts.** Integer contracts, floor rounding, demo contract specs (S1-R01).
- **S1-R46 PnL.** `gross = side * contracts * cv * (exit - entry)`; `net = gross - fees - funding`;
  `R = net / (contracts * cv * 2.5 * ATR(t))`.

## 7. Orphan policy

- **S1-R50 Orphan position** (a position the bot did not open, or whose state it lost): keep the existing
  exchange stop if one exists, otherwise place a reduce-only mark-triggered stop at **2 x ATR(14,1h)** from
  the current mark. Exit on the next opposite Donchian signal (S1-R22) or after **24 h**, whichever is first.
  **Block new entries on that symbol** until it is flat.

## 8. Parameters

- **S1-R60 Baseline.** N = 48, k_trail = 3.0, stop 2.5 ATR, cap 0.25 ATR, ATR 14, EMA 50 (4h), percentile
  window 1440 x 1h, gate [p10, p90], max hold 10 days, funding guard 600 s, risk 0.75%, cost hurdle 0.5 R.
- **S1-R61 Grid (walk-forward only).** N in {24, 48, 96} x k_trail in {2.5, 3.0, 3.5}; 9 variants, all
  counted as trials. The live parameter set is the one named in `reports/R2_verdict.md` (by param hash);
  until that verdict exists the baseline applies.
