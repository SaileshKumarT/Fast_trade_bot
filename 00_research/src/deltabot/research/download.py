"""Download Delta public candles (`GET /v2/history/candles`, weight 3) into Parquet.

Reality rules (reference §7.1, §24.2 #1-3, #25):
- start/end are Unix SECONDS; values >= 1e10 are rejected.
- max 4000 candles per call; if the range is larger the NEWEST 4000 come back -> page backwards by `end`.
- results are newest-first and the newest may be the still-forming bar -> sort, drop forming, dedup.
- `12h` is rejected by REST -> refused before sending.
- always send a User-Agent (a missing UA gets a 403 HTML page from CloudFront).

CLI: python -m deltabot.research.download --source prod|demo [--series SYM ...] [--res 1h 4h] --start YYYY-MM-DD
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from deltabot.research._compat import monotonic_s, real_sleep, wall_clock_s
from deltabot.research.manifest import DatasetManifest, manifest_for

REST_RESOLUTIONS = {"1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200,
                    "4h": 14400, "6h": 21600, "1d": 86400, "1w": 604800}
MAX_PER_CALL = 4000
MAX_SECONDS = 10_000_000_000
COLS = ["open", "high", "low", "close", "volume"]

PRICE_SERIES = ["BTCUSD", "ETHUSD", "MARK:BTCUSD", "MARK:ETHUSD", ".DEXBTUSD", ".DEETHUSD"]
FUNDING_SERIES = ["FUNDING:BTCUSD", "FUNDING:ETHUSD"]


def default_plan() -> list[tuple[str, str]]:
    return [(s, r) for s in PRICE_SERIES for r in ("1h", "4h")] + [(s, "1h") for s in FUNDING_SERIES]


class CandleError(RuntimeError):
    pass


def series_filename(series: str, res: str) -> str:
    return f"{series.replace(':', '_')}_{res}.parquet"


def validate_request(resolution: str, start_s: int, end_s: int) -> int:
    if resolution == "12h":
        raise ValueError("12h is rejected by REST (§24.2 #2); refusing before the request")
    if resolution not in REST_RESOLUTIONS:
        raise ValueError(f"unsupported resolution {resolution!r}")
    for v in (start_s, end_s):
        if not isinstance(v, int) or isinstance(v, bool) or v < 0 or v >= MAX_SECONDS:
            raise ValueError(f"start/end must be Unix seconds < 1e10, got {v!r} (§24.2 #25)")
    if start_s > end_s:
        raise ValueError("start after end")
    return REST_RESOLUTIONS[resolution]


class CandleClient:
    """Sync, read-only, unauthenticated candle client with polite pacing and backoff. GET only."""

    def __init__(self, base_url: str, user_agent: str, *, max_weight_per_s: float = 10.0, weight: int = 3,
                 timeout_s: float = 30.0, max_retries: int = 8, sleep: Callable[[float], None] = real_sleep,
                 clock: Callable[[], float] = monotonic_s, transport: httpx.BaseTransport | None = None) -> None:
        if not user_agent:
            raise ValueError("User-Agent is mandatory (§5.1, §24.2 #6)")
        self._http = httpx.Client(base_url=base_url, headers={"User-Agent": user_agent, "Accept": "application/json"},
                                  timeout=timeout_s, transport=transport)
        self._min_interval = weight / max_weight_per_s
        self._max_retries = max_retries
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None
        self.calls = 0

    def close(self) -> None:
        self._http.close()

    def _pace(self) -> None:
        if self._last is not None:
            wait = self._last + self._min_interval - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def get_candles(self, symbol: str, resolution: str, start_s: int, end_s: int) -> list[dict[str, Any]]:
        validate_request(resolution, start_s, end_s)
        params = {"resolution": resolution, "symbol": symbol, "start": str(start_s), "end": str(end_s)}
        backoff = 1.0
        for attempt in range(self._max_retries + 1):
            self._pace()
            self.calls += 1
            try:
                r = self._http.get("/v2/history/candles", params=params)
            except httpx.TransportError as e:
                if attempt == self._max_retries:
                    raise CandleError(f"transport error after retries: {e!r}") from e
                self._sleep(backoff)
                backoff = min(backoff * 2, 60.0)
                continue
            if r.status_code == 429:
                reset_ms = float(r.headers.get("X-RATE-LIMIT-RESET", "5000"))
                self._sleep(reset_ms / 1000.0 + 0.5)
                continue
            if r.status_code >= 500:
                if attempt == self._max_retries:
                    raise CandleError(f"HTTP {r.status_code} after retries")
                self._sleep(backoff)
                backoff = min(backoff * 2, 60.0)
                continue
            if r.status_code != 200:
                raise CandleError(f"HTTP {r.status_code}: {r.text[:300]}")
            body = json.loads(r.text, parse_float=Decimal)
            if not body.get("success", False):
                raise CandleError(f"unsuccessful body: {r.text[:300]}")
            return list(body.get("result") or [])
        raise CandleError("retries exhausted")


def _dec_str(x: Any) -> str | None:
    if x is None:
        return None
    d = x if isinstance(x, Decimal) else Decimal(str(x))
    return format(d, "f")


def rows_to_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    data: dict[str, list[Any]] = {"time": [int(r["time"]) for r in rows]}
    for c in COLS:
        decs = [_dec_str(r.get(c)) for r in rows]
        data[c] = [float(s) if s is not None else float("nan") for s in decs]
        data[c + "_dec"] = decs
    df = pd.DataFrame(data, columns=["time", *COLS, *[c + "_dec" for c in COLS]])
    df["time"] = df["time"].astype("int64")
    for c in COLS:
        df[c] = df[c].astype("float64")
        df[c + "_dec"] = df[c + "_dec"].astype(object)
    return df


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Sort ascending and drop exact duplicate rows (page-boundary overlap). Differing duplicates stay for QA."""
    keys = ["time", *[c + "_dec" for c in COLS]]
    filled = df[keys].astype(str)
    dup = filled.duplicated(keep="first")
    out = df[~dup.to_numpy()].copy()
    order = filled[~dup.to_numpy()].assign(_t=out["time"].to_numpy()).sort_values(["_t", *keys[1:]], kind="mergesort").index
    return out.loc[order].reset_index(drop=True)


