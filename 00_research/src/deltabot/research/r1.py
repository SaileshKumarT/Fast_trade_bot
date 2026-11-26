"""R1: seal the holdout, QA every in-sample series, write manifests, the overlap report and reports/R1.json.

Order matters: the holdout is sealed FIRST, so QA and the demo-vs-prod overlap only ever see in-sample rows.

CLI: python -m deltabot.research.r1 --cutoff 2026-05-26
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

from deltabot.research.config import load_research_config
from deltabot.research.download import REST_RESOLUTIONS, default_plan, read_series, series_filename
from deltabot.research.manifest import HoldoutSeal, manifest_for, seal_holdout, verify_seal
from deltabot.research.overlap import overlap_metrics
from deltabot.research.qa import qa_report

INDEX_OF = {"BTCUSD": ".DEXBTUSD", "MARK:BTCUSD": ".DEXBTUSD", "ETHUSD": ".DEETHUSD", "MARK:ETHUSD": ".DEETHUSD"}


def _iso(s: int | None) -> str | None:
    return None if s is None else dt.datetime.fromtimestamp(s, dt.UTC).strftime("%Y-%m-%d %H:%M")


def qa_series(data_dir: Path, source: str, series: str, res: str) -> tuple[Any, Any]:
    df = read_series(data_dir / source / series_filename(series, res))
    idx = None
    if series in INDEX_OF:
        ip = data_dir / source / series_filename(INDEX_OF[series], res)
        if ip.exists():
            idx = read_series(ip)
    kind = "funding" if series.startswith("FUNDING:") else "price"
    return df, qa_report(df, REST_RESOLUTIONS[res], index=idx, kind=kind)


def build_r1(cutoff_s: int) -> dict[str, Any]:
    cfg = load_research_config()
    data_dir = cfg.data_dir
    seal_path = cfg.manifests_dir / "holdout_seal.json"
    if seal_path.exists():
        seal = HoldoutSeal.load(seal_path, data_dir)
        if seal.cutoff_s != cutoff_s:
            raise SystemExit("holdout already sealed with another cutoff")
        verify_seal(seal)
    else:
        seal = seal_holdout(data_dir, cutoff_s=cutoff_s, seal_path=seal_path, sources=("prod", "demo"))

    series_out: list[dict[str, Any]] = []
    flags: dict[tuple[str, str, str], Any] = {}
    frames: dict[tuple[str, str, str], Any] = {}
    for source in ("prod", "demo"):
        for series, res in default_plan():
            p = data_dir / source / series_filename(series, res)
            if not p.exists():
                series_out.append({"source": source, "series": series, "res": res, "missing": True})
                continue
            df, rep = qa_series(data_dir, source, series, res)
            frames[(source, series, res)] = df
            flags[(source, series, res)] = rep.any_flag
            m = manifest_for(df, series=series, source=source, res=res, qa_summary=rep.summary)
            m.save(cfg.manifests_dir / source / series_filename(series, res).replace(".parquet", ".json"))
            hold_rel = f"{source}/holdout/{series_filename(series, res)}"
            series_out.append({
                "source": source, "series": series, "res": res, "rows": m.rows,
                "start": _iso(m.start), "end": _iso(m.end), "sha256": m.sha256,
                "holdout_file_sha256": seal.files.get(hold_rel), "holdout_content_sha256": seal.content.get(hold_rel),
                "qa": rep.summary,
            })

    overlap: dict[str, Any] = {}
    for series, res in default_plan():
        if res != "1h":
            continue
        kp, kd = ("prod", series, res), ("demo", series, res)
        if kp in frames and kd in frames:
            overlap[series] = overlap_metrics(frames[kp], frames[kd], 3600, flags[kp], flags[kd])
            overlap[series]["start"] = _iso(overlap[series].get("start"))
            overlap[series]["end"] = _iso(overlap[series].get("end"))

    def passes(s: str) -> bool:
        return bool(overlap.get(s, {}).get("passes_rule"))

    decision = {}
    for sym in ("BTCUSD", "ETHUSD"):
        decision[sym] = sym if passes(sym) else f"MARK:{sym}"

    r1 = {
        "artifact": "R1", "generated_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "history_source": "production public /v2/history/candles (config/research.toml history_base_url)",
        "holdout": {"cutoff_utc": _iso(cutoff_s), "cutoff_s": cutoff_s, "seal": "00_research/manifests/holdout_seal.json",
                    "files": len(seal.files)},
        "series": series_out, "overlap_1h_in_sample": overlap, "signal_series_decision": decision,
    }
    (cfg.reports_dir).mkdir(parents=True, exist_ok=True)
    (cfg.reports_dir / "R1.json").write_text(json.dumps(r1, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    write_overlap_md(cfg.reports_dir / "R1_demo_vs_prod.md", overlap, decision, cutoff_s)
    return r1


def write_overlap_md(path: Path, overlap: dict[str, Any], decision: dict[str, str], cutoff_s: int) -> None:
    lines = [
        "# R1 — demo vs production overlap (U-Q4)", "",
        f"Computed on **in-sample rows only** (bars opening before the holdout cutoff {_iso(cutoff_s)} UTC), "
        "1h closes, common timestamps. Rule: traded series may feed signals iff corr(1h log returns) >= 0.99 "
        "AND <= 1% of bars differ by > 0.1%.", "",
        "| series | overlap bars | window (UTC) | corr 1h logret | share > 0.1% | share > 1% | flagged one side only | rule |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s, m in overlap.items():
        if not m["overlap_bars"] or m["overlap_bars"] < 3:
            lines.append(f"| {s} | {m['overlap_bars']} | — | — | — | — | — | n/a (no in-sample overlap; demo history starts inside the sealed holdout) |")
            continue
        corr = "—" if m["corr_1h_logret"] is None else f"{m['corr_1h_logret']:.5f}"
        lines.append(f"| {s} | {m['overlap_bars']} | {m['start']} → {m['end']} | {corr} | "
                     f"{m['share_diff_gt_0p1pct']:.4%} | {m['share_diff_gt_1pct']:.4%} | {m['flagged_one_side_only']} | "
                     f"{'PASS' if m['passes_rule'] else 'FAIL'} |")
    lines += ["", "## Decision (feeds S1_SPEC bar-source rules)", ""]
    for sym, src in decision.items():
        lines.append(f"- {sym}: signals use **`{src}`** 1h/4h bars.")
    lines += ["", "Funding: demo funding is pinned (0.01%/8h) while production funding varies; the screen uses "
              "production funding history (U-Q4.4). Funding overlap is reported for information only.", ""]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="deltabot.research.r1")
    ap.add_argument("--cutoff", required=True, help="YYYY-MM-DD; bars opening at/after this are holdout")
    a = ap.parse_args(argv)
    cutoff_s = int(dt.datetime.fromisoformat(a.cutoff).replace(tzinfo=dt.UTC).timestamp())
    r1 = build_r1(cutoff_s)
    print(json.dumps({"decision": r1["signal_series_decision"], "overlap": r1["overlap_1h_in_sample"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
