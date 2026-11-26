<div align="center">

<img src="20_fastbot/src/deltabot/fastbot/static/assets/favicon.svg" width="88" height="88" alt="fastbot logo" />

# Fast_trade_bot

**A safety-first crypto trading bot with an exchange-grade, read-only trading terminal.**<br/>
Engineered end to end by a team of AI agents under human technical leadership. It trades live on the Delta Exchange demo (testnet).

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-strict-3178C6?style=flat-square&logo=typescript&logoColor=white" />
  <img alt="React" src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black" />
  <img alt="Vite" src="https://img.shields.io/badge/Vite-5-646CFF?style=flat-square&logo=vite&logoColor=white" />
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-WAL-003B57?style=flat-square&logo=sqlite&logoColor=white" />
</p>
<p>
  <img alt="Python tests" src="https://img.shields.io/badge/pytest-156%20passing-16c784?style=flat-square&logo=pytest&logoColor=white" />
  <img alt="TypeScript tests" src="https://img.shields.io/badge/vitest-32%20passing-16c784?style=flat-square&logo=vitest&logoColor=white" />
  <img alt="Exchange" src="https://img.shields.io/badge/exchange-Delta%20demo%20(testnet)-4f8cff?style=flat-square" />
  <img alt="Status" src="https://img.shields.io/badge/status-working%20prototype-f0b90b?style=flat-square" />
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-8b5cf6?style=flat-square" /></a>
</p>

