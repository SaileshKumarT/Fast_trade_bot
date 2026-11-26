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
    for x, label in ((140, "01 DEBATE"), (390, "02 JUDGEMENT"), (640, "03 VERIFICATION"), (890, "04 PARALLEL BUILD"),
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

    # 04 parallel build
    s.path([(748, 364), (765, 364), (765, 290), (780, 290)], BLUE, head=True)
    s.path([(765, 364), (780, 364)], BLUE)
    s.path([(765, 364), (765, 438), (780, 438)], BLUE)
    for y, step in ((256, "step/00_research"), (330, "step/01_foundation"), (404, "step/20_fastbot")):
        s.card(782, y, 216, 68, TEAL, step, ["own worktree · PROGRESS.md"], mono_title=True, size=13.5)
    s.pill(890, 506, "21 CLAUDE.md specs", BLUE, mono=True)
    s.text(890, 536, "commit after every unit · resumable after any interruption", 12, MUTED, anchor="middle")

    # 05 delivery
    for y in (290, 364, 438):
        s.path([(998, y), (1014, y)], GREY, head=False)
    s.path([(1014, 290), (1014, 438)], GREY, head=False)
    s.path([(1014, 306), (1030, 306)], GREEN)
    s.path([(1014, 422), (1030, 422)], AMBER)
    s.card(1032, 256, 216, 100, GREEN, "Working prototype", ["real orders on the demo,", "183 + 39 tests green"],
           badge=("shipped", GREEN))
    s.card(1032, 372, 216, 100, AMBER, "Research verdict", ["walk-forward on real data:", "no edge, reported honestly"])

    s.footer("68,000 words of debate and rulings in brainstorm/ · 21 self-contained build specs · "
             "no unit of work lost to interruptions")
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
    s = Svg(1280, 728, "THE FULL DESIGN", "19 build steps, layered so that every arrow points down")
    rows = [
        ("ASSEMBLY", PURPLE, [("99 orchestration", "wiring · supervision · 16 chaos runs")]),
        ("OUTPUTS", BLUE, [("16 backtest", "same engine, simulated fills"), ("17 monitoring", "alerts · TradeWhy"),
                           ("18 dashboard", "read-only, own process"), ("00 research", "offline evidence · R2")]),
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
    x0, cw, gap, rh, top = 216, 246, 16, 80, 112
    for r, (label, color, cards) in enumerate(rows):
        y = top + r * rh
        s.text(32, y + 36, label, 11.5, color, weight=700, spacing=0.6)
        n = len(cards)
        total = n * cw + (n - 1) * gap
        start = x0 + (4 * cw + 3 * gap - total) / 2
        for i, (t, sub) in enumerate(cards):
            badge = ("built", GREEN) if t.startswith("01") else None
            s.card(start + i * (cw + gap), y, cw, 60, color, t, [sub], size=14, badge=badge)
    s.path([(162, top + 10), (162, top + 6 * rh + 50)], DIM, width=1.4)
    s.pill(162, top + 2 * rh + 70, "depends on", MUTED)  # sits in the gap between rows, clear of labels
    s.footer("one pure core: the same Engine.handle runs live, paper, replay and backtest · fail closed · "
             "never die → know your state → control costs → edge")
    s.save("production_design")


if __name__ == "__main__":
    how_it_was_built()
    architecture()
    trading_loop()
    production_design()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.svg"))))
