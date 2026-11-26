"""Public REST tests against Delta Exchange DEMO. No API key needed."""
import time
from decimal import Decimal
from email.utils import parsedate_to_datetime

from common import Suite, call

S = Suite("public_rest")
now = int(time.time())


def products():
    st, d, h, ms = call("GET", "/v2/products", {"contract_types": "perpetual_futures", "states": "live"})
    assert st == 200 and d["success"], (st, d)
    syms = [p["symbol"] for p in d["result"]]
    return {"count": len(syms), "symbols": syms, "meta": d.get("meta"), "ms": ms}


def products_all_types():
    out = {}
    for ct in ["perpetual_futures", "futures", "call_options", "put_options", "move_options", "spot"]:
        st, d, h, ms = call("GET", "/v2/products", {"contract_types": ct, "states": "live", "page_size": 1})
        out[ct] = d.get("meta", {}).get("total_count") if st == 200 else (st, d)
    return out


def pagination():
    st, d, h, ms = call("GET", "/v2/products", {"contract_types": "perpetual_futures", "states": "live", "page_size": 5})
    first = [p["symbol"] for p in d["result"]]
    after = d["meta"]["after"]
    st2, d2, *_ = call("GET", "/v2/products", {"contract_types": "perpetual_futures", "states": "live", "page_size": 5, "after": after})
    second = [p["symbol"] for p in d2["result"]]
    assert not set(first) & set(second), "pages overlap"
    return {"page1": first, "meta1": d["meta"], "page2": second, "meta2": d2["meta"]}


def product_fields():
    st, d, h, ms = call("GET", "/v2/products/BTCUSD")
    p = d["result"]
    keys = sorted(p.keys())
    min_size_like = {k: p[k] for k in keys if "size" in k or "min" in k or "max" in k or "lot" in k}
    return {"keys": keys, "size_related": min_size_like, "product_specs": p.get("product_specs"),
            "ui_config": p.get("ui_config"), "settling": p["settling_asset"]["symbol"],
            "settling_precision": p["settling_asset"].get("precision"), "id": p["id"]}


def product_by_id():
    st, d, *_ = call("GET", "/v2/products/84")
    return {"status": st, "body": str(d)[:200]}


def ticker_fields():
    st, d, h, ms = call("GET", "/v2/tickers/BTCUSD")
    t = d["result"]
    return {"keys": sorted(t.keys()), "funding_rate": t.get("funding_rate"), "mark": t.get("mark_price"),
            "quotes": t.get("quotes"), "price_band": t.get("price_band"), "timestamp": t.get("timestamp"), "ms": ms}


def ticker_multi():
    st, d, *_ = call("GET", "/v2/tickers/BTCUSD,ETHUSD")
    r = d.get("result")
    return {"status": st, "type": type(r).__name__, "n": len(r) if isinstance(r, list) else None,
            "symbols": [x["symbol"] for x in r] if isinstance(r, list) else (r or {}).get("symbol")}


def ticker_11():
    syms = "BTCUSD,ETHUSD,SOLUSD,XRPUSD,DOGEUSD,ADAUSD,1000SHIBUSD,PAXGUSD,XAUTUSD,SILVERUSD,DOGSUSD"
    st, d, *_ = call("GET", f"/v2/tickers/{syms}")
    return {"status": st, "body": str(d)[:300]}


def tickers_all():
    st, d, h, ms = call("GET", "/v2/tickers", {"contract_types": "perpetual_futures"})
    return {"status": st, "n": len(d["result"]), "ms": ms}


def orderbook():
    st, d, h, ms = call("GET", "/v2/l2orderbook/BTCUSD", {"depth": 20})
    r = d["result"]
    buys = [Decimal(x["price"]) for x in r["buy"]]
    sells = [Decimal(x["price"]) for x in r["sell"]]
    sci = [x for x in r["buy"] + r["sell"] if "E" in str(x["depth"]) or "E" in str(x["price"])]
    assert buys == sorted(buys, reverse=True) and sells == sorted(sells)
    return {"levels": (len(buys), len(sells)), "best_bid": str(buys[0]), "best_ask": str(sells[0]),
            "spread": str(sells[0] - buys[0]), "size_type": type(r["buy"][0]["size"]).__name__,
            "sci_notation_examples": sci[:3], "keys": sorted(r.keys()), "ms": ms}


def orderbook_no_depth():
    st, d, *_ = call("GET", "/v2/l2orderbook/BTCUSD")
    return {"levels": (len(d["result"]["buy"]), len(d["result"]["sell"]))}


