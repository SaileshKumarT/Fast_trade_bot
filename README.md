# Fast_trade_bot: an AI-agent-engineered crypto trading bot

> **Built in one night, 26–27 Nov 2026, by directing a team of AI agents.** I played the role of tech lead: I set the goal, staffed a panel of specialist agents, made the decisions, enforced the safety rules, cut scope against a hard deadline, and shipped a **working prototype that places real orders on the Delta Exchange demo (testnet)**. Behind it sits a fully specified, production-grade design.

This repository shows **agentic "vibe coding" done with engineering discipline**. Agents debated the architecture, a judge agent ruled, a tester agent designed the verification, and builder agents wrote the code in parallel under a save-and-resume protocol. The README is the guided tour.

| | |
|---|---|
| **Working prototype** | `20_fastbot/`: about 2,500 lines of Python. It placed, protected and closed real orders on the Delta demo exchange |
| **Trading terminal** | A read-only React + TypeScript + TradingView-charts dashboard in the style of an exchange terminal, served by a hardened stdlib server. Try it with no keys: `dashboard --demo` |
| **Tests** | **156/156 Python + 32/32 TypeScript passing** for the prototype, plus 124/125 foundation and 58/59 research tests (the two known failures are explained in `TODO_LATER.md`) |
| **Design record** | about 68,000 words of agent debate, rulings and test strategy in `brainstorm/` |
| **Build specs** | 21 per-step `CLAUDE.md` specs (about 44,000 words), each enough on its own to build that step |
| **Research** | about 2.4 years of real price history and a walk-forward backtest, with an honest negative verdict |
| **Process** | 51 commits; every agent checkpointed after each unit of work, so an interruption never cost more than one small unit |

---

## 1. See it working

### The trading terminal

A read-only, exchange-style terminal for the bot. It shows a watchlist with live marks, TradingView candles with the strategy's own Donchian/EMA overlays and every entry, exit, stop and mark line drawn on the chart. Around that sit a blotter (positions, orders, trades, journal), the equity curve, the risk guard's limits as gauges, and performance statistics.

![fastbot terminal, dark](docs/screenshots/terminal_dark.png)

**Try it in 30 seconds, without API keys.** This command serves a seeded simulation that is clearly labelled SIMULATED and never touches the exchange or `var/`:

```bash
.venv/Scripts/python.exe -m deltabot.fastbot dashboard --demo
```

Then open http://127.0.0.1:8765. `Ctrl K` opens the command palette and `?` lists the keyboard shortcuts.

| Light theme, trade blotter with realised P&L | 4h candles and the append-only event journal |
|---|---|
| ![light](docs/screenshots/terminal_light.png) | ![journal](docs/screenshots/terminal_journal.png) |

<details><summary>Phone layout</summary>

![mobile](docs/screenshots/terminal_mobile.png)

</details>

### The real run on the Delta demo exchange

These screenshots come from the night of the live run, with the first, server-rendered dashboard. That page is still served at `/lite` as a no-JavaScript fallback.

**Real demo orders and the bot's event journal.** Every order gets a client id that is journaled *before* it is sent:

![Orders, trades and events](docs/screenshots/dashboard_orders_events.jpg)

**During the live run:** a short SOLUSD position protected by an exchange-side stop (`naked = False`):

![Live position with stop](docs/screenshots/dashboard_live_position.jpg)

**The exchange it trades on:** the Delta Exchange demo, SOLUSD perpetual, 1h mark-price chart:

![Delta demo exchange](docs/screenshots/delta_demo_solusd.jpg)

**The first live test trade**, verbatim bot output (abridged):

```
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

---

## 2. How it was built: directing a team of AI agents

I didn't ask one AI to "write a trading bot". I ran it like an engineering organisation:

```mermaid
flowchart LR
    U([Me: tech lead / orchestrator]) --> QT[Senior Quant Trader agent]
    U --> SD[Senior Software Dev agent]
    QT <-- 3 rounds of debate --> SD
    QT & SD --> J{{Senior Quant Researcher<br/>JUDGE agent}}
    J -- binding plan --> T[Tester agent]
    T -- 20 testability gaps --> J
    J -- 21 CLAUDE.md specs --> B[Builder agents<br/>in parallel git worktrees]
    T -- reviews every spec --> B
    B --> P[Working prototype<br/>+ research verdict]
    U -. decisions: balance, IP, data source, scope cut .-> J