[**Quick start**](#-quick-start) · [**Features**](#-features) · [**Architecture**](#-architecture) · [**Safety model**](#-safety-model) · [**Research**](#-research-the-honest-verdict) · [**How it was built**](#-how-it-was-built) · [**Roadmap**](#-roadmap)

</div>

<!--
  ┌─────────────────────────────────────────────────────────────────────────────┐
  │ SCREENSHOT SLOT 1: HERO (full-width terminal, dark theme)                    │
  │ Replace this comment with:                                                   │
  │ <p align="center"><img src="docs/screenshots/<FILE>" width="100%"           │
  │    alt="fastbot trading terminal" /></p>                                     │
  └─────────────────────────────────────────────────────────────────────────────┘
-->

<br/>

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>🛡️ Never naked</h3>
      Every position carries an exchange-side, reduce-only stop on the mark price. If the stop goes missing, the bot re-places it or flattens within 15 seconds.
    </td>
    <td width="33%" valign="top">
      <h3>🧾 Idempotent by design</h3>
      Each client order id is journaled to disk <i>before</i> the request is sent. Writes are never auto-retried, and an unknown outcome is resolved by looking the order up.
    </td>
    <td width="33%" valign="top">
      <h3>📈 Exchange-grade terminal</h3>
      React, TypeScript and TradingView charts, in a strictly read-only design: loopback only, GET-only, read-only SQLite and a strict CSP.
    </td>
  </tr>
</table>

---

## ⚡ Quick start

Explore the terminal in about 30 seconds. You need **no API keys and no exchange account**:

```bash
git clone https://github.com/SaileshKumarT/Fast_trade_bot.git
cd Fast_trade_bot
python -m venv .venv && .venv/Scripts/pip install -e 01_foundation -e 20_fastbot
.venv/Scripts/python -m deltabot.fastbot dashboard --demo
```

Open **http://127.0.0.1:8765**. `--demo` serves a seeded simulation labelled **SIMULATED**. It never touches the exchange or the real `var/` directory.

> [!TIP]
> Press <kbd>Ctrl</kbd> + <kbd>K</kbd> for the command palette and <kbd>?</kbd> for every keyboard shortcut. A URL like `/?theme=light&tab=trades&tf=4H` opens straight to a view.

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
python -m deltabot.fastbot dashboard                                # read-only terminal on 127.0.0.1:8765
python -m deltabot.fastbot kill --flatten                           # emergency stop (works with the bot stopped)
```

</details>

---

## ✨ Features

<table>
  <tr>
    <th align="left" width="50%">Trading engine (<code>20_fastbot</code>)</th>
    <th align="left" width="50%">Trading terminal (<code>20_fastbot/web</code>)</th>
  </tr>
  <tr>
    <td valign="top">

- Signed REST client for Delta, with skew and rate-limit handling
- **S1 strategy**: 1h Donchian breakout, 4h EMA regime filter, volatility gate
- Risk-based sizing that **rounds down** (0 contracts means skip)
- Trailing stop that **only ever tightens**
- Daily loss stop, flatten-and-lock, drawdown lock
- SQLite WAL journal of events, orders, trades and equity
- Kill CLI, dry mode by default, redacted logs

</td>
    <td valign="top">

- Watchlist with live marks, tick flashes and sparklines
- TradingView candles at 1H, 4H and 1D, with S1's Donchian and EMA overlays
- Entry, exit, stop and mark drawn on the chart
- Sortable, filterable blotter: positions, orders, trades and journal
- Equity curve, risk-limit gauges and performance statistics
- Command palette, shortcuts, toasts, dark and light themes, phone layout

</td>
  </tr>
</table>

<!--
  ┌─────────────────────────────────────────────────────────────────────────────┐
  │ SCREENSHOT SLOT 2: GALLERY (two side-by-side shots)                         │
  │ Suggested: light theme + trades tab | 4H chart + journal tab                 │
  │ Replace this comment with:                                                   │
  │ <table><tr>                                                                  │
  │   <td><img src="docs/screenshots/<LEFT>" alt="..." /></td>                  │
  │   <td><img src="docs/screenshots/<RIGHT>" alt="..." /></td>                 │
  │ </tr></table>                                                                │
  └─────────────────────────────────────────────────────────────────────────────┘
-->

---

## 🏗 Architecture

Two processes share only files. The dashboard can **read** what the bot writes and has no way to write back.

```mermaid
flowchart LR
    subgraph bot["🤖 bot process"]
      RN[runner<br/>15 s loop] -->|WAL| DB[(fastbot.db)]
      RN -->|atomic replace| HJ[health.json<br/>guard.json<br/>chart/*_1h.json]
      RN <-->|signed REST| EX[[Delta demo<br/>exchange]]
    end
    subgraph srv["🔒 dashboard process · 127.0.0.1 · GET only"]
      SN[build_snapshot<br/>SQLite mode=ro] --> API["/api/v1/snapshot<br/>ETag · 304"]
      ST["/assets/*<br/>whitelisted · immutable"]
    end
    DB --> SN
    HJ --> SN
    subgraph ui["🖥 browser · React + TypeScript"]
      P[poller<br/>2 s · 15 s hidden · backoff] --> M[pure view model]
      M --> C[TradingView charts]
      M --> T[blotter · gauges · stats]
    end
    API --> P
    ST --> ui
```

<details>
<summary><b>The trading loop, step by step</b></summary>

<br/>

```mermaid
flowchart TD
    L[Every 15 s] --> R[Reconcile: mark, position,<br/>open orders from REST]
    R --> N{Position without<br/>a stop?}
    N -- yes --> NS[Re-place stop; if it fails,<br/>flatten within 15 s]
    N -- no --> G{Daily loss guard}
    NS --> G
    G -- LOCKED --> F[Cancel orders + flatten]
    G -- OK --> B{New closed<br/>1h bar?}
    B -- in position --> TR[Trail stop: only ever tightens<br/>exit on Donchian / regime / max hold]
    B -- flat --> S[S1 signal: Donchian breakout<br/>+ 4h EMA regime + vol gate]
    S --> Z[Size: 0.75% risk / stop distance,<br/>round DOWN, 0 = skip]
    Z --> O[Journal client id, THEN send:<br/>IOC limit at cap + reduce-only stop]
    O --> H[health.json + equity point]
    TR --> H
    F --> H
```

</details>

**Design decisions**

| Decision | Why |
|---|---|
| One JSON snapshot per poll, with an ETag that ignores clock fields | An idle bot costs the browser a `304` with an empty body |
| Decimals travel as strings and are parsed only for display | Money is never rounded on the server |
| A pure view model (`web/src/lib/metrics.ts`) | P&L, stop distance, drawdown and profit factor are unit-tested against hand-computed tables |
| The UI build is compiled into the Python package | No Node.js at runtime. The whole UI is about 120 KB gzipped |
| Chart data is written with an atomic replace, and failures are ignored | Display can never block trading, and a test proves it |

---

## 🛡 Safety model

| Layer | Guarantee |
|---|---|
| **Protection** | Every position has an exchange-side, reduce-only, mark-triggered stop. A missing stop is re-placed or the position is flattened within 15 s |
| **Idempotency** | The client order id is durable *before* the send. Writes are never retried blindly, and an unknown outcome is resolved by lookup |
| **Loss limits** | −2.5% in a day blocks entries · −4% in a day flattens and locks · −12% from the peak locks. Only a human can unlock |
| **Accounting** | Wallet reloads are journaled as deposits and never counted as profit |
| **Kill switch** | `kill --flatten` works even when the bot is not running |
| **Defaults** | Dry mode by default. Live writes need an explicit `--mode live` |
| **Secrets** | Only the config loader reads `.env`. Logs redact keys and signatures |
| **Dashboard** | Loopback bind · GET/HEAD only (otherwise 405) · foreign `Host` gets 421 · SQLite `mode=ro` · strict CSP · JSON escapes `<>&` · static files from a whitelist |

<details>
<summary><b>Proof from the live demo run</b> (verbatim bot output, abridged)</summary>

<br/>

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

<!--
  ┌─────────────────────────────────────────────────────────────────────────────┐
  │ SCREENSHOT SLOT 3: LIVE-RUN EVIDENCE (optional)                             │
  │ e.g. a real demo position with its stop, and the Delta demo chart           │
  └─────────────────────────────────────────────────────────────────────────────┘
-->

</details>

---

## 🔬 Research: the honest verdict

Profit can't be proven on a demo exchange: its order book is synthetic, and its traded prices correlate only about 0.1 with real ones. So S1 was tested on **about 2.4 years of real Delta production history**. The hypothesis was pre-registered, every variant was counted, the last 6 months were sealed as a holdout, and the evaluation was walk-forward (12 months train, 3 months test).

<table>
  <tr>
    <td align="center"><b>151</b><br/><sub>out-of-sample trades</sub></td>
    <td align="center"><b>+0.005R</b><br/><sub>mean per trade (t = 0.04)</sub></td>
    <td align="center"><b>0.24</b><br/><sub>deflated Sharpe probability</sub></td>
    <td align="center"><b>0 / 200</b><br/><sub>false edges found in noise</sub></td>
    <td align="center"><b>88.5%</b><br/><sub>planted edges recovered</sub></td>
  </tr>
</table>

> [!IMPORTANT]
> **S1 has no demonstrated edge.** The pipeline itself is validated, but the strategy is not. The cap on entry prices left 72% of signals unfilled, and the research agent **did not tune it after seeing the result**, because that is how backtests get overfit. This repository is a proven **execution** system running a strategy that is **not** proven profitable.

---

## 🤖 How it was built

I didn't ask one AI to "write a trading bot". Over one night (26–27 Nov 2026) I ran it like an engineering organisation and acted as its tech lead:

```mermaid
flowchart LR
    U([Tech lead · me]) --> QT[Quant Trader agent]
    U --> SD[Software Dev agent]
    QT <-- 3 rounds of debate --> SD
    QT & SD --> J{{Judge agent<br/>Quant Researcher}}
    J -- binding plan --> T[Tester agent]
    T -- 20 testability gaps --> J
    J -- 21 build specs --> B[Builder agents<br/>parallel git worktrees]
    T -- reviews every spec --> B
    B --> P[Working prototype<br/>+ research verdict]
    U -. decisions and scope cut .-> J
```

| | |
|---|---|
| **Debate** | The Trader and Developer agents wrote openings and rebuttals, then a joint proposal. Disputes were stated fairly (should the Dead Man Switch be armed? post-only or IOC entries? REST or WebSocket bars?) |
| **Judgement** | A judge agent ruled on every dispute, split the work into 19 steps with numeric gates, and separated *viable execution bot* from *viable trading bot* |
| **Verification** | A tester agent designed a 12-layer test pyramid, named 800+ binding tests and reviewed every spec |
| **Human in the loop** | My decisions: wallet-reload rules, failing safe on an IP change, research on production history, and cutting scope to a prototype at the deadline |
| **Crash-proof build** | Each builder worked in its own git worktree with a progress ledger and committed after every unit. When the session limit cut agents off, they resumed with no lost work |

<details>
<summary><b>By the numbers</b></summary>

<br/>

| Artifact | Size |
|---|---|
| Working prototype | about 2,500 lines of Python plus a TypeScript terminal |
| Tests | 156 Python + 32 TypeScript in the prototype · 124/125 foundation · 58/59 research (the 2 known failures are documented in `TODO_LATER.md`) |
| Design record | about 68,000 words of debate, rulings and test strategy (`brainstorm/`) |
| Build specs | 21 self-contained `CLAUDE.md` specs, about 44,000 words |
| History | 55 commits, a checkpoint after every unit of work |

</details>

---

## 🗺 Roadmap

The prototype is the fast track. The full production design is already specified step by step, and each finished step replaces a simplified piece.

| Today (`20_fastbot`) | Next (full design) |
|---|---|
| REST polling every 15 s | WebSocket streams with sequence-gap detection, plus REST reconciliation |
| SQLite event log | Write-ahead journal with byte-identical deterministic replay |
| Sizer + daily loss guard | 24-predicate permission evaluator, exposure and liquidation-distance checks |
| Stop placed right after the fill | OMS state machine, StopManager, UNKNOWN-outcome resolution |
| Kill CLI | A separate watchdog process, Dead Man Switch policy, supervisor restarts |
| Unit + fake-exchange tests | Simulated exchange, 16 chaos scenarios, mutation testing |
| Read-only trading terminal | TradeWhy chain per trade, alerts, milestone progress |

**Release ladder:** M8 paper, 14 days at 100% decision parity → M9 one contract, 28 days with ≥ 30 round trips, 100% protection and 0 duplicates → M10 full demo size, only once both verdicts pass.

<details>
<summary><b>Full production design (19 steps)</b></summary>

<br/>

```mermaid
flowchart BT
    F[01 foundation] --> D[02 domain]
    D --> J[03 journal]
    D --> RS[04 REST]
    D --> WS[05 WebSocket]
    D --> MD[06 market data]
    D --> AC[07 account state]
    AC --> PF[08 portfolio]
    PF --> RC[09 reconciler]
    PF --> RK[10 risk]
    PF --> SF[11 safety]
    D --> SIM[12 simulated exchange]
    RK & SF & SIM & J --> EX[13 execution / OMS]
    MD --> ST[14 strategy S1]
    EX & ST & RC --> EN[15 deterministic engine]
    EN --> BT[16 backtest]
    EN --> MO[17 monitoring]
    MO --> DB[18 dashboard]
    BT & MO & DB --> OR[99 orchestration]
```

**Principles:**
- REST sends actions, WebSocket brings state, and REST reconciles the two.
- One pure core, `Engine.handle(event) -> commands`, runs live, paper, replay and backtest.
- The bot fails closed: it starts HALTED.
- Priorities: never die → know your state → control costs → then edge.

</details>

---

## 📁 Project structure

```text
Fast_trade_bot/
├── 20_fastbot/                 ★ working prototype: exchange client, S1, risk, runner, journal, CLI
│   ├── src/deltabot/fastbot/   Python package (the dashboard serves the prebuilt UI from static/)
│   ├── web/                    trading terminal: React 18 · TypeScript · Vite · lightweight-charts · Vitest
│   └── tests/                  156 pytest tests, no network
├── 01_foundation/              config + demo-only URL guard, Decimal, client ids, clock, redacting logs
├── 00_research/                data pipeline, frozen S1 spec, walk-forward, statistics
├── 02_domain/ … 18_dashboard/  full production design, one buildable spec per step
├── 99_orchestration/           integration slices, chaos matrix, acceptance runs
├── brainstorm/                 the complete agent record: debate, rulings, test strategy
├── DELTA_DEMO_BOT_REFERENCE.md exchange reference with test-verified quirks
├── BUILD_PROTOCOL.md           how agents build in parallel and resume
└── TODO_LATER.md               everything deferred by the scope cut
```

<details>
<summary><b>Development</b></summary>

<br/>

```bash
# Python
.venv/Scripts/python -m pytest 20_fastbot/tests -q

# Terminal UI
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
