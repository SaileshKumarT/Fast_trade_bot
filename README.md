# deltabot: a Delta Exchange DEMO trading bot

An automated trading bot for the **Delta Exchange demo (testnet)**, which uses virtual funds. It was designed by a four-agent panel (Quant Trader, Software Developer, Quant Researcher as judge, Tester); the full design record is in `brainstorm/`. To meet the submission deadline, the bot here is the **fast-track version** in `20_fastbot/`. The complete multi-step architecture is specified in the numbered folders, and the remaining work is listed in `TODO_LATER.md`.

## What it does

- **Strategies:**
  - **S1** (default) is a 1h Donchian breakout on BTCUSD and ETHUSD, with a 4h EMA trend filter and a volatility gate. It uses an ATR stop and a chandelier trailing stop that only tightens, and exits on the opposite breakout, a regime flip or after 10 days. The rules are frozen in `00_research/S1_SPEC.md`.
  - **exerciser** proves the order path on demo. It opens a 1-contract position with a 1% stop, holds it for 15 min, closes it, and repeats on alternating sides. It is not a profit strategy.
- **Orders:** entries are IOC limit orders at a price cap. As soon as an entry fills, a reduce-only stop-market triggered on the mark price protects the position.
- **Safety:**
  - every position must have an exchange-side stop: if one is missing, the bot re-places it, or closes the position;
  - order writes are never retried blindly, and each order gets a unique client order id that is journaled before sending;
  - daily loss limits: −2.5% stops new entries for the day, −4% closes everything and locks, and a −12% drawdown locks;
  - a kill switch works even when the bot is not running;
  - **dry mode is the default**.
- **Visibility:** a SQLite journal (`var/fastbot.db`), logs (`var/logs/`), a `var/health.json` file, and a read-only web dashboard.

## Honest performance note

Research tested S1 on about 2.4 years of real Delta production price history using walk-forward out-of-sample testing. **It showed no statistically demonstrated edge**: 151 trades, mean +0.005R, t = 0.04 (`00_research/reports/R2_preliminary.md`). The bot is a working, safe execution system, but it is **not** evidence of profitability. Do not use it with real money.

## Setup (Windows, PowerShell)

1. Copy `.env.example` to `.env` and put in your **demo** API key and secret.
2. Whitelist this machine's public IP for the key at demo.delta.exchange → Account → API Keys. The bot prints the IP the exchange sees if it is not whitelisted.
3. Install the dependencies (already done in `.venv`):
   `.venv\Scripts\python.exe -m pip install -e 01_foundation -e 20_fastbot`

## Commands

Run every command from the project root with `.venv\Scripts\python.exe -m deltabot.fastbot ...`:

| Command | What it does |
|---|---|
| `status` | Equity, positions, open orders, kill state |
| `run` | S1 in **dry** mode: decisions are logged, no orders are sent |
| `run --mode live` | S1 trading on demo |
| `run --mode live --strategy exerciser` | 1-contract trades on SOLUSD every 15 min (fast proof of trading) |
| `test-trade --symbol SOLUSD --yes` | One 1-contract trade with a stop, held 60 s, then closed |
| `kill --flatten` | Emergency stop: cancel orders, close positions, lock |
| `kill --unlock --reason "..."` | Unlock after a review |
| `kill --record-deposit 100` | Record a demo wallet reload, so it is not counted as profit |
| `dashboard` | Read-only dashboard at http://127.0.0.1:8765 |

Press Ctrl+C to stop the bot. Open positions keep their exchange-side stops.

## Tests

`.venv\Scripts\python.exe -m pytest 20_fastbot/tests -q`: 123 tests, no network.

## Layout

- `20_fastbot/`: the working bot (exchange client, strategy, risk, runner, journal, CLI, dashboard).
- `01_foundation/`: config with a demo URL guard, redacting logs, client order ids, time and Decimal utilities.
- `00_research/`: data pipeline, frozen S1 spec, walk-forward research and reports.
- `02_…` to `99_orchestration/`: the full production architecture, specified step by step, to be built later.
- `brainstorm/`: the agents' debate, the judge's binding plan, the test strategy, the reviews.
- `TODO_LATER.md`: everything deferred.
