# S1 hypothesis (pre-registered; committed before trial 1)

Written 2026-11-27, after R1 (datasets, QA, overlap, holdout sealed) and **before any strategy run, any trial,
or any look at strategy returns** on any data. Nothing below may be changed after trial 1; a change makes a new
hypothesis, a new spec hash, and every earlier trial still counts in N.

## H1 (the claim under test)

On Delta Exchange India BTCUSD and ETHUSD perpetuals, a 1h Donchian breakout taken only in the direction of the
4h EMA(50) regime and only when ATR(14,1h)/price sits between the 10th and 90th percentile of its trailing
60-day distribution (S1, `S1_SPEC.md`) has **positive expectancy per trade after taker costs and pessimistic
fills**, out of sample.

**H0:** the expected net R per trade is <= 0.

## Data (fixed by R1)

- Production public candles, `MARK:BTCUSD` / `MARK:ETHUSD` 1h and 4h for signals **and** fills (R1 overlap:
  traded-price demo/prod correlation 0.12 / 0.003, so U-Q4 prescribes `MARK:`; the prod traded book also has
  849 zero-volume 1h bars and 511 bars > 1% from index on BTCUSD).
- Production `FUNDING:` 1h series for funding costs (paying side only).
- In-sample: first available bar (2023-12-18 BTC, 2024-02-05 ETH) to 2026-05-25 23:00 UTC.
- Holdout: bars opening >= 2026-05-26 00:00 UTC, sealed (`manifests/holdout_seal.json`). Opened at most once,
  only with the frozen spec hash, only after the walk-forward verdict is written.

## Primary test (one test, decided now)

- Walk-forward: rolling 12-month train / 3-month test windows anchored on calendar quarters, test windows
  non-overlapping, first test quarter 2025-01-01, last test window clipped at the holdout cutoff.
- Grid (2 params x 3 values = **9 variants**, all counted in N):
  - Donchian lookback N in {24, **48**, 96} (exit lookback N/2),
  - chandelier trail multiplier k in {2.5, **3.0**, 3.5}.
  - Everything else fixed at the spec baseline (stop 2.5 ATR, cap 0.25 ATR, max hold 10 days).
- Selection in each train window: the variant with the highest pooled (BTC+ETH) mean net R over train trades
  that closed before the train end, among variants with >= 20 train trades; ties go to the baseline-nearest.
  The same params are used for both symbols.
- Statistic: pooled OOS trades (both symbols, all test windows), net R = net PnL / initial risk.
  **Reject H0 iff mean net R > 0 with t >= 2.0 on >= 100 OOS trades.**
- Costs: taker 0.059% per side, 2 bp slippage per fill, gap stops at the open -/+ 0.1%, funding on the paying
  side only (received funding never credited), integer contracts (floor), demo contract specs.

## Secondary (reported, not used to reject H0)

OOS Sharpe >= 0.5 and >= 50% of IS Sharpe; max drawdown <= 20% at 0.75% risk; >= 70% of grid neighbours with
OOS mean R > 0; PBO (CSCV, 16 partitions) <= 0.5; OOS > 0 in >= 60% of quarters; expectancy > 0 at 1.5x costs;
same sign for BTC and ETH; Deflated Sharpe probability with N = all trials in `trials.jsonl`; shuffled-time
block-bootstrap p-value.

## Admissibility (G18), checked before any verdict

Pipeline false-positive rate <= 5% (+-3%) on 200 zero-drift random walks; power >= 80% on 200 planted-edge
series. If either fails, the verdict is "inadmissible".

## Expected outcome and stopping rule

- Prior: weak. Breakout/trend edges on BTC/ETH at 1h are widely published and are thin after 12 bp round-trip
  taker costs; "fail" or "insufficient data" are the likely honest outcomes and are acceptable.
- In-sample history is about 2.4 years (< the ~3 years of J§1.4). If OOS trades < 100, the verdict is
  "insufficient data", not "no edge".
- No grid extension, no new filters and no re-runs with different costs after seeing OOS results. Any further
  idea is a new hypothesis file and its trials add to N.
