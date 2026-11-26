<div align="center">

<img src="20_fastbot/src/deltabot/fastbot/static/assets/favicon.svg" width="88" height="88" alt="fastbot logo" />

# Fast_trade_bot

**A crypto trading bot engineered by a team of AI agents, with one human tech lead.**<br/>
A production-grade design, an honest walk-forward backtest, and a working prototype that trades live on the Delta Exchange demo.

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-strict-3178C6?style=flat-square&logo=typescript&logoColor=white" />
  <img alt="React" src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black" />
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-WAL-003B57?style=flat-square&logo=sqlite&logoColor=white" />
  <img alt="pandas" src="https://img.shields.io/badge/research-pandas%20%C2%B7%20pyarrow-150458?style=flat-square&logo=pandas&logoColor=white" />
</p>
<p>
  <img alt="Python tests" src="https://img.shields.io/badge/pytest-183%20passing-16c784?style=flat-square&logo=pytest&logoColor=white" />
  <img alt="TypeScript tests" src="https://img.shields.io/badge/vitest-39%20passing-16c784?style=flat-square&logo=vitest&logoColor=white" />
  <img alt="Backtest verdict" src="https://img.shields.io/badge/S1%20backtest-no%20edge%20(t%3D0.04)-f85149?style=flat-square" />
  <img alt="Exchange" src="https://img.shields.io/badge/exchange-Delta%20demo-4f8cff?style=flat-square" />
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-8b5cf6?style=flat-square" /></a>
</p>