def orderbook_by_id():
    st, d, *_ = call("GET", "/v2/l2orderbook/84")
    return {"status": st, "body": str(d)[:200]}


def trades():
    st, d, h, ms = call("GET", "/v2/trades/BTCUSD")
    r = d["result"]
    tr = r["trades"] if isinstance(r, dict) else r  # docs say {"trades": [...]}, demo returns a bare list
    return {"result_type": type(r).__name__, "n": len(tr), "first": tr[0] if tr else None,
            "ts_order_desc": tr[0]["timestamp"] >= tr[-1]["timestamp"] if tr else None}


def candles_resolutions():
    out = {}
    for res in ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w", "7d"]:
        st, d, *_ = call("GET", "/v2/history/candles", {"resolution": res, "symbol": "BTCUSD", "start": now - 86400 * 30, "end": now})
        out[res] = len(d["result"]) if st == 200 and d.get("success") else (st, str(d)[:120])
    return out


def candles_order_and_forming():
    st, d, *_ = call("GET", "/v2/history/candles", {"resolution": "1m", "symbol": "BTCUSD", "start": now - 600, "end": now})
    r = d["result"]
    return {"n": len(r), "first_time": r[0]["time"], "last_time": r[-1]["time"], "newest_first": r[0]["time"] > r[-1]["time"],
            "newest_is_current_minute": r[0]["time"] == now - now % 60, "types": {k: type(v).__name__ for k, v in r[0].items()}}


def candles_limit():
    st, d, *_ = call("GET", "/v2/history/candles", {"resolution": "1m", "symbol": "BTCUSD", "start": now - 60 * 5000, "end": now})
    r = d["result"]
    return {"requested": 5000, "returned": len(r), "newest": r[0]["time"], "oldest": r[-1]["time"],
            "which_end_kept": "newest" if r[0]["time"] >= now - 120 else "oldest"}


def candles_series():
    out = {}
    for sym in ["MARK:BTCUSD", "FUNDING:BTCUSD", "OI:BTCUSD", ".DEXBTUSD", "BTCUSD"]:
        st, d, *_ = call("GET", "/v2/history/candles", {"resolution": "1h", "symbol": sym, "start": now - 86400, "end": now})
        out[sym] = {"n": len(d["result"]), "sample": d["result"][0]} if st == 200 and d.get("success") and d["result"] else (st, str(d)[:150])
    return out


def candles_missing_param():
    st, d, *_ = call("GET", "/v2/history/candles", {"resolution": "1m", "symbol": "BTCUSD"})
    return {"status": st, "body": str(d)[:300]}


def candles_ms_timestamps():
    st, d, *_ = call("GET", "/v2/history/candles", {"resolution": "1m", "symbol": "BTCUSD", "start": (now - 600) * 1000, "end": now * 1000})
    return {"status": st, "n": len(d.get("result", []) or []) if isinstance(d, dict) else None, "body": str(d)[:200]}


def misc_public():
    out = {}
    for path, params in [("/v2/assets", None), ("/v2/indices", None), ("/v2/stats", None),
                         ("/v2/history/sparklines", {"symbols": "BTCUSD,MARK:ETHUSD"}), ("/v2/settings", None),
                         ("/v2/rate_limits/quota", None)]:
        st, d, h, ms = call("GET", path, params)
        out[path] = {"status": st, "sample": str(d)[:200]}
    return out


def headers_and_clock():
    st, d, h, ms = call("GET", "/v2/tickers/BTCUSD")
    srv = parsedate_to_datetime(h["Date"]).timestamp()
    rate_hdrs = {k: v for k, v in h.items() if "rate" in k.lower() or "limit" in k.lower()}
    return {"date_header": h["Date"], "local_minus_server_s": round(time.time() - srv, 1),
            "request-in-time(us)": h.get("request-in-time"), "rate_headers": rate_hdrs, "server": h.get("Server"),
            "x_cache": h.get("X-Cache")}


def latency():
    samples = [call("GET", "/v2/tickers/BTCUSD")[3] for _ in range(10)]
    return {"ms": samples, "median": sorted(samples)[5]}


def quota_counts():
    st, d, *_ = call("GET", "/v2/rate_limits/quota")
    q0 = d["current_quota"]
    for _ in range(5):
        call("GET", "/v2/tickers/BTCUSD")
    st, d, *_ = call("GET", "/v2/rate_limits/quota")
    return {"before": q0, "after_5_tickers_plus_quota": d["current_quota"], "remaining_ms": d["remaining_time_in_milliseconds"],
            "meaning": "quota counts UP (used) or DOWN (remaining)?"}