def drop_forming(df: pd.DataFrame, res_s: int, now_s: float) -> pd.DataFrame:
    """A bar is complete only once its close time (open + res) has passed."""
    return df[df["time"] + res_s <= now_s].reset_index(drop=True)


SCHEMA = pa.schema([("time", pa.int64()), *[(c, pa.float64()) for c in COLS],
                    *[(c + "_dec", pa.string()) for c in COLS]])


def write_series(df: pd.DataFrame, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = [f.name for f in SCHEMA]
    norm = normalise(df[cols])
    arrays = [pa.array(norm[f.name].tolist(), type=f.type) for f in SCHEMA]
    table = pa.Table.from_arrays(arrays, schema=SCHEMA)
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp)
    tmp.replace(path)


def read_series(path: Path) -> pd.DataFrame:
    t = pq.read_table(path)
    df = pd.DataFrame({name: t.column(name).to_pylist() for name in t.column_names})
    df["time"] = df["time"].astype("int64")
    for c in COLS:
        if c in df:
            df[c] = df[c].astype("float64")
            df[c + "_dec"] = df[c + "_dec"].astype(object)
    return df


def _fetch_backwards(client: CandleClient, symbol: str, res: str, start_s: int, end_s: int,
                     checkpoint: Callable[[pd.DataFrame], None]) -> None:
    """Page backwards by moving `end`.

    Observed on production: the server serves the time window [end - 4000*res, end] (clipped to `start`),
    so a page with gaps holds fewer than 4000 rows and an all-gap window is empty. Neither ends the walk;
    only reaching `start` does.
    """
    res_s = REST_RESOLUTIONS[res]
    cur_end = end_s
    while cur_end >= start_s:
        page = client.get_candles(symbol, res, start_s, cur_end)
        if page:
            checkpoint(rows_to_frame(page))
            oldest = min(int(r["time"]) for r in page)
            if oldest <= start_s:
                return
            new_end = oldest  # inclusive overlap of one bar; removed by normalise()
        else:
            new_end = cur_end - MAX_PER_CALL * res_s
        if new_end >= cur_end:
            new_end = cur_end - res_s
        cur_end = new_end


