"""Generate the README diagrams as self-contained SVGs (no fonts, scripts or external refs).

    python docs/diagrams/build.py

One small design system: a dark card canvas, cards with a coloured accent bar, pill labels sitting on connectors,
dashed lines for feedback or optional paths. Every coordinate is explicit so the layout is reviewable.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent

BG, PANEL, LINE, LINE2 = "#0d1117", "#161b22", "#30363d", "#21262d"
TEXT, MUTED, DIM = "#e6edf3", "#8b949e", "#6e7681"
BLUE, GREEN, AMBER, RED, PURPLE, TEAL, GREY = "#58a6ff", "#3fb950", "#d29922", "#f85149", "#a371f7", "#39c5cf", "#8b949e"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"


class Svg:
    def __init__(self, w: int, h: int, eyebrow: str, title: str) -> None:
        self.w, self.h = w, h
        self.parts: list[str] = []
        self.top: list[str] = []  # drawn last (pills over lines)
        self.text(32, 40, eyebrow, 12, BLUE, weight=700, spacing=0.8)
        self.text(32, 67, title, 21, TEXT, weight=700)
        self.parts.append(f'<line x1="32" y1="86" x2="{w - 32}" y2="86" stroke="{LINE2}"/>')

    # -------------------------------------------------------------------------------------------- primitives
    def text(self, x: float, y: float, s: str, size: float = 13, fill: str = TEXT, *, weight: int = 400,
             anchor: str = "start", mono: bool = False, spacing: float = 0, layer: list[str] | None = None) -> None:
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        (self.parts if layer is None else layer).append(
            f'<text x="{x}" y="{y}" font-family="{MONO if mono else SANS}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{ls}>{escape(s)}</text>')

    def card(self, x: float, y: float, w: float, h: float, accent: str, title: str, lines: list[str] = (),
             *, badge: tuple[str, str] | None = None, mono_title: bool = False, size: float = 15) -> None:
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{PANEL}" stroke="{LINE}"/>')
        self.parts.append(f'<rect x="{x}" y="{y + 10}" width="3.5" height="{h - 20}" rx="1.75" fill="{accent}"/>')
        n = len(lines)
        block = size + 4 + n * 18
        ty = y + (h - block) / 2 + size
        self.text(x + w / 2, ty, title, size, TEXT, weight=700, anchor="middle", mono=mono_title)
        for i, ln in enumerate(lines):
            self.text(x + w / 2, ty + 22 + i * 18, ln, 12.5, MUTED, anchor="middle")
        if badge:
            label, color = badge
            bw = len(label) * 7 + 18
            self.pill(x + w - bw / 2 - 12, y, label, color, mono=True)

    def pill(self, cx: float, cy: float, label: str, color: str, *, mono: bool = False, fill: str = BG) -> None:
        w = len(label) * (7 if mono else 6.6) + 20
        self.top.append(f'<rect x="{cx - w / 2}" y="{cy - 10}" width="{w}" height="20" rx="10" fill="{fill}" '
                        f'stroke="{color}" stroke-opacity="0.7"/>')
        self.text(cx, cy + 4, label, 11, color, weight=600, anchor="middle", mono=mono, layer=self.top)

    def path(self, pts: list[tuple[float, float]], color: str = GREY, *, dashed: bool = False, head: bool = True,
             tail: bool = False, width: float = 1.6) -> None:
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        mid = self._marker(color)
        dash = ' stroke-dasharray="5 5"' if dashed else ""
        me = f' marker-end="url(#{mid})"' if head else ""
        ms = f' marker-start="url(#{mid}s)"' if tail else ""
        self.parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" '
                          f'stroke-linejoin="round"{dash}{me}{ms}/>')

    _markers: dict[str, str]

    def _marker(self, color: str) -> str:
        if not hasattr(self, "_markers"):
            self._markers = {}
        if color not in self._markers:
            self._markers[color] = f"a{len(self._markers)}"
        return self._markers[color]

    def group(self, x: float, y: float, w: float, h: float, label: str, color: str) -> None:
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{color}" fill-opacity="0.04" '
                          f'stroke="{color}" stroke-opacity="0.55" stroke-dasharray="6 5"/>')
        self.text(x + 18, y + 26, label, 11.5, color, weight=700, spacing=0.6)

    def footer(self, s: str) -> None:
        self.text(self.w / 2, self.h - 24, s, 12.5, DIM, anchor="middle")

    def save(self, name: str) -> None:
        defs = []
        for color, mid in getattr(self, "_markers", {}).items():
            defs.append(f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                        f'orient="auto"><path d="M0,1 L9,5 L0,9 z" fill="{color}"/></marker>')
            defs.append(f'<marker id="{mid}s" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" '
                        f'orient="auto"><path d="M10,1 L1,5 L10,9 z" fill="{color}"/></marker>')
        grid = ('<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">'
                f'<path d="M32 0 L0 0 0 32" fill="none" stroke="{TEXT}" stroke-opacity="0.025"/></pattern>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
               f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{escape(name)}">'
               f'<defs>{grid}{"".join(defs)}</defs>'
               f'<rect x="0.5" y="0.5" width="{self.w - 1}" height="{self.h - 1}" rx="14" fill="{BG}" stroke="{LINE}"/>'
               f'<rect x="1" y="1" width="{self.w - 2}" height="{self.h - 2}" rx="14" fill="url(#grid)"/>'
               + "".join(self.parts) + "".join(self.top) + "</svg>\n")
        (OUT / f"{name}.svg").write_bytes(svg.encode("utf-8"))  # bytes: LF on every OS


# ================================================================================================ how it was built
def how_it_was_built() -> None:
    s = Svg(1280, 600, "HOW IT WAS BUILT", "A panel of AI agents, run like an engineering organisation")
    s.parts.append(f'<rect x="32" y="108" width="1216" height="64" rx="10" fill="{PURPLE}" fill-opacity="0.05" '
                   f'stroke="{PURPLE}" stroke-opacity="0.75" stroke-dasharray="6 5"/>')
    s.text(56, 133, "HUMAN TECH LEAD", 11.5, PURPLE, weight=700, spacing=0.6)
    s.text(56, 157, "Sets goals · staffs the panel · makes the calls on balance, IP and data source · enforces safety "
                    "rules · cuts scope against the deadline", 13.5, TEXT)
    for x, label in ((140, "01 DEBATE"), (390, "02 JUDGEMENT"), (640, "03 VERIFICATION"), (890, "04 PROTOTYPE BUILD"),
                     (1140, "05 DELIVERY")):
        s.path([(x, 172), (x, 196)], PURPLE, dashed=True, head=False, width=1.2)
        s.text(x, 216, label, 11.5, MUTED, weight=700, anchor="middle", spacing=0.6)

    # 01 debate
    s.card(32, 240, 216, 92, GREEN, "Quant Trader", ["strategy, risk framework,", "validation ladder"])
    s.card(32, 396, 216, 92, BLUE, "Software Developer", ["deterministic core,", "layers, failure modes"])
    s.path([(110, 334), (110, 392)])
    s.path([(170, 394), (170, 336)])
    s.pill(140, 364, "3 rounds", MUTED)
    s.path([(248, 286), (265, 286), (265, 344), (280, 344)])
    s.path([(248, 442), (265, 442), (265, 384), (280, 384)])

    # 02 judgement / 03 verification
    s.card(282, 300, 216, 128, AMBER, "Judge", ["Senior Quant Researcher", "rules every dispute,",
                                                 "19 build steps,", "numeric gates"], badge=("binding", AMBER))
    s.path([(498, 364), (530, 364)], BLUE)
    s.pill(514, 340, "plan", BLUE)
    s.card(532, 300, 216, 128, RED, "Tester", ["12-layer test pyramid,", "800+ named tests,",
                                               "reviews every spec"])
    s.path([(640, 428), (640, 474), (390, 474), (390, 432)], RED, dashed=True)
    s.pill(515, 474, "20 testability gaps", RED)

    # 04 prototype build: the deadline cut, three builder agents on separate files of 20_fastbot
    s.path([(748, 364), (765, 364), (765, 290), (780, 290)], BLUE, head=True)
    s.path([(765, 364), (780, 364)], BLUE)
    s.path([(765, 364), (765, 438), (780, 438)], BLUE)
    for y, (who, what) in ((256, ("Builder A", "signed REST exchange client")),
                           (330, ("Builder B", "S1 strategy · sizer · loss guard")),
                           (404, ("Builder C", "runner · journal · CLI · UI"))):
        s.card(782, y, 216, 68, TEAL, who, [what], size=14)
    s.pill(890, 498, "fastbot spec · parallel · commit per unit", TEAL)

    # 05 delivery
    for y in (290, 364, 438):
        s.path([(998, y), (1014, y)], GREY, head=False)
    s.path([(1014, 290), (1014, 438)], GREY, head=False)
    s.path([(1014, 306), (1030, 306)], GREEN)
    s.card(1032, 256, 216, 100, GREEN, "Working prototype", ["fastbot: real orders on the", "Delta demo, stop-protected"],
           badge=("shipped", GREEN))
    s.card(1032, 384, 216, 100, BLUE, "Full-bot blueprint", ["19 steps specified:", "1 built, 1 in progress"],
           badge=("in progress", BLUE))
    s.path([(700, 428), (700, 540), (1140, 540), (1140, 488)], BLUE, dashed=True)
    s.pill(920, 540, "21 CLAUDE.md specs", BLUE, mono=True)

    s.footer("68,000 words of debate and rulings in brainstorm/ · the deadline cut built the prototype first; "
             "the full bot resumes from BUILD_STATE.md")
    s.save("how_it_was_built")


# ================================================================================================ architecture
def architecture() -> None:
    s = Svg(1280, 600, "ARCHITECTURE", "The bot trades. The dashboard only reads: the bot's files and the live public market")
    s.group(32, 108, 360, 400, "BOT PROCESS · WRITES", GREEN)
    s.group(460, 108, 360, 400, "DASHBOARD PROCESS · 127.0.0.1 · GET ONLY", AMBER)
    s.group(888, 108, 360, 400, "BROWSER · REACT + TYPESCRIPT", BLUE)

    # bot
    s.card(52, 148, 320, 64, GREY, "Delta demo exchange", ["testnet · real order path"])
    s.path([(212, 214), (212, 250)], GREY, tail=True)
    s.pill(212, 232, "signed REST", MUTED)
    s.card(52, 252, 320, 76, GREEN, "Runner · 15 s loop", ["reconcile · protect · guard · trade"])
    s.path([(132, 330), (132, 382)], TEAL)
    s.path([(292, 330), (292, 382)], TEAL)
    s.pill(132, 356, "WAL", TEAL, mono=True)
    s.pill(292, 356, "atomic replace", TEAL)
    s.card(52, 384, 152, 96, TEAL, "fastbot.db", ["events · orders", "trades · equity"], mono_title=True, size=13.5)
    s.card(220, 384, 152, 96, TEAL, "*.json files", ["health · guard", "chart/*_1h"], mono_title=True, size=13.5)

    # dashboard
    s.card(480, 148, 320, 64, GREY, "Market proxy", ["tickers · candles · book · trades · cached"])
    s.path([(372, 180), (478, 180)], GREY)
    s.pill(425, 160, "public GET", MUTED)
    s.text(425, 200, "no keys", 11, DIM, anchor="middle")
    s.card(480, 252, 320, 76, AMBER, "build_snapshot()", ["SQLite mode=ro · decimals as strings"],
           mono_title=True)
    s.path([(372, 432), (420, 432), (420, 290), (478, 290)], AMBER)
    s.pill(420, 360, "read-only", AMBER)
    s.path([(640, 330), (640, 382)], AMBER)
    s.card(480, 384, 320, 96, BLUE, "GET /api/v1/snapshot", ["one JSON document per poll", "ETag → 304 when idle"],
           mono_title=True)

    # browser
    s.path([(800, 166), (906, 166)], GREY)
    s.pill(844, 146, "3 s", MUTED, mono=True)
    s.path([(800, 432), (852, 432), (852, 196), (906, 196)], BLUE)
    s.pill(852, 306, "JSON", BLUE, mono=True)
    s.card(908, 148, 320, 64, BLUE, "Poller", ["2 s visible · 15 s hidden · backoff"])
    s.path([(1068, 214), (1068, 250)], PURPLE)
    s.card(908, 252, 320, 76, PURPLE, "Pure view model", ["P&L · stops · drawdown · unit-tested"])
    s.path([(988, 330), (988, 382)], GREEN)
    s.path([(1148, 330), (1148, 382)], GREEN)
    s.card(908, 384, 152, 96, GREEN, "Charts", ["TradingView", "candles + overlays"])
    s.card(1076, 384, 152, 96, GREEN, "Panels", ["blotter · gauges", "stats · palette"])

    s.pill(640, 536, "no write route · non-GET → 405 · foreign Host → 421 · strict CSP · demo hosts only", RED)
    s.footer("~120 KB gzipped UI compiled into the Python package · no Node.js at runtime · display can never "
             "block trading")
    s.save("architecture")


# ================================================================================================ trading loop
def trading_loop() -> None:
    s = Svg(1280, 560, "THE TRADING LOOP", "Every 15 seconds, per symbol: protect first, then trade")
    xs = [32, 242, 452, 662, 872, 1082]
    y, w, h = 130, 180, 104
    cards = [
        (BLUE, "Reconcile", ["mark, position and", "open orders from REST"]),
        (AMBER, "Stop present?", ["every position needs", "a reduce-only stop"]),
        (AMBER, "Loss guard", ["day P&L and drawdown", "vs. hard limits"]),
        (AMBER, "New closed 1h bar?", ["MARK candles,", "close + 30 s"]),
        (GREEN, "S1 signal + size", ["breakout · regime · vol", "0.75% risk, round down"]),
        (PURPLE, "Journal, then send", ["cid on disk first, then", "IOC entry + stop"]),
    ]
    for x, (acc, t, ln) in zip(xs, cards, strict=True):
        s.card(x, y, w, h, acc, t, ln, size=14.5)
    for i in range(1, len(xs)):  # the happy path; each card's question is answered "yes" to move right
        s.path([(xs[i - 1] + w, y + h / 2), (xs[i] - 2, y + h / 2)], GREY)
    s.text((xs[0] + xs[5] + w) / 2, y - 14, "happy path → protected, within limits, bar closed, signal → order",
           11.5, DIM, anchor="middle")

    yb, hb = 316, 96
    below = [
        (1, RED, "Re-place the stop", ["or flatten within 15 s", "(logged CRITICAL)"], "missing"),
        (2, RED, "Cancel all + flatten", ["LOCKED until a human", "runs kill --unlock"], "LOCKED"),
        (3, BLUE, "Trail + exit check", ["stop only ever tightens;", "Donchian · regime · max hold"], "in position"),
        (5, TEAL, "Write health", ["health.json + equity point", "for the dashboard"], "always"),
    ]
    for i, acc, t, ln, lab in below:
        x = xs[i]
        s.card(x, yb, w, hb, acc, t, ln, size=14.5)
        s.path([(x + w / 2, y + h), (x + w / 2, yb - 2)], acc)
        s.pill(x + w / 2, (y + h + yb) / 2, lab, acc)

    # back to the start of the loop
    s.path([(xs[5] + w / 2, yb + hb), (xs[5] + w / 2, 460), (xs[0] + w / 2, 460), (xs[0] + w / 2, y + h + 2)],
           GREY, dashed=True)
    s.pill(652, 460, "sleep until the next 15 s tick", MUTED)
    s.footer("dry mode (default) runs every step except the order write · writes are never auto-retried · "
             "an unknown outcome is resolved by client id")
    s.save("trading_loop")


# ================================================================================================ production design
def production_design() -> None:
    s = Svg(1280, 768, "THE FULL BOT · WHERE IT STANDS", "19 build steps, layered so every arrow points down: "
                                                         "1 built, 1 in progress, 17 specified")
    rows = [
        ("ASSEMBLY", PURPLE, [("99 orchestration", "wiring · supervision · 16 chaos runs")]),
        ("OUTPUTS", BLUE, [("16 backtest", "same engine, simulated fills"), ("17 monitoring", "alerts · TradeWhy"),
                           ("18 dashboard", "read-only, own process"), ("00 research", "data · S1 spec · walk-forward")]),
        ("CORE", AMBER, [("15 engine", "Engine.handle(event) → commands")]),
        ("DECISIONS", RED, [("10 risk", "sizer · runaway guard"), ("11 safety", "24 predicates · KillState"),
                            ("13 execution", "OMS · stops only tighten"), ("14 strategy", "S1 per frozen spec")]),
        ("STATE", GREEN, [("06 market data", "freshness · closed bars"), ("07 account", "orders · positions · fills"),
                          ("08 portfolio", "PnL · fees · deposits"), ("09 reconciler", "local vs REST repair")]),
        ("ADAPTERS", TEAL, [("03 journal", "write-ahead · replay"), ("04 REST", "signing · rate limiter"),
                            ("05 WebSocket", "lifecycle · sequences"), ("12 sim", "simulated exchange")]),
        ("FOUNDATION", GREY, [("01 foundation", "config guard · Decimal · ids"),
                              ("02 domain", "types · ports · contract math")]),
    ]
    status = {"01 foundation": ("built", GREEN), "00 research": ("R1 · R3 · prelim R2", AMBER)}
    x0, cw, gap, rh, top = 216, 246, 16, 80, 112
    for r, (label, color, cards) in enumerate(rows):
        y = top + r * rh
        s.text(32, y + 36, label, 11.5, color, weight=700, spacing=0.6)
        n = len(cards)
        total = n * cw + (n - 1) * gap
        start = x0 + (4 * cw + 3 * gap - total) / 2
        for i, (t, sub) in enumerate(cards):
            badge = status.get(t)
            if badge is None:
                s.parts.append('<g opacity="0.5">')
            s.card(start + i * (cw + gap), y, cw, 60, color, t, [sub], size=14, badge=badge)
            if badge is None:
                s.parts.append("</g>")
    s.path([(162, top + 10), (162, top + 6 * rh + 50)], DIM, width=1.4)
    s.pill(162, top + 2 * rh + 70, "depends on", MUTED)
    ly = top + 7 * rh + 18
    s.pill(470, ly, "built", GREEN, mono=True)
    s.pill(640, ly, "partly done", AMBER, mono=True)
    s.parts.append(f'<rect x="752" y="{ly - 10}" width="150" height="20" rx="10" fill="{PANEL}" stroke="{LINE}" '
                   'opacity="0.6"/>')
    s.text(827, ly + 4, "specified, not built", 11, MUTED, weight=600, anchor="middle")
    s.text(1248, ly + 4, "the prototype (20_fastbot) stands in for steps 02–18 today", 12, DIM, anchor="end")
    s.footer("one pure core: the same Engine.handle runs live, paper, replay and backtest · fail closed · "
             "never die → know your state → control costs → edge")
    s.save("production_design")


# ================================================================================================ research pipeline
def research_pipeline() -> None:
    s = Svg(1280, 520, "HOW THE STRATEGY WAS TESTED", "Pre-registered, walk-forward, with the pipeline itself "
                                                       "tested for false positives")
    top = [
        (BLUE, "1 · Real data", ["Delta production public candles", "BTC from Dec 2023, ETH from Feb 2024"]),
        (TEAL, "2 · Choose the series", ["demo vs prod LTP corr 0.12 / 0.003", "→ use MARK (0.96) + funding"]),
        (PURPLE, "3 · Seal a holdout", ["everything from 26 May 2026", "hash-sealed, never opened"]),
        (AMBER, "4 · Pre-register", ["H0: mean net R ≤ 0 · 9 variants", "reject only if t ≥ 2 on ≥ 100 trades"]),
    ]
    xs, w, y1, h = [32, 344, 656, 968], 280, 116, 108
    for x, (acc, t, ln) in zip(xs, top, strict=True):
        s.card(x, y1, w, h, acc, t, ln, size=14.5)
    for i in range(1, 4):
        s.path([(xs[i - 1] + w, y1 + h / 2), (xs[i] - 2, y1 + h / 2)], GREY)
    bottom = [
        (GREEN, "5 · Walk-forward", ["12-month train → 3-month test, 6 windows", "taker fees + 2 bp slippage + funding"]),
        (BLUE, "6 · Test the test", ["0 / 200 false edges in pure noise", "88.5% of planted edges found"]),
        (RED, "7 · Verdict: no edge", ["151 trades · +0.005R · t = 0.04", "not tuned afterwards: reported"]),
    ]
    xb, wb, y2 = [32, 455, 878], 370, 300
    for x, (acc, t, ln) in zip(xb, bottom, strict=True):
        s.card(x, y2, wb, h, acc, t, ln, size=14.5, badge=("FAIL", RED) if t.startswith("7") else None)
    for i in range(1, 3):
        s.path([(xb[i - 1] + wb, y2 + h / 2), (xb[i] - 2, y2 + h / 2)], GREY)
    s.path([(xs[3] + w / 2, y1 + h), (xs[3] + w / 2, 262), (xb[0] + wb / 2, 262), (xb[0] + wb / 2, y2 - 2)], GREY)
    s.pill(640, 262, "frozen spec hash 4a05a047…", MUTED, mono=True)
    s.text(640, 446, "Every variant ever run is counted in trials.jsonl (N = 9), so the Deflated Sharpe "
                     "accounts for the search.", 12.5, MUTED, anchor="middle")
    s.footer("Source: 00_research/HYPOTHESIS.md · reports/R1_demo_vs_prod.md · reports/R2_preliminary.md")
    s.save("research_pipeline")


# ================================================================================================ backtest charts
RESEARCH = OUT.parents[1] / "00_research" / "reports"
WINDOWS = ["2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01", "2026-01-01", "2026-04-01"]
SELECTED = ["48, 3.0", "48, 3.0", "96, 3.0", "96, 3.0", "96, 3.0", "24, 3.0"]
HOLDOUT = "2026-05-26"


def _epoch(day: str) -> int:
    from datetime import UTC, datetime
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp())


def _trades() -> list[dict]:
    import csv
    with (RESEARCH / "R2_oos_trades.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    rows.sort(key=lambda r: int(r["exit_time"]))
    return rows


def _fmt_r(v: float) -> str:
    return f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v):.2f}R"


def backtest_equity() -> None:
    rows = _trades()
    s = Svg(1280, 520, "BACKTEST · OUT OF SAMPLE", "151 walk-forward trades: an early edge that decayed to nothing")
    px0, px1, py0, py1 = 88, 1236, 150, 420
    t0, t1 = _epoch(WINDOWS[0]), _epoch(HOLDOUT)
    series: dict[str, list[tuple[int, float]]] = {"ALL": [(t0, 0.0)], "BTCUSD": [(t0, 0.0)], "ETHUSD": [(t0, 0.0)]}
    acc = {"ALL": 0.0, "BTCUSD": 0.0, "ETHUSD": 0.0}
    for r in rows:
        t, v = int(r["exit_time"]), float(r["r"])
        for k in ("ALL", r["symbol"]):
            acc[k] += v
            series[k].append((t, acc[k]))
    ys = [v for pts in series.values() for _, v in pts]
    lo, hi = min(ys), max(ys)
    lo, hi = (int(lo // 5) - 1) * 5, (int(hi // 5) + 1) * 5

    def X(t: float) -> float:
        return px0 + (t - t0) / (t1 - t0) * (px1 - px0)

    def Y(v: float) -> float:
        return py1 - (v - lo) / (hi - lo) * (py1 - py0)

    bounds = [_epoch(w) for w in WINDOWS] + [t1]
    for i in range(6):
        a, b = X(bounds[i]), X(bounds[i + 1])
        win = [float(r["r"]) for r in rows if r["window"] == WINDOWS[i]]
        mean = sum(win) / len(win)
        col = GREEN if mean > 0 else RED
        if i % 2 == 0:
            s.parts.append(f'<rect x="{a}" y="{py0 - 34}" width="{b - a}" height="{py1 - py0 + 34}" '
                           f'fill="{TEXT}" fill-opacity="0.025"/>')
        s.text((a + b) / 2, py0 - 20, f"Q{(i % 4) + 1} {WINDOWS[i][:4]} · ({SELECTED[i]})", 11, MUTED, anchor="middle")
        s.text((a + b) / 2, py0 - 5, f"mean {_fmt_r(mean)} · {len(win)} trades", 11.5, col, weight=600, anchor="middle")
    for v in range(lo, hi + 1, 5):
        y = Y(v)
        s.parts.append(f'<line x1="{px0}" y1="{y}" x2="{px1}" y2="{y}" stroke="{TEXT}" '
                       f'stroke-opacity="{0.22 if v == 0 else 0.06}"{"" if v == 0 else " stroke-dasharray=\"3 4\""}/>')
        s.text(px0 - 10, y + 4, f"{v:+d}R" if v else "0R", 11, MUTED, anchor="end", mono=True)
    for i, b in enumerate(bounds[1:-1]):
        s.parts.append(f'<line x1="{X(b)}" y1="{py0 - 34}" x2="{X(b)}" y2="{py1}" stroke="{LINE}"/>')
    for i, w in enumerate(WINDOWS):
        s.text(X(_epoch(w)), py1 + 20, w[:7], 11, DIM, anchor="middle" if i else "start", mono=True)
    s.text(px1, py1 + 20, "holdout →", 11, PURPLE, anchor="end", mono=True)

    def line(pts: list[tuple[int, float]], color: str, width: float, opacity: float = 1) -> None:
        d = "M" + " L".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in pts)
        s.parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" '
                       f'stroke-opacity="{opacity}" stroke-linejoin="round"/>')

    allpts = series["ALL"]
    area = ("M" + " L".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in allpts)
            + f" L{X(allpts[-1][0]):.1f},{Y(0):.1f} L{X(allpts[0][0]):.1f},{Y(0):.1f} Z")
    s.parts.append(f'<path d="{area}" fill="{BLUE}" fill-opacity="0.08"/>')
    line(series["BTCUSD"], AMBER, 1.4, 0.75)
    line(series["ETHUSD"], PURPLE, 1.4, 0.75)
    line(allpts, BLUE, 2.4)
    peak = max(allpts, key=lambda p: p[1])
    s.parts.append(f'<circle cx="{X(peak[0])}" cy="{Y(peak[1])}" r="4" fill="{GREEN}"/>')
    s.text(X(peak[0]) - 10, Y(peak[1]) + 4, f"peak {_fmt_r(peak[1])}", 11.5, GREEN, weight=600, anchor="end")
    end = allpts[-1]
    s.parts.append(f'<circle cx="{X(end[0])}" cy="{Y(end[1])}" r="4" fill="{BLUE}"/>')
    s.text(X(end[0]) - 10, Y(end[1]) + 22, f"{_fmt_r(end[1])} after 151 trades", 11.5, BLUE, weight=600, anchor="end")
    lx = px0 + 12
    for i, (lab, col) in enumerate((("pooled", BLUE), ("BTCUSD", AMBER), ("ETHUSD", PURPLE))):
        x = lx + i * 110
        s.parts.append(f'<line x1="{x}" y1="{py1 - 14}" x2="{x + 18}" y2="{py1 - 14}" stroke="{col}" stroke-width="2.4"/>')
        s.text(x + 24, py1 - 10, lab, 11.5, TEXT)
    s.footer("cumulative net R (net PnL ÷ initial risk) · taker fees, 2 bp slippage, gap stops and funding included · "
             "params re-selected each window from the train year")
    s.save("backtest_equity")


def backtest_breakdown() -> None:
    import json
    rows = _trades()
    rep = json.loads((RESEARCH / "R2_preliminary.json").read_text(encoding="utf-8"))
    s = Svg(1280, 470, "BACKTEST · WHERE THE RESULT COMES FROM", "Big winners are rare, most trades stop out, "
                                                               "and the windows disagree in sign")
    # left: mean R per test window
    lx0, lx1, ty, by = 72, 600, 150, 380
    means = []
    for w in WINDOWS:
        win = [float(r["r"]) for r in rows if r["window"] == w]
        means.append(sum(win) / len(win))
    m = 0.6
    zero = ty + (by - ty) / 2

    def ly(v: float) -> float:
        return zero - v / m * (by - ty) / 2

    s.text(lx0, 126, "Mean net R per test window", 13, TEXT, weight=700)
    for v in (-0.6, -0.3, 0.0, 0.3, 0.6):
        s.parts.append(f'<line x1="{lx0}" y1="{ly(v)}" x2="{lx1}" y2="{ly(v)}" stroke="{TEXT}" '
                       f'stroke-opacity="{0.22 if v == 0 else 0.06}"/>')
        s.text(lx0 - 8, ly(v) + 4, f"{v:+.1f}" if v else "0", 11, MUTED, anchor="end", mono=True)
    bw = (lx1 - lx0) / 6
    for i, v in enumerate(means):
        x = lx0 + i * bw + bw * 0.2
        col = GREEN if v > 0 else RED
        y, hgt = (ly(v), zero - ly(v)) if v > 0 else (zero, ly(v) - zero)
        s.parts.append(f'<rect x="{x}" y="{y}" width="{bw * 0.6}" height="{max(hgt, 1)}" rx="3" fill="{col}" '
                       'fill-opacity="0.85"/>')
        s.text(x + bw * 0.3, (y - 6) if v > 0 else (y + hgt + 15), _fmt_r(v), 11.5, col, weight=600, anchor="middle")
        s.text(x + bw * 0.3, by + 22, WINDOWS[i][:7], 11, DIM, anchor="middle", mono=True)

    # right: distribution of trade R
    rx0, rx1 = 700, 1236
    s.text(rx0, 126, "Distribution of the 151 trade outcomes", 13, TEXT, weight=700)
    edges = [-1.25 + 0.25 * i for i in range(18)]  # -1.25 .. 3.0, last bin is 3R+
    counts = [0] * len(edges)
    for r in rows:
        v = float(r["r"])
        k = min(len(edges) - 1, max(0, int((v + 1.25) // 0.25)))
        counts[k] += 1
    cmax = max(counts)
    bw2 = (rx1 - rx0) / len(edges)
    for i, c in enumerate(counts):
        x = rx0 + i * bw2
        hgt = c / cmax * (by - ty)
        col = RED if edges[i] < 0 else GREEN
        s.parts.append(f'<rect x="{x + 2}" y="{by - hgt}" width="{bw2 - 4}" height="{hgt}" rx="2" fill="{col}" '
                       'fill-opacity="0.8"/>')
        if c:
            s.text(x + bw2 / 2, by - hgt - 5, str(c), 10.5, MUTED, anchor="middle", mono=True)
    for i, e in enumerate(edges):
        if e == int(e) and e < 3:
            s.text(rx0 + i * bw2, by + 22, f"{int(e):+d}R" if e else "0R", 11, DIM, anchor="middle", mono=True)
    s.text(rx1, by + 22, "3R+", 11, DIM, anchor="end", mono=True)
    s.parts.append(f'<line x1="{rx0}" y1="{by}" x2="{rx1}" y2="{by}" stroke="{LINE}"/>')
    wins = sum(1 for r in rows if float(r["r"]) > 0)
    c1 = rep["costs_1.0"]
    s.text(rx1, 150, f"win rate {wins / len(rows):.0%} · 144 of 151 exits by stop", 12, MUTED, anchor="end")
    s.text(rx1, 168, f"90% CI of the mean: [{c1['bootstrap_mean_r_90ci']['lo']:+.2f}R, "
                     f"{c1['bootstrap_mean_r_90ci']['hi']:+.2f}R]", 12, MUTED, anchor="end")
    s.footer("A mean of +0.005R with t = 0.04: the long right tail is real, but too rare to pay for the stop-outs "
             "after costs")
    s.save("backtest_breakdown")


def backtest_scorecard() -> None:
    s = Svg(1280, 300, "BACKTEST · THE NUMBERS THAT DECIDED IT", "Is the result real, or could noise produce it?")
    tiles = [
        ("+0.005R", "mean net R per trade", "needed > 0 with t ≥ 2.0", RED, "t = 0.04"),
        ("0.03", "out-of-sample Sharpe", "needed ≥ 0.5 (in-sample 0.61)", RED, "decayed"),
        ("p = 0.48", "vs. shuffled time", "real series ≈ random order", RED, "no timing edge"),
        ("0.24", "Deflated Sharpe prob.", "after 9 counted variants", RED, "not significant"),
        ("0 / 200", "false edges in noise", "the pipeline can't invent one", GREEN, "trustworthy"),
        ("88.5%", "planted edges found", "it would have seen a real one", GREEN, "has power"),
    ]
    w, gap, y = 192, 12.8, 112
    for i, (big, k, sub, col, tag) in enumerate(tiles):
        x = 32 + i * (w + gap)
        s.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="138" rx="10" fill="{PANEL}" stroke="{LINE}"/>')
        s.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="3" rx="1.5" fill="{col}"/>')
        s.text(x + 16, y + 46, big, 26, col, weight=700)
        s.text(x + 16, y + 74, k, 12.5, TEXT, weight=600)
        s.text(x + 16, y + 94, sub, 11.5, MUTED)
        s.pill(x + 16 + (len(tag) * 6.6 + 20) / 2, y + 118, tag, col)
    s.footer("Four tests say the strategy has no edge; two say the testing pipeline is sound. "
             "Both are needed to trust a negative result.")
    s.save("backtest_scorecard")


if __name__ == "__main__":
    how_it_was_built()
    architecture()
    trading_loop()
    production_design()
    research_pipeline()
    backtest_equity()
    backtest_breakdown()
    backtest_scorecard()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.svg"))))
