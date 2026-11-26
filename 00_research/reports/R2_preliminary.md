# R2 (preliminary): S1 walk-forward on in-sample production history

**Preliminary verdict: FAIL (no demonstrated edge).** On 151 pooled out-of-sample trades, the mean net R is
+0.005 with t = 0.04 (one-sided p = 0.48). The Deflated Sharpe probability is 0.24 with N = 9 trials.
**This is not the final `R2_verdict.md`.** That file needs three things first:
- the shared 02/08 fee, contract and metric definitions;
- 16 parity;
- the single opening of the holdout, which is still **sealed and unread**.

The pipeline is **admissible** (G18), so this is a "fail", not an "inadmissible" result.

## Provenance

| Item | Value |
|---|---|
| Spec | `S1_SPEC.md` v1.0.0, hash `4a05a04724c942e3757a32c5618cbec2a31eb16633696a85565b8c357b6c0237` (R3) |
| Hypothesis | `HYPOTHESIS.md` (committed before trial 1) |
| Dataset hash | `9084553c2221a364c7d9cc4669a3b8f06c7e958bd8fe362d6b85aafab88a6004` (prod `MARK:` 1h/4h + `FUNDING:` 1h, BTC/ETH, in-sample; each file re-hashed against its manifest) |
| Data | Production public candles, 2023-12-18 (BTC) / 2024-02-05 (ETH) to 2026-05-25 23:00 UTC |
| Trials | `trials.jsonl`: 18 `started` rows (9 variants at 1.0x costs and 9 at 1.5x), **N = 9** distinct (spec, param, dataset) triples, 0 orphans |
| Holdout | Bars from 2026-05-26 sealed (`manifests/holdout_seal.json`), hash verified, not opened |
| Machine-readable | `reports/R2_preliminary.json`, OOS trades in `reports/R2_oos_trades.csv` |

## Walk-forward

- **Windows:** 12-month train / 3-month test, anchored on quarters. There are six test windows, from 2025-01-01 to 2026-05-26 (the last one is clipped at the holdout cutoff).
- **Grid:** N {24, 48, 96} × trail k {2.5, 3.0, 3.5}.
- **Selection per window:**

| Test window | Selected (N, k) | OOS mean R |
|---|---|---|
| 2025-01-01 | (48, 3.0) | +0.484 |
| 2025-04-01 | (48, 3.0) | +0.223 |
| 2025-07-01 | (96, 3.0) | −0.078 |
| 2025-10-01 | (96, 3.0) | +0.039 |
| 2026-01-01 | (96, 3.0) | −0.473 |
| 2026-04-01 | (24, 3.0) | −0.397 |

## Criteria (Verdict B, after taker costs and pessimistic fills)

| Criterion | Result | Status |
|---|---|---|
| OOS expectancy > 0, t >= 2.0, >= 100 trades | +0.0045 R, t = 0.04, n = 151 | FAIL |
| OOS Sharpe >= 0.5 | 0.03 | FAIL |
| OOS Sharpe >= 50% of IS Sharpe | 0.03 / 0.61 = 5% | FAIL |
| Max drawdown <= 20% at 0.75% risk | 17.1% | pass |
| >= 70% of grid neighbours OOS > 0 (around modal (96, 3.0)) | 1 of 3 | FAIL |
| Holdout expectancy > 0 | not run (sealed) | — |
| SHOULD: PBO <= 0.5 | 0.504 | fail (borderline) |
| SHOULD: OOS > 0 in >= 60% of quarters | 50% | fail |
| SHOULD: expectancy > 0 at 1.5x costs | −0.039 R (t −0.35) | fail |
| SHOULD: same sign BTC and ETH | BTC −0.057 R (n 75), ETH +0.065 R (n 76) | fail |

Other statistics:
- Bootstrap 90% CI of the OOS mean R: [−0.172, +0.196].
- DSR: SR per trade 0.003 vs SR0 0.062, skew 2.7, kurtosis 12.8.
- Holm- and Bonferroni-adjusted p-values for all 9 variants are 1.0 or close to it (in the JSON).
- The OOS mean R of every variant lies between −0.10 and +0.07, and no |t| exceeds 0.9.

## Pipeline validation (G18) and shuffled time

- **False-positive rate:** 0 of 200 zero-drift paths reached t >= 2 (0.0%; mean t −1.82, so costs dominate). The paths are vol- and length-matched GBM, and each one runs the full walk-forward with selection.
- **Power:** 177 of 200 planted-edge paths were detected (88.5%; mean t 3.08 at n ≈ 218).
- **Shuffled-time block bootstrap:** 200 runs, 24–168 h blocks, modal params (96, 3.0) on all in-sample data. The shuffled mean R is −0.033 (median −0.032), so the distribution is centred at or below 0 after costs. The real mean R is −0.028, which gives **p = 0.48**: the real series is indistinguishable from shuffled time.

## Observations (not acted on; HYPOTHESIS.md forbids post-hoc tuning)

1. **`entry_price_cap` rejects most entries.** Under the modal params, 513 of 709 entry signals (72%) were misses: the next open was beyond the breakout level + 0.25 ATR. The bar that closes through the level usually overshoots it by more than 0.25 ATR, so S1 as specified trades only the weakest breakouts. Any change to this is a **new hypothesis**, and its trials add to N.
2. The decay is visible in time: the first two OOS quarters (2025 H1) are positive and the last two are clearly negative.
3. There are no funding-guard blocks, which is expected because hourly decisions are never within 10 minutes of a funding time. There are no cost-hurdle skips and no zero-size skips at the research equity of $10,000.

## What remains for the final `R2_verdict.md`

- Swap the local helpers for 02 (fees/contracts) and 08 (`portfolio.metrics`), then re-run.
- Run 16 parity on the screen.
- Open the holdout once with `--open-holdout --spec-hash=4a05a047…`.
- The judge's scope review (J§3.4) applies to this negative result.