```

1. **Debate, three rounds** (`brainstorm/01` to `06`):
   - The Quant Trader and the Software Developer each wrote an opening position, rebutted each other, then co-signed a joint proposal.
   - The open disputes were stated fairly on both sides. Examples: should the exchange's Dead Man Switch be armed, given it also cancels protective stops? Post-only or IOC entries? REST or WebSocket bars?
2. **Judgement** (`07`, `10`, `12`):
   - A Quant Researcher agent ruled on every dispute from first principles.
   - It fixed the decomposition into 19 build steps and set numeric gates for every milestone.
   - Its central ruling: separate **"viable execution bot"** (provable on demo) from **"viable trading bot"** (provable only on real historical data).
3. **Test strategy** (`08`, `11`):
   - A Tester agent designed a 12-layer test pyramid: unit, property, contract, simulator, integration, chaos, replay, statistics.
   - It named 800+ binding tests, found 20 testability gaps, and later reviewed every spec.
4. **My decisions as the human in the loop** (`09`):
   - demo wallet reload rules;
   - no static IP, so the bot must fail safe when the IP changes;
   - research may read production public price history;
   - when the deadline required it, **cutting scope to a working prototype** while keeping the full design intact (`TODO_LATER.md`).
5. **Parallel build with crash-proof progress** (`BUILD_PROTOCOL.md`):
   - Each builder agent worked in its own git worktree with its own Python environment, kept a `PROGRESS.md` ledger, and committed after every small unit.
   - When the AI session limit cut two agents off mid-step, they resumed from their last checkpoint with no lost work.

**What this demonstrates.** I can turn AI agents into a reliable delivery process:
- clear roles and adversarial review;
- written specs that are binding;
- tests before code;
- safety rules the agents cannot override, such as never reading secrets or never placing orders without my approval;
- honest reporting, including the bad news.

---

## 3. The working prototype: `20_fastbot`

A compact, safety-first bot that trades the Delta Exchange **demo** through its REST API.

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

**Safety properties it keeps:**
- **Every position has an exchange-side stop.** It is reduce-only and triggered on the mark price, so a crash never leaves a position unprotected.
- **Idempotent orders.** Client order ids are written to disk before sending. Order writes are never retried blindly, and an unknown outcome is resolved by looking the order up.
- **Loss limits:**
  - −2.5% in a day blocks entries until UTC midnight;
  - −4% flattens and locks;
  - a −12% drawdown locks;
  - only a human can unlock.
  - Wallet reloads are recorded as deposits, never as profit.
- **A kill switch** (`kill --flatten`) works even when the bot is not running.
- **Dry mode is the default.** Live order writes need an explicit `--mode live`.
- **Secrets never leave `.env`, and logs redact keys and signatures.**
- **The dashboard is read-only by construction:**
  - it binds to loopback only;
  - only GET/HEAD are accepted, so any other method gets 405;
  - a foreign `Host` header gets 421, which guards against DNS rebinding;
  - the database is opened read-only;
  - a strict Content-Security-Policy allows same-origin scripts only;
  - the JSON escapes `<`, `>` and `&`;
  - static files are served from a whitelist, never from a path built out of the request.

**Strategies:**
- **S1** (default): a 1h Donchian breakout on BTCUSD/ETHUSD, implemented exactly to the frozen research spec (`00_research/S1_SPEC.md`).
- **exerciser:** 1-contract round trips on SOLUSD. It proves the order path end to end and is not meant to make money.

**Run it:**

```bash
.venv/Scripts/python.exe -m deltabot.fastbot status
.venv/Scripts/python.exe -m deltabot.fastbot run --mode dry
.venv/Scripts/python.exe -m deltabot.fastbot run --mode live --strategy exerciser
.venv/Scripts/python.exe -m deltabot.fastbot test-trade --symbol SOLUSD --yes
.venv/Scripts/python.exe -m deltabot.fastbot kill --flatten
.venv/Scripts/python.exe -m deltabot.fastbot dashboard
```

The dashboard serves http://127.0.0.1:8765. Add `--demo` to explore it with simulated data.

### The terminal's architecture

```mermaid
flowchart LR
    subgraph bot[bot process]
      RN[runner] -->|WAL| DB[(fastbot.db)]
      RN -->|atomic replace| HJ[health.json<br/>guard.json<br/>chart/*_1h.json]
    end
    subgraph srv[dashboard process: stdlib, 127.0.0.1]
      SN[build_snapshot<br/>SQLite mode=ro] --> API["GET /api/v1/snapshot<br/>ETag, 304"]
      ST["GET /assets/*<br/>whitelisted, immutable"]
    end
    DB --> SN
    HJ --> SN
    subgraph ui[browser: React + TypeScript]
      P[useSnapshot<br/>poll 2 s, 15 s hidden,<br/>backoff on errors] --> M[pure view model<br/>metrics.ts]
      M --> C[TradingView<br/>lightweight-charts]
      M --> T[blotter · risk gauges ·<br/>stats · toasts · palette]
    end
    API --> P
    ST --> ui
```

- **One JSON snapshot, one round trip.** Decimals travel as strings and are parsed only for display. An ETag that ignores the ticking clock fields means an idle bot costs the browser a `304` with an empty body.
- **The view model is pure** (`web/src/lib/metrics.ts`): unrealised P&L, stop distance, drawdown, profit factor, Donchian/EMA overlays and risk-limit usage. It is unit-tested against hand-computed tables, never against itself.
- **Nothing needs Node at runtime.** `npm run build` compiles the UI into the Python package (`fastbot/static/`, about 120 KB gzipped). The Python server just serves files.
- **Display never touches trading.** The runner writes chart bars with an atomic replace. A failed write or fetch is logged and ignored, and a test proves entries still happen when it fails.

Frontend development: `cd 20_fastbot/web; npm install; npm run dev` (it proxies to a running dashboard), then `npm test` and `npm run build`.

Setup: copy `.env.example` to `.env` and add a **demo** API key. Whitelist your IP on the key; if it isn't whitelisted, the bot prints the IP the exchange sees. Then install with `pip install -e 01_foundation -e 20_fastbot`.

---

## 4. Research: the honest part

Profit can't be proven on a demo exchange: its order book is synthetic, and demo traded prices correlate only about 0.1 with real ones. So the research agent tested S1 on **real Delta production history**:
- **History:** about 2.4 years, using the public endpoints with no key.
- **Pre-registration:** a hypothesis committed before the first trial.
- **Discipline:** every parameter variant was counted, and the final 6 months were sealed as a holdout.
- **Walk-forward:** 12 months of training, then 3 months of testing.

**Result: S1 has no demonstrated edge.** Across 151 out-of-sample trades the mean was +0.005R (t = 0.04). It did no better than the same rules run on shuffled time, and the deflated Sharpe probability was 0.24. The pipeline itself was validated: it never invented an edge in pure noise (0 false positives in 200 trials) and found a planted edge 88.5% of the time.

The research agent's own diagnosis: the price cap on entries made 72% of signals go unfilled. **It did not tune the cap after seeing the result**, because that is how backtests get overfit. Instead it reported the failure. The prototype is therefore a proven **execution** system running a strategy that is **not** proven profitable, and the README says so. A tool that reports a negative result honestly is worth more than one that flatters itself.

---

## 5. The full design: how the production bot is meant to work

The main project is specified in 19 numbered steps plus an assembly step. Each folder has a self-contained `CLAUDE.md` saying what to build, how, which exchange quirks to handle, which named tests to write first, and the numeric gate that ends the step.

```mermaid
flowchart BT
    F[01 foundation<br/>config, URL guard, Decimal, ids, clock, redacting logs] --> D[02 domain<br/>types, events, commands, contract math, fees]
    D --> J[03 journal<br/>write-ahead log, replay]
    D --> RS[04 REST<br/>signing, rate limits, errors]
    D --> WS[05 WebSocket<br/>reconnect, sequences]
    D --> MD[06 market data<br/>freshness, closed bars]
    D --> AC[07 account state]
    AC --> PF[08 portfolio<br/>PnL with GST + funding, deposits]
    PF --> RC[09 reconciler]
    PF --> RK[10 risk + sizer]
    PF --> SF[11 safety<br/>24 permission predicates, KillState,<br/>naked-position rule, watchdog]
    D --> SIM[12 simulated exchange]
    RK & SF & SIM & J --> EX[13 execution / OMS<br/>stops only tighten, UNKNOWN handling]
    MD --> ST[14 strategy S1]
    EX & ST & RC --> EN[15 deterministic engine<br/>Engine.handle event -> commands]
    EN --> BT[16 backtest<br/>same engine, simulated exchange]
    EN --> MO[17 monitoring<br/>alerts, reports, TradeWhy, acceptance]
    MO --> DB[18 dashboard]
    BT & MO & DB --> OR[99 orchestration<br/>9 integration slices, 16 chaos scenarios]
```

**Core principles** (from the judge's plan):
- **Actions go out by REST, state comes in by WebSocket, and REST reconciles the two.** The exchange is the source of truth.
- **One pure, deterministic core.** `Engine.handle(event) -> commands` runs the same code live, in paper trading, in replay and in backtest. Replaying the journal must give a byte-identical command stream.
- **Fail closed.** The bot starts HALTED and becomes RUNNING only when every health check is green.
- **Order of priorities:** never die → know your state → control costs → then edge.
- **Two verdicts, never blurred:**
  - "viable execution bot", proven on demo and in chaos tests;
  - "viable trading bot", proven only out-of-sample on real history.

**Chaos testing in the plan:** killing the process mid-order, dropping the WebSocket during a fill, a storm of rate-limit errors, a clock jump, laptop sleep, duplicate and out-of-order events, and exchange maintenance. After a crash with a position open, the stop must be confirmed or re-placed within 15 s, with zero duplicate entries.

**Release ladder:**

| Rung | Duration | Requirement |
|---|---|---|
| M8 paper | 14 days | 100% decision parity with the backtest |
| M9 one contract | 28 days | ≥ 30 round trips, 100% protection coverage, 0 duplicate orders, cash ledger reconciled to 1e-6 |
| M10 full demo size | — | Requires both verdicts |

---

## 6. From prototype to full bot: the improved version

| Prototype today (`20_fastbot`) | Improved version (full design) |
|---|---|
| REST polling every 15 s | WebSocket streams with heartbeat, sequence-gap detection and reconnect, plus REST reconciliation |
| Simple SQLite log | Write-ahead journal with deterministic, byte-identical replay |
| Sizer + daily loss guard | 24-predicate permission evaluator, exposure and liquidation-distance checks, runaway-order guard, unknown-error-code policy |
| Stop placed right after the fill | Order manager state machine, StopManager, UNKNOWN-outcome resolution, optional maker chase |
| Kill CLI | Kill CLI, a separate watchdog process, Dead Man Switch policy, supervisor restarts |
| No simulator | Simulated exchange shared by the tests, chaos runs and backtests |
| Unit + fake-exchange tests | 800+ named tests, mutation testing, 16 chaos scenarios, replay checks |
| S1 (no proven edge) | A judge-led scope review: new strategies pre-registered and walk-forward tested before any trading |
| Read-only trading terminal | Full dashboard: TradeWhy chain per trade, deposit-neutral equity, alerts, milestone progress |

The route there is already planned. `BUILD_STATE.md` resumes the full build at wave 2, and `TODO_LATER.md` lists every deferred item. Each finished step replaces the matching simplified piece of the prototype.

---

## 7. Repository map

| Path | What is inside |
|---|---|
| `20_fastbot/` | **The working prototype** (exchange client, strategy, risk, runner, journal, CLI, dashboard) with 156 tests |
| `20_fastbot/web/` | The trading terminal's source: React 18, TypeScript (strict), Vite, TradingView lightweight-charts, Vitest |
| `01_foundation/` | Built step: config with a demo-only URL guard, Decimal utilities, client-order-id generator, clock, redacting logs, toolchain |
| `00_research/` | Data pipeline, quality checks, frozen S1 spec, walk-forward, statistics, reports |
| `02_domain/` … `18_dashboard/`, `99_orchestration/` | The full production design, one buildable spec per step |
| `testkit/` | Spec for shared test tooling: fake clocks, payload library, chaos tools, safety assertions |
| `brainstorm/` | The complete agent record: openings, rebuttals, joint proposal, judge's plan, test strategy, reviews |
| `CLAUDE.md` | Master index: step map, parallelism graph, conventions, gates |
| `BUILD_PROTOCOL.md`, `BUILD_STATE.md` | How agents build in parallel and resume after interruption, and where the build stands |
| `TODO_LATER.md` | Everything deferred by the deadline scope cut |
| `DELTA_DEMO_BOT_REFERENCE.md` | Exchange reference: endpoints, signing, errors, rate limits, and test-verified quirks |
| `exchange_tests/` | The live tests that verified the exchange's real behaviour |

---

**Disclaimer.** This trades only on Delta Exchange's **demo/testnet** with virtual funds. It is an engineering project, not financial advice, and the strategy has no demonstrated edge. Do not use it with real money.