[**Agent orchestration**](#-1-how-the-ai-agents-were-orchestrated) · [**The full bot**](#-2-the-full-trading-bot-the-main-project) · [**Backtest**](#-3-the-strategy-and-its-backtest) · [**fastbot prototype**](#-4-fastbot-the-working-prototype) · [**Quick start**](#-quick-start) · [**Roadmap**](#-roadmap)

</div>

<p align="center"><img src="docs/screenshots/terminal_live.png" width="100%" alt="fastbot terminal: live Delta demo market with the bot running" /></p>
<p align="center"><sub>The prototype's terminal with the bot running: live Delta demo market data, order book, risk guard and equity. Captured from this repository.</sub></p>

## At a glance

This repository holds **three things**. They are easy to confuse, so here they are side by side:

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>🏗 The full bot</h3>
      <b>The main project.</b> A deterministic, fail-closed execution system designed by the agent panel as <b>19 build steps</b>, each with a self-contained spec, named tests and a numeric gate.<br/><br/>
      <b>Status:</b> fully specified · step 01 built · step 00 research mostly done · 17 steps to build.<br/>
      <b>Estimate:</b> 1–2 more days of agent build time.
    </td>
    <td width="33%" valign="top">
      <h3>🔬 The strategy test</h3>
      <b>Research on real data.</b> The strategy S1 was pre-registered, then walk-forward tested on about 2.4 years of Delta <b>production</b> history with realistic costs.<br/><br/>
      <b>Status:</b> done (preliminary).<br/>
      <b>Result:</b> <b>no demonstrated edge</b>, and reported as such.
    </td>
    <td width="33%" valign="top">
      <h3>⚡ fastbot (prototype)</h3>
      <b>The proof of concept.</b> When a 06:00 IST deadline hit, the plan was cut to a smaller bot that keeps every safety rule and trades for real on the demo exchange.<br/><br/>
      <b>Status:</b> working. It placed, protected and closed real demo orders.<br/>
      <b>Plus:</b> a live, read-only trading terminal.
    </td>
  </tr>
</table>

---

## 🤖 1. How the AI agents were orchestrated

I didn't ask one AI to "write a trading bot". Over one night (26–27 Nov 2026) I ran it like an engineering organisation and acted as its tech lead: I set the goal, staffed a panel of specialist agents, made the decisions only a human should make, and enforced safety rules the agents could not override.

<p align="center"><img src="docs/diagrams/how_it_was_built.svg" width="100%" alt="How it was built: a panel of AI agents run like an engineering organisation" /></p>

| Stage | What happened | Record |
|---|---|---|
| **01 Debate** | A Quant Trader agent and a Software Developer agent each wrote an opening position, rebutted each other, and co-signed a joint proposal. The open disputes were stated fairly on both sides: should the Dead Man Switch be armed when it also cancels protective stops? Post-only or IOC entries? REST or WebSocket bars? | `brainstorm/01`–`06` |
| **02 Judgement** | A Senior Quant Researcher agent, acting as judge, ruled on every dispute from first principles. It split the bot into 19 build steps with numeric gates, and separated *viable execution bot* (provable on demo) from *viable trading bot* (provable only on real history). | `brainstorm/07`, `10`, `12` |
| **03 Verification** | A Tester agent designed a 12-layer test pyramid with 800+ named tests and 14 invariants. It found 20 testability gaps in the plan, which went back to the judge, and then reviewed every spec. | `brainstorm/08`, `11` |
| **Human decisions** | My decisions: demo wallet-reload rules; fail safe when the IP changes (no static IP); research may read production price history; and, at the deadline, **cut scope to a working prototype** while keeping the full design intact. | `brainstorm/09` |
| **04 Prototype build** | Three builder agents wrote `20_fastbot` in parallel on separate files: exchange client; strategy and risk; runtime, journal and UI. Each committed after every unit of work. | `20_fastbot/CLAUDE.md` |
| **05 Delivery** | From the scope cut at 01:52 IST to the first protected demo trade took about 15 minutes. The full-bot blueprint stays resumable from `BUILD_STATE.md`. | `BUILD_STATE.md` |

<details>
<summary><b>The agent record in numbers, and the rules the agents worked under</b></summary>

<br/>

| Artifact | Size |
|---|---|
| Debate, rulings and test strategy | about 68,000 words across 12 documents in `brainstorm/` |
| Build specs | 21 self-contained `CLAUDE.md` files, about 44,000 words |
| Named tests in the plan | 800+, traced to 14 invariants (INV-1…INV-14) and every exchange quirk |
| Exchange reference | `DELTA_DEMO_BOT_REFERENCE.md`, with behaviour verified by live tests (`exchange_tests/`) |

**Rules no agent could override:** never read or print `.env`; never place an order without my approval; demo URLs only (enforced in code); every exchange quirk gets a named test; protected tests are never skipped; report bad news as it is.

**Crash-proof parallel build** (`BUILD_PROTOCOL.md`): one git worktree per step, a `PROGRESS.md` ledger per step, and a commit after every small unit. When the AI session limit cut two agents off mid-step, they resumed from their last checkpoint with no lost work.

</details>

---

## 🏗 2. The full trading bot (the main project)

The design the panel produced is a **single-process, deterministic, fail-closed execution system** for the Delta Exchange demo:

- **REST sends actions, WebSocket brings state, REST reconciles the two.** The exchange is the source of truth.
- **One pure core:** `Engine.handle(event) -> commands`. The same code runs live, in paper trading, in replay and in backtest, and replaying the journal must give a byte-identical command stream.
- **One sender:** only the order manager (step 13) ever sends orders.
- **Idempotent orders:** each `client_order_id` is written to a write-ahead journal *before* the send, and never reused.
- **Every position is protected:** exactly one exchange-side, reduce-only stop, triggered on mark price, and it only ever tightens.
- **Priorities, used to break every tie:** never die → know your state → control costs → then edge.

<p align="center"><img src="docs/diagrams/production_design.svg" width="100%" alt="The full bot: 19 layered build steps and where each one stands" /></p>

### Where it stands today

| Wave | Steps | Status |
|---|---|---|
| 0 | Bootstrap: git, protocol files, binding plan | ✅ done |
| 1 | `01_foundation`: config with a demo-only URL guard, Decimal, client ids, clock, redacting logs | ✅ built: 124 of 125 tests pass; the mutation-testing gate is pending |
| 1 | `00_research`: datasets, QA, frozen S1 spec, walk-forward | 🟡 R1 and R3 done, preliminary R2 = **fail** (see §3) |
| 2–9 | `02_domain` → `99_orchestration`: domain, journal, REST, WebSocket, state, portfolio, risk, safety, simulator, OMS, engine, backtest, monitoring, dashboard, integration | 📄 every step specified with tests and gates, not built yet |
| 10 | M8 paper (14 days) → M9 one contract (28 days) → M10 full demo size | ⏳ calendar time, after the build |

**My estimate:** finishing steps 02–99 takes **one to two more days of agent build time**, because every step already has a self-contained spec. After that, the release ladder runs on calendar time:

| Rung | Duration | Gate |
|---|---|---|
| M8 paper | 14 days | 100% decision parity with the backtest |
| M9 one contract | 28 days | ≥ 30 round trips, 100% protection, 0 duplicate orders, ledger = wallet |
| M10 full demo size | 8+ weeks | Requires both verdicts below |

> [!NOTE]
> **Two verdicts, never blurred.** *Verdict A, viable execution bot*, is an engineering property proven on demo and in chaos tests. *Verdict B, viable trading bot*, is a statistical claim that only out-of-sample tests on real history can support. The demo's order book is synthetic, so the demo can falsify an edge but never prove one. If A passes and B fails, the honest deliverable is a safe, reconciled execution bot with no money allocated.

<details>
<summary><b>What the plan tests that the prototype doesn't (yet)</b></summary>

<br/>

- **Chaos matrix (16 scenarios):** killing the process mid-order, dropping the WebSocket during a fill, a storm of rate-limit errors, a clock jump, laptop sleep, duplicate and out-of-order events, exchange maintenance. After a crash with a position open, the stop must be confirmed or re-placed within 15 s, with zero duplicate entries.
- **Property tests at 10,000 examples**, mutation testing ≥ 90% on critical modules, and byte-identical replay.
- **A 24-predicate permission evaluator** in front of every entry, plus a separate watchdog process and a supervisor.

The full list of what the deadline cut skipped is in [`TODO_LATER.md`](TODO_LATER.md).

</details>

---

## 🔬 3. The strategy and its backtest

### The strategy, S1

The panel chose one simple, testable trend-following strategy and froze it as a numbered spec ([`00_research/S1_SPEC.md`](00_research/S1_SPEC.md)) **before** testing it:

| Rule | S1 |
|---|---|
| Markets | BTCUSD and ETHUSD perpetuals, signals on the **mark price** |
| Entry | A 1h close breaks the highest high (or lowest low) of the previous 48 bars |
| Trend filter | Only in the direction of the 4h EMA(50) |
| Volatility gate | ATR(14)/price between its 10th and 90th percentile over the last 60 days |
| Order | Taker IOC, capped at the breakout level ± 0.25 ATR |
| Initial stop | 2.5 ATR, exchange-side, reduce-only, mark-triggered |
| Trail | Chandelier: highest high − 3 ATR, tightened on bar close only |
| Exits | Opposite 24-bar Donchian, regime flip, or 10 days |
| Size | 0.75% of equity at risk, rounded down |

### How the data was chosen

The demo exchange can't be used to judge a strategy, so the research agent measured how far demo prices are from real ones ([`R1_demo_vs_prod.md`](00_research/reports/R1_demo_vs_prod.md)):

| Series (1h returns, demo vs production) | Correlation | Bars differing > 0.1% | Decision |
|---|---|---|---|
| BTCUSD last traded price | 0.12 | 7.1% | ❌ unusable |
| ETHUSD last traded price | 0.003 | 21.0% | ❌ unusable |
| MARK:BTCUSD | 0.963 | 9.8% | ✅ used, for signals and fills |
| MARK:ETHUSD | 0.966 | 3.7% | ✅ used, for signals and fills |

So the backtest uses **Delta production public candles** (mark price, 1h and 4h) plus production funding history: BTC from Dec 2023, ETH from Feb 2024. The last six months were **sealed as a holdout** and never opened.

### How it was tested

<p align="center"><img src="docs/diagrams/research_pipeline.svg" width="100%" alt="Research pipeline: real data, series choice, sealed holdout, pre-registration, walk-forward, pipeline validation, verdict" /></p>

- **Pre-registered:** [`HYPOTHESIS.md`](00_research/HYPOTHESIS.md) was committed before the first trial. The only accepted proof of an edge was a mean net R > 0 with **t ≥ 2.0 on ≥ 100 out-of-sample trades**.
- **Walk-forward:** 12 months of training, then 3 months of testing, over six windows. Parameters were re-selected in each window from the training data only, over a 3 × 3 grid (Donchian 24/48/96 × trail 2.5/3.0/3.5).
- **Pessimistic costs:** taker fee 0.059% per side, 2 bp slippage, gap stops at the open − 0.1%, funding charged only when it costs money, whole contracts only.
- **Every trial counted:** all variants are logged in a hash-chained `trials.jsonl` (N = 9), so the statistics account for the search.

### The results

<p align="center"><img src="docs/diagrams/backtest_equity.svg" width="100%" alt="Cumulative net R over 151 out-of-sample trades by test window" /></p>

<p align="center"><img src="docs/diagrams/backtest_breakdown.svg" width="100%" alt="Mean R per test window and distribution of trade outcomes" /></p>

<p align="center"><img src="docs/diagrams/backtest_scorecard.svg" width="100%" alt="Backtest scorecard: four tests say no edge, two say the pipeline is sound" /></p>

> [!IMPORTANT]
> **S1 has no demonstrated edge.** Out of sample, it made +0.005R per trade (t = 0.04) over 151 trades. It did no better than the same rules run on shuffled time (p = 0.48). Its Sharpe fell from 0.61 in-sample to 0.03 out of sample. The first two quarters were positive and the last two clearly negative: an edge that, if it ever existed, decayed.

**How we know the negative is trustworthy.** A backtest that can't find an edge might simply be broken. So the pipeline itself was tested:
- on 200 pure-noise price paths, it found **0** false edges;
- on 200 paths with a planted edge, it found **88.5%** of them.

The method works; the strategy doesn't.

**What the research agent found, and didn't act on.** 72% of entry signals were never filled: the bar that breaks out usually overshoots the 0.25 ATR price cap, so S1 as specified trades only the weakest breakouts. Loosening the cap *after* seeing this would be fitting the test to the answer. Under the pre-registration rules, it becomes a **new** hypothesis, counted as a new trial.

<details>
<summary><b>The full criteria table</b></summary>

<br/>

| Criterion (after taker costs and pessimistic fills) | Result | Status |
|---|---|---|
| OOS expectancy > 0, t ≥ 2.0, ≥ 100 trades | +0.0045R, t = 0.04, n = 151 | ❌ |
| OOS Sharpe ≥ 0.5 | 0.03 | ❌ |
| OOS Sharpe ≥ 50% of in-sample Sharpe | 0.03 / 0.61 = 5% | ❌ |
| Max drawdown ≤ 20% at 0.75% risk | 17.1% | ✅ |
| ≥ 70% of grid neighbours OOS > 0 | 1 of 3 | ❌ |
| Holdout expectancy > 0 | sealed, not opened | — |
| PBO ≤ 0.5 *(should)* | 0.504 | ❌ borderline |
| OOS > 0 in ≥ 60% of quarters *(should)* | 50% | ❌ |
| Expectancy > 0 at 1.5× costs *(should)* | −0.039R | ❌ |
| Same sign for BTC and ETH *(should)* | BTC −0.057R · ETH +0.065R | ❌ |

Source: [`00_research/reports/R2_preliminary.md`](00_research/reports/R2_preliminary.md), with the trades in `R2_oos_trades.csv`. It is "preliminary" because the final verdict still needs the shared fee definitions from steps 02/08 and a single opening of the sealed holdout.

</details>

---

## ⚡ 4. fastbot: the working prototype

At 01:52 IST, with a 06:00 deadline, I cut scope: build a **smaller bot that keeps every safety rule and actually trades**, and park the rest of the full design in [`TODO_LATER.md`](TODO_LATER.md). That bot is [`20_fastbot/`](20_fastbot), about 2,500 lines of Python plus a TypeScript terminal. It runs S1 exactly as specified, knowing S1 has no edge, because its job is to prove the **execution** path, not to make money.

| Kept from the full design | Simplified for the prototype |
|---|---|
| Exchange-side reduce-only stop on every position | REST polling every 15 s instead of WebSocket streams |
| Client order id journaled before every send | A SQLite log instead of the write-ahead journal with replay |
| No automatic retry of order writes; unknown outcomes resolved by lookup | Sizer and daily guard instead of the 24-predicate evaluator |
| Daily loss stop, flatten-and-lock, drawdown lock | No simulator, chaos matrix or watchdog process |
| A kill CLI that works with the bot stopped | |
| Demo-only URL guard, redacted logs, dry mode by default | |

<p align="center"><img src="docs/diagrams/trading_loop.svg" width="100%" alt="The 15-second trading loop" /></p>

**It worked on the real demo exchange.** This is the first live test trade, verbatim bot output (abridged):

```text
[1] auth: equity_usd=197.46785101
[3] leverage set to 5
[4] mark=72.09749288: buy 1 IOC at <= 72.2417, stop 71.3765
  <- entry ok: id=2179819597 state=closed
[5] position=1 entry=72.11400000; open orders=1
    id=2179819598 sell 1 stop_type=stop_loss_order stop=71.3765 reduce_only=True state=pending
[6] holding 60.0 s ...
  <- close ok: id=2179819652 state=closed
[7] position after close=0
[8] remaining orders cancelled; test trade done
```

<details>
<summary><b>Screenshots from the night of the live run</b> (the first, server-rendered dashboard, still served at <code>/lite</code>)</summary>

<br/>

A short SOLUSD position protected by its exchange-side stop (`naked = False`):

<img src="docs/screenshots/dashboard_live_position.jpg" alt="Live position with stop" />

Real demo orders and the event journal. Every client id was journaled before its order was sent:

<img src="docs/screenshots/dashboard_orders_events.jpg" alt="Orders, trades and events" />

The exchange it traded on: the Delta Exchange demo, SOLUSD perpetual:

<img src="docs/screenshots/delta_demo_solusd.jpg" alt="Delta demo exchange" />

</details>

### The trading terminal

A read-only, exchange-style terminal runs next to the bot. It shows the **live Delta demo market**: every perpetual, candles from 1m to 1D on last or mark price, the order book and the trade tape. On top of that it shows **the bot's own state**: positions with their stops, every order and trade, the event journal, equity, and the risk guard's limits.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/terminal_live_orders.png" alt="SOLUSD 5m with the bot's real demo orders" /></td>
    <td width="50%"><img src="docs/screenshots/terminal_live_light.png" alt="Light theme, ETHUSD mark-price candles and the event journal" /></td>
  </tr>
  <tr>
    <td><sub><b>The bot's real demo-run orders</b>: entry, stop and close with exchange ids, and the "BOT S" marker on the live SOLUSD chart.</sub></td>
    <td><sub><b>Light theme</b>: ETHUSD on mark price (what the bot trades and stops on), with the append-only event journal.</sub></td>
  </tr>
</table>

<details>
<summary><b>Phone layout</b></summary>
<br/>
<p align="center"><img src="docs/screenshots/terminal_live_mobile.jpg" width="320" alt="Phone layout" /></p>
</details>

<p align="center"><img src="docs/diagrams/architecture.svg" width="100%" alt="Architecture: the bot writes, the dashboard reads, the browser renders" /></p>

| Safety layer | Guarantee |
|---|---|
| **Protection** | Every position has an exchange-side, reduce-only, mark-triggered stop. A missing stop is re-placed, or the position is flattened within 15 s |
| **Idempotency** | The client order id is durable before the send. Writes are never retried blindly |
| **Loss limits** | −2.5% in a day blocks entries · −4% in a day flattens and locks · −12% from the peak locks. Only a human can unlock |
| **Kill switch** | `kill --flatten` works even when the bot is not running |
| **Secrets** | Only the config loader reads `.env`. Logs redact keys and signatures |
| **Terminal** | Loopback bind · GET/HEAD only · foreign `Host` gets 421 · SQLite `mode=ro` · strict CSP · market data from public demo endpoints only, never with keys |

---

## 🚀 Quick start

Open the live terminal. Market data comes from public endpoints, so you need **no API keys**:

```bash
git clone https://github.com/SaileshKumarT/Fast_trade_bot.git
cd Fast_trade_bot
python -m venv .venv && .venv/Scripts/pip install -e 01_foundation -e 20_fastbot
.venv/Scripts/python -m deltabot.fastbot dashboard
```

Then open **http://127.0.0.1:8765**. Press <kbd>Ctrl</kbd> + <kbd>K</kbd> for the command palette and <kbd>?</kbd> for the shortcuts.

<details>
<summary><b>Run the bot against the Delta demo exchange</b></summary>

<br/>

1. Copy `.env.example` to `.env` and add a **demo** API key.
2. Whitelist your IP on the key. If it isn't whitelisted, the bot prints the IP the exchange sees.
3. Use these commands:

```bash
python -m deltabot.fastbot status                                   # equity, position, orders, kill state
python -m deltabot.fastbot run --mode dry                           # default: everything runs except order writes
python -m deltabot.fastbot run --mode live --strategy exerciser     # 1-contract round trips on SOLUSD
python -m deltabot.fastbot test-trade --symbol SOLUSD --yes         # one protected entry, hold, close
python -m deltabot.fastbot dashboard                                # the terminal (run it alongside the bot)
python -m deltabot.fastbot kill --flatten                           # emergency stop (works with the bot stopped)
```

</details>

---

## 🗺 Roadmap

| Next | Why |
|---|---|
| **Build steps 02–99** from their specs (about 1–2 days of agent time) | Replace each simplified piece of the prototype with the full design |
| **Judge scope review of the negative R2** | Decide which new hypotheses are worth testing, each pre-registered and counted |
| **Final R2 verdict** | Use the shared fee definitions, check parity, open the holdout once |
| **M8 → M9 → M10 trials** | Paper, then one contract, then full demo size, each with numeric gates |

---

## 📁 Project structure

```text
Fast_trade_bot/
├── brainstorm/                 the agent record: debate, rulings, test strategy, reviews
├── 00_research/                data pipeline, frozen S1 spec, walk-forward, statistics, reports
├── 01_foundation/              built: config + demo-only URL guard, Decimal, ids, clock, redacting logs
├── 02_domain/ … 18_dashboard/  the full bot, one self-contained spec per step
├── 99_orchestration/           integration slices, chaos matrix, acceptance runs
├── 20_fastbot/                 ★ the working prototype
│   ├── src/deltabot/fastbot/   exchange client, S1, risk, runner, journal, CLI, terminal server
│   ├── web/                    the terminal: React 18 · TypeScript · Vite · lightweight-charts · Vitest
│   └── tests/                  183 pytest tests, no network (the exchange is mocked)
├── docs/diagrams/              these SVGs, generated by build.py from the repo's own data
├── CLAUDE.md                   master index: step map, conventions, gates
├── BUILD_PROTOCOL.md · BUILD_STATE.md   how agents build in parallel and where the build stands
├── DELTA_DEMO_BOT_REFERENCE.md exchange reference with test-verified quirks
└── TODO_LATER.md               everything the deadline cut deferred
```

<details>
<summary><b>Development</b></summary>

<br/>

```bash
.venv/Scripts/python -m pytest 20_fastbot/tests -q   # prototype tests
python docs/diagrams/build.py                        # regenerate every diagram and chart

cd 20_fastbot/web
npm install
npm run dev        # proxies /api to a running dashboard on :8765
npm test           # vitest
npm run build      # type-check, then emit into src/deltabot/fastbot/static/
```

</details>

---

> [!CAUTION]
> This project trades **only** on Delta Exchange's **demo/testnet** with virtual funds. It is an engineering project, not financial advice, and the strategy has no demonstrated edge. **Do not use it with real money.**

<div align="center">

<sub>Released under the <a href="LICENSE">MIT License</a> · Built by <a href="https://github.com/SaileshKumarT">@SaileshKumarT</a> with a team of AI agents · Charts by <a href="https://www.tradingview.com/lightweight-charts/">TradingView Lightweight Charts™</a></sub>

</div>
