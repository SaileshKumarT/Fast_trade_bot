"""Shared helpers for the Delta Exchange DEMO connectivity test suite.

Hard-wired to the DEMO (testnet) hosts on purpose: these tests can never touch
the live exchange, even if a live key is put in .env by mistake (a live key is
rejected by testnet with invalid_api_key).
"""
import hashlib
import hmac
import json
import os
import time
import traceback
from pathlib import Path
from urllib.parse import urlencode

import requests

REST = "https://cdn-ind.testnet.deltaex.org"
WS_PUBLIC = "wss://socket-ind-pub.testnet.deltaex.org"
WS_PRIVATE = "wss://socket-ind.testnet.deltaex.org"
UA = "deltabot-tests/0.1"

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
RESULTS_DIR.mkdir(exist_ok=True)


def load_env():
    env_path = ROOT.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return os.environ.get("DELTA_API_KEY"), os.environ.get("DELTA_API_SECRET")


def sign(secret, method, ts, path, query, body):
    return hmac.new(secret.encode(), (method + ts + path + query + body).encode(), hashlib.sha256).hexdigest()


def call(method, path, params=None, body=None, key=None, secret=None, headers_override=None,
         ts_override=None, sign_override=None, ua=UA, timeout=15):
    """Raw request. Returns (status, json_or_text, headers, elapsed_ms)."""
    method = method.upper()
    query = ("?" + urlencode(params)) if params else ""
    payload = json.dumps(body, separators=(",", ":")) if body is not None else ""
    headers = {"Content-Type": "application/json"}
    if ua is not None:
        headers["User-Agent"] = ua
    if key:
        ts = ts_override or str(int(time.time()))
        headers.update({"api-key": key, "timestamp": ts,
                        "signature": sign_override or sign(secret, method, ts, path, query, payload)})
    if headers_override:
        headers.update(headers_override)
    t0 = time.perf_counter()
    r = requests.request(method, REST + path + query, data=payload or None, headers=headers, timeout=timeout)
    ms = round((time.perf_counter() - t0) * 1000, 1)
    try:
        data = r.json()
    except ValueError:
        data = r.text[:500]
    return r.status_code, data, dict(r.headers), ms


class Suite:
    def __init__(self, name):
        self.name, self.results = name, []

    def run(self, tid, title, fn):
        t0 = time.time()
        try:
            out = fn()
            status = "PASS"
            if isinstance(out, tuple) and len(out) == 2 and out[0] in ("PASS", "FAIL", "INFO", "WARN"):
                status, out = out
        except AssertionError as e:
            status, out = "FAIL", f"assert: {e}"
        except Exception as e:  # noqa: BLE001
            status, out = "ERROR", f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=2)}"
        rec = {"id": tid, "title": title, "status": status, "secs": round(time.time() - t0, 2), "detail": out}
        self.results.append(rec)
        short = json.dumps(out, default=str)
        print(f"[{status}] {tid} {title} :: {short[:600]}", flush=True)
        return out

    def save(self):
        p = RESULTS_DIR / f"{self.name}.json"
        p.write_text(json.dumps(self.results, indent=2, default=str), encoding="utf-8")
        counts = {}
        for r in self.results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        print(f"\n== {self.name}: {counts} -> {p}")