def download_candles(base_url: str, symbol: str, resolution: str, start_s: int, end_s: int, out: Path, *,
                     client: CandleClient | None = None, now_s: float | None = None, source: str = "prod",
                     user_agent: str | None = None) -> DatasetManifest:
    """Download [start_s, end_s] into `out` (Parquet).

    Resumable and idempotent: existing rows are kept, only the missing older/newer ranges are fetched,
    and every page is merged into `out` as it arrives (so a crash loses at most one page)."""
    res_s = validate_request(resolution, start_s, end_s)
    if not symbol:
        raise ValueError("symbol required")
    own = client is None
    if client is None:
        from deltabot.research.config import load_research_config

        cfg = load_research_config()
        client = CandleClient(base_url, user_agent or cfg.user_agent, max_weight_per_s=cfg.max_weight_per_s,
                              weight=cfg.candle_weight, timeout_s=cfg.request_timeout_s, max_retries=cfg.max_retries)
    now = wall_clock_s() if now_s is None else now_s
    out = Path(out)
    state = {"df": read_series(out) if out.exists() else rows_to_frame([])}

    def checkpoint(page: pd.DataFrame) -> None:
        merged = normalise(pd.concat([state["df"], page], ignore_index=True) if len(page) else state["df"])
        merged = drop_forming(merged, res_s, now)
        merged = merged[(merged["time"] >= start_s) & (merged["time"] <= end_s)]
        write_series(merged, out)
        state["df"] = read_series(out)

    try:
        have = state["df"]
        if len(have) == 0:
            _fetch_backwards(client, symbol, resolution, start_s, end_s, checkpoint)
        else:
            lo, hi = int(have["time"].min()), int(have["time"].max())
            if hi < end_s:
                _fetch_backwards(client, symbol, resolution, hi, end_s, checkpoint)
            if lo > start_s:
                _fetch_backwards(client, symbol, resolution, start_s, lo, checkpoint)
        checkpoint(rows_to_frame([]))
    finally:
        if own:
            client.close()
    return manifest_for(state["df"], series=symbol, source=source, res=resolution)


def _git_commit(repo: Path, paths: list[Path], msg: str) -> None:
    subprocess.run(["git", "-C", str(repo), "add", "--", *map(str, paths)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", msg, "--", *map(str, paths)], check=False)


def main(argv: list[str] | None = None) -> int:
    from deltabot.research.config import load_research_config

    ap = argparse.ArgumentParser(prog="deltabot.research.download")
    ap.add_argument("--source", choices=["prod", "demo"], required=True)
    ap.add_argument("--series", nargs="*", default=None)
    ap.add_argument("--res", nargs="*", default=None)
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default=None, help="YYYY-MM-DD (default: now)")
    ap.add_argument("--commit", action="store_true", help="git-commit each series' manifest (checkpoint)")
    a = ap.parse_args(argv)
    cfg = load_research_config()
    start_s = int(dt.datetime.fromisoformat(a.start).replace(tzinfo=dt.UTC).timestamp())
    now = wall_clock_s()
    end_s = int(dt.datetime.fromisoformat(a.end).replace(tzinfo=dt.UTC).timestamp()) if a.end else int(now)
    plan = [(s, r) for s, r in default_plan() if (not a.series or s in a.series) and (not a.res or r in a.res)]
    client = CandleClient(cfg.base_url(a.source), cfg.user_agent, max_weight_per_s=cfg.max_weight_per_s,
                          weight=cfg.candle_weight, timeout_s=cfg.request_timeout_s, max_retries=cfg.max_retries)
    try:
        for series, res in plan:
            out = cfg.data_dir / a.source / series_filename(series, res)
            m = download_candles(cfg.base_url(a.source), series, res, start_s, end_s, out, client=client,
                                 now_s=now, source=a.source)
            mp = cfg.manifests_dir / a.source / series_filename(series, res).replace(".parquet", ".json")
            m.save(mp)
            print(f"{a.source} {series} {res}: rows={m.rows} "
                  f"{dt.datetime.fromtimestamp(m.start, dt.UTC):%Y-%m-%d}..{dt.datetime.fromtimestamp(m.end, dt.UTC):%Y-%m-%d %H:%M}"
                  f" sha={m.sha256[:12]} calls={client.calls}", flush=True)
            if a.commit:
                _git_commit(cfg.repo_root, [mp], f"step 00: download {a.source} {series} {res} [checkpoint]")
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