# ---------- error behaviour ----------
def err_no_user_agent():
    st, d, h, ms = call("GET", "/v2/tickers/BTCUSD", ua=None, headers_override={"User-Agent": ""})
    return {"status": st, "body": str(d)[:200]}


def err_unknown_symbol():
    st, d, *_ = call("GET", "/v2/products/NOPEUSD")
    st2, d2, *_ = call("GET", "/v2/tickers/NOPEUSD")
    st3, d3, *_ = call("GET", "/v2/l2orderbook/NOPEUSD")
    return {"products": (st, d), "tickers": (st2, d2), "l2orderbook": (st3, str(d3)[:200])}


def err_unknown_path():
    st, d, *_ = call("GET", "/v2/does_not_exist")
    return {"status": st, "body": str(d)[:200]}


def err_wrong_method():
    st, d, *_ = call("PATCH", "/v2/products")
    return {"status": st, "body": str(d)[:200]}


def err_private_no_auth():
    out = {}
    for m, p in [("GET", "/v2/orders"), ("GET", "/v2/wallet/balances"), ("GET", "/v2/positions/margined"), ("POST", "/v2/orders")]:
        st, d, *_ = call(m, p, body={} if m == "POST" else None)
        out[f"{m} {p}"] = (st, d)
    return out


def err_fake_key():
    st, d, *_ = call("GET", "/v2/wallet/balances", key="fakekey123", secret="fakesecret")
    return {"status": st, "body": d}


def err_fake_key_expired_ts():
    st, d, *_ = call("GET", "/v2/wallet/balances", key="fakekey123", secret="fakesecret", ts_override=str(int(time.time()) - 60))
    return {"status": st, "body": d}


def err_fake_key_post_order():
    st, d, *_ = call("POST", "/v2/orders", body={"product_id": 84, "size": 1, "side": "buy", "order_type": "market_order"},
                     key="fakekey123", secret="fakesecret")
    return {"status": st, "body": d}


def err_missing_headers_partial():
    st, d, *_ = call("GET", "/v2/wallet/balances", headers_override={"api-key": "fakekey123"})
    return {"status": st, "body": d}


if __name__ == "__main__":
    for tid, title, fn in [
        ("PR01", "list live perpetuals", products),
        ("PR02", "live products per contract type", products_all_types),
        ("PR03", "cursor pagination", pagination),
        ("PR04", "product object fields (BTCUSD)", product_fields),
        ("PR05", "product lookup by numeric id", product_by_id),
        ("PR06", "ticker fields", ticker_fields),
        ("PR07", "ticker multi-symbol", ticker_multi),
        ("PR08", "ticker with 11 symbols (limit 10)", ticker_11),
        ("PR09", "tickers by contract type", tickers_all),
        ("PR10", "L2 orderbook depth=20", orderbook),
        ("PR11", "L2 orderbook default depth", orderbook_no_depth),
        ("PR12", "L2 orderbook by product id", orderbook_by_id),
        ("PR13", "public trades", trades),
        ("PR14", "candle resolutions (30d window)", candles_resolutions),
        ("PR15", "candle order + forming candle", candles_order_and_forming),
        ("PR16", "candle 2000 limit", candles_limit),
        ("PR17", "candle series MARK/FUNDING/OI/index", candles_series),
        ("PR18", "candles missing start/end", candles_missing_param),
        ("PR19", "candles with ms timestamps (wrong unit)", candles_ms_timestamps),
        ("PR20", "misc public endpoints", misc_public),
        ("PR21", "response headers + clock skew", headers_and_clock),
        ("PR22", "latency x10", latency),
        ("PR23", "rate-limit quota counter direction", quota_counts),
        ("PE01", "no User-Agent", err_no_user_agent),
        ("PE02", "unknown symbol", err_unknown_symbol),
        ("PE03", "unknown path", err_unknown_path),
        ("PE04", "wrong HTTP method", err_wrong_method),
        ("PE05", "private endpoints without auth", err_private_no_auth),
        ("PE06", "fake api key, valid-looking signature", err_fake_key),
        ("PE07", "fake key + 60s old timestamp", err_fake_key_expired_ts),
        ("PE08", "fake key POST order", err_fake_key_post_order),
        ("PE09", "api-key header only, no signature", err_missing_headers_partial),
    ]:
        S.run(tid, title, fn)
    S.save()
