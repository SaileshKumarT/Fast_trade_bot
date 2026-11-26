# R1 — demo vs production overlap (U-Q4)

Computed on **in-sample rows only** (bars opening before the holdout cutoff 2026-05-26 00:00 UTC), 1h closes, common timestamps. Rule: traded series may feed signals iff corr(1h log returns) >= 0.99 AND <= 1% of bars differ by > 0.1%.

| series | overlap bars | window (UTC) | corr 1h logret | share > 0.1% | share > 1% | flagged one side only | rule |
|---|---|---|---|---|---|---|---|
| BTCUSD | 1772 | 2026-03-13 04:00 → 2026-05-25 23:00 | 0.12102 | 7.1106% | 3.7246% | 11 | FAIL |
| ETHUSD | 1772 | 2026-03-13 04:00 → 2026-05-25 23:00 | 0.00263 | 20.9932% | 4.1761% | 26 | FAIL |
| MARK:BTCUSD | 1772 | 2026-03-13 04:00 → 2026-05-25 23:00 | 0.96323 | 9.8194% | 1.2980% | 2 | FAIL |
| MARK:ETHUSD | 1772 | 2026-03-13 04:00 → 2026-05-25 23:00 | 0.96551 | 3.7246% | 2.0880% | 2 | FAIL |
| .DEXBTUSD | 0 | — | — | — | — | — | n/a (no in-sample overlap; demo history starts inside the sealed holdout) |
| .DEETHUSD | 0 | — | — | — | — | — | n/a (no in-sample overlap; demo history starts inside the sealed holdout) |
| FUNDING:BTCUSD | 0 | — | — | — | — | — | n/a (no in-sample overlap; demo history starts inside the sealed holdout) |
| FUNDING:ETHUSD | 0 | — | — | — | — | — | n/a (no in-sample overlap; demo history starts inside the sealed holdout) |

## Decision (feeds S1_SPEC bar-source rules)

- BTCUSD: signals use **`MARK:BTCUSD`** 1h/4h bars.
- ETHUSD: signals use **`MARK:ETHUSD`** 1h/4h bars.

Funding: demo funding is pinned (0.01%/8h) while production funding varies; the screen uses production funding history (U-Q4.4). Funding overlap is reported for information only.
