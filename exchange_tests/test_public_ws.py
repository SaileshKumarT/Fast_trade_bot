"""WebSocket tests against Delta Exchange DEMO that need no API key."""
import hashlib
import hmac
import json
import threading
import time
import zlib
from decimal import Decimal

import websocket

from common import UA, WS_PRIVATE, WS_PUBLIC, Suite, call

S = Suite("public_ws")


def connect(url, timeout=10):
    t0 = time.perf_counter()
    ws = websocket.create_connection(url, timeout=timeout, header=[f"User-Agent: {UA}"])
    return ws, round((time.perf_counter() - t0) * 1000, 1)


def send(ws, obj):
    ws.send(json.dumps(obj))


def sub(ws, channels, kind="subscribe"):
    send(ws, {"type": kind, "payload": {"channels": channels}})


def collect(ws, secs, stop_when=None):
    msgs, end = [], time.time() + secs
    while time.time() < end:
        ws.settimeout(max(0.1, end - time.time()))
        try:
            raw = ws.recv()
        except websocket.WebSocketTimeoutException:
            break
        m = json.loads(raw) if raw and raw[0] in "{[" else {"_raw": raw}
        m["_rx"] = time.time()
        msgs.append(m)
        if stop_when and stop_when(m):
            break
    return msgs


def first_by_type(msgs):
    out = {}
    for m in msgs:
        k = m.get("type", "?")
        out.setdefault(k, {"count": 0, "first": {kk: vv for kk, vv in m.items() if kk != "_rx"}})
        out[k]["count"] += 1
    return out


# ---------------- tests ----------------
def t_connect_both():
    ws1, ms1 = connect(WS_PUBLIC)
    ws2, ms2 = connect(WS_PRIVATE)
    ws1.close(); ws2.close()
    return {"public_connect_ms": ms1, "private_connect_ms": ms2}


def t_all_public_channels():
    ws, _ = connect(WS_PUBLIC)
    send(ws, {"type": "enable_heartbeat"})
    sub(ws, [
        {"name": "ticker", "symbols": ["BTCUSD"]},
        {"name": "ob_l1", "symbols": ["BTCUSD"]},
        {"name": "ob_l2", "symbols": ["BTCUSD"]},
        {"name": "trades", "symbols": ["BTCUSD"]},
        {"name": "mark_price", "symbols": ["MARK:BTCUSD"]},
        {"name": "candlestick_1m", "symbols": ["BTCUSD"]},
        {"name": "candlestick_12h", "symbols": ["BTCUSD"]},
        {"name": "spot_price", "symbols": [".DEXBTUSD"]},
        {"name": "funding_rate", "symbols": ["BTCUSD"]},
        {"name": "system_status"},
    ])
    msgs = collect(ws, 20)
    ws.close()
    summary = first_by_type(msgs)
    subs = next((m for m in msgs if m.get("type") == "subscriptions"), None)
    return {"per_type": summary, "subscriptions_reply": subs and subs["channels"]}


def t_public_endpoint_other_channels():
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "product_updates"}, {"name": "spot_30mtwap_price", "symbols": [".DEXBTUSD"]},
             {"name": "v2/ticker", "symbols": ["BTCUSD"]}, {"name": "l2_orderbook", "symbols": ["BTCUSD"]},
             {"name": "orders", "symbols": ["all"]}])
    msgs = collect(ws, 8)
    ws.close()
    return first_by_type(msgs)


def t_private_endpoint_public_channels():
    ws, _ = connect(WS_PRIVATE)
    sub(ws, [{"name": "v2/ticker", "symbols": ["BTCUSD"]}, {"name": "l1_orderbook", "symbols": ["BTCUSD"]},
             {"name": "l2_orderbook", "symbols": ["BTCUSD"]}, {"name": "l2_updates", "symbols": ["BTCUSD"]},
             {"name": "all_trades", "symbols": ["BTCUSD"]}, {"name": "product_updates"},
             {"name": "announcements"}, {"name": "system_status"},
             {"name": "ticker", "symbols": ["BTCUSD"]}, {"name": "ob_l1", "symbols": ["BTCUSD"]},
             {"name": "mark_price", "symbols": ["MARK:BTCUSD"]}, {"name": "candlestick_1m", "symbols": ["BTCUSD"]}])
    msgs = collect(ws, 10)
    ws.close()
    s = first_by_type(msgs)
    return {k: (v["count"], json.dumps(v["first"])[:250]) for k, v in s.items()}


def t_ob_updates_checksum():
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "ob_updates", "symbols": ["BTCUSD"]}])
    asks, bids, seq = {}, {}, None
    stats = {"snapshot": 0, "update": 0, "seq_gaps": 0, "cs_ok": 0, "cs_bad": 0, "other": []}
    end = time.time() + 30
    first_snapshot_levels = None
    while time.time() < end:
        ws.settimeout(5)
        try:
            m = json.loads(ws.recv())
        except websocket.WebSocketTimeoutException:
            break
        if m.get("type") != "ob_updates":
            if len(stats["other"]) < 3:
                stats["other"].append(m)
            continue
        act = m.get("action")
        if act == "snapshot":
            stats["snapshot"] += 1
            asks, bids, seq = dict(m["a"]), dict(m["b"]), m["seq"]
            first_snapshot_levels = (len(asks), len(bids))
        elif act == "update":
            stats["update"] += 1
            if seq is not None and m["seq"] != seq + 1:
                stats["seq_gaps"] += 1
            seq = m["seq"]
            for book, lv in ((asks, m["a"]), (bids, m["b"])):
                for p, s in lv:
                    if Decimal(s) == 0:
                        book.pop(p, None)
                    else:
                        book[p] = s
        else:
            stats["other"].append(m)
            continue
        a = sorted(asks.items(), key=lambda x: Decimal(x[0]))[:10]
        b = sorted(bids.items(), key=lambda x: Decimal(x[0]), reverse=True)[:10]
        cs = zlib.crc32((",".join(f"{p}:{q}" for p, q in a) + "|" + ",".join(f"{p}:{q}" for p, q in b)).encode()) & 0xFFFFFFFF
        if cs == m["cs"]:
            stats["cs_ok"] += 1
        else:
            stats["cs_bad"] += 1
            if stats["cs_bad"] == 1:
                stats["first_bad_example"] = {"top_ask": a[:2], "top_bid": b[:2], "cs_server": m["cs"], "cs_local": cs}
    ws.close()
    stats["snapshot_levels"] = first_snapshot_levels
    stats["updates_per_sec"] = round(stats["update"] / 30, 1)
    return ("PASS" if stats["cs_bad"] == 0 and stats["seq_gaps"] == 0 else "FAIL"), stats


def t_subscription_errors():
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "no_such_channel", "symbols": ["BTCUSD"]}])
    a = collect(ws, 3)
    sub(ws, [{"name": "ticker", "symbols": ["NOPEUSD"]}])
    b = collect(ws, 4)
    sub(ws, [{"name": "ticker"}])
    c = collect(ws, 4)
    send(ws, {"type": "garbage"})
    d = collect(ws, 3)
    ws.send("not json")
    e = collect(ws, 3)
    ws.close()
    clean = lambda ms: [{k: v for k, v in m.items() if k != "_rx"} for m in ms][:3]
    return {"bad_channel": clean(a), "bad_symbol": clean(b), "no_symbols": clean(c), "unknown_type": clean(d), "non_json": clean(e)}


def t_all_and_categories():
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "mark_price", "symbols": ["all"]}, {"name": "funding_rate", "symbols": ["perpetual_futures"]},
             {"name": "ticker", "symbols": ["all"]}])
    msgs = collect(ws, 8)
    ws.close()
    syms = {}
    for m in msgs:
        syms.setdefault(m.get("type"), set()).add(m.get("sy"))
    return {k: {"distinct_symbols": len(v), "examples": sorted(map(str, v))[:6]} for k, v in syms.items()}


def t_option_chain():
    st, d, *_ = call("GET", "/v2/products", {"contract_types": "call_options", "states": "live", "page_size": 1})
    sym = d["result"][0]["symbol"]  # C-BTC-STRIKE-DDMMYY
    parts = sym.split("-")
    chain = f"{parts[1]}-{parts[3]}"
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "ticker", "symbols": [chain]}, {"name": "ob_l1", "symbols": [sym]}])
    msgs = collect(ws, 8)
    ws.close()
    s = first_by_type(msgs)
    distinct = {m["d"][0]["s"] for m in msgs if m.get("type") == "ticker" and m.get("d")}
    return {"option": sym, "chain": chain, "types": {k: v["count"] for k, v in s.items()},
            "distinct_option_tickers": len(distinct), "ticker_sample": json.dumps(s.get("ticker", {}).get("first"))[:400]}


def t_unsubscribe():
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "ob_l1", "symbols": ["BTCUSD"]}])
    before = collect(ws, 3)
    sub(ws, [{"name": "ob_l1"}], kind="unsubscribe")
    reply = collect(ws, 1)
    after = collect(ws, 4)
    ws.close()
    return {"before_ob_l1": sum(m.get("type") == "ob_l1" for m in before),
            "unsub_reply": [{k: v for k, v in m.items() if k != "_rx"} for m in reply if m.get("type") != "ob_l1"],
            "after_ob_l1": sum(m.get("type") == "ob_l1" for m in after)}


def t_ping():
    ws, _ = connect(WS_PUBLIC)
    send(ws, {"type": "ping"})
    a = collect(ws, 3)
    ws.ping("x")
    ws.settimeout(3)
    try:
        op, data = ws.recv_data_frame(True)[0], None
        frame = f"opcode={op}"
    except Exception as e:  # noqa: BLE001
        frame = repr(e)
    ws.close()
    ws2, _ = connect(WS_PRIVATE)
    send(ws2, {"type": "ping"})
    b = collect(ws2, 3)
    ws2.close()
    return {"public_json_ping": [{k: v for k, v in m.items() if k != "_rx"} for m in a],
            "public_frame_ping": frame, "private_json_ping": [{k: v for k, v in m.items() if k != "_rx"} for m in b]}


def idle_probe(url, enable_hb, secs, out, key):
    """Connect, optionally enable heartbeat, otherwise send nothing; see when/if server drops us."""
    ws, _ = connect(url)
    t0 = time.time()
    if enable_hb:
        send(ws, {"type": "enable_heartbeat"})
    hb_times, closed_at, err = [], None, None
    while time.time() - t0 < secs:
        ws.settimeout(secs - (time.time() - t0) + 0.1)
        try:
            raw = ws.recv()
            if not raw:
                closed_at = round(time.time() - t0, 1); break
            m = json.loads(raw)
            if m.get("type") == "heartbeat":
                hb_times.append(round(time.time() - t0, 1))
        except websocket.WebSocketTimeoutException:
            break
        except Exception as e:  # noqa: BLE001
            closed_at, err = round(time.time() - t0, 1), repr(e); break
    try:
        ws.close()
    except Exception:  # noqa: BLE001
        pass
    out[key] = {"heartbeats_at_s": hb_times, "closed_by_server_at_s": closed_at, "err": err}


def t_idle_and_heartbeat():
    out, th = {}, []
    for url, hb, name in [(WS_PUBLIC, False, "public_idle_no_hb"), (WS_PUBLIC, True, "public_hb"),
                          (WS_PRIVATE, False, "private_idle_no_hb"), (WS_PRIVATE, True, "private_hb")]:
        t = threading.Thread(target=idle_probe, args=(url, hb, 100, out, name))
        t.start(); th.append(t)
    for t in th:
        t.join()
    return out


def ws_auth(ws, key, secret, ts=None, ts_as_int=False, msg_type="key-auth"):
    ts = ts or str(int(time.time()))
    sig = hmac.new(secret.encode(), ("GET" + ts + "/live").encode(), hashlib.sha256).hexdigest()
    send(ws, {"type": msg_type, "payload": {"api-key": key, "signature": sig, "timestamp": int(ts) if ts_as_int else ts}})


def t_private_auth_errors():
    res = {}
    ws, _ = connect(WS_PRIVATE)
    ws_auth(ws, "fakekey123", "fakesecret"); res["fake_key"] = collect(ws, 3)
    ws_auth(ws, "fakekey123", "fakesecret", ts=str(int(time.time()) - 60)); res["fake_key_old_ts"] = collect(ws, 3)
    send(ws, {"type": "key-auth", "payload": {"api-key": "fakekey123"}}); res["incomplete"] = collect(ws, 3)
    ws_auth(ws, "fakekey123", "fakesecret", msg_type="auth"); res["legacy_auth_type"] = collect(ws, 3)
    sub(ws, [{"name": "orders", "symbols": ["all"]}, {"name": "positions", "symbols": ["all"]},
             {"name": "margins"}, {"name": "v2/user_trades", "symbols": ["all"]}]); res["private_sub_unauth"] = collect(ws, 3)
    ws.close()
    return {k: [{kk: vv for kk, vv in m.items() if kk != "_rx"} for m in v] for k, v in res.items()}


def t_ticker_vs_rest_freshness():
    ws, _ = connect(WS_PUBLIC)
    sub(ws, [{"name": "ticker", "symbols": ["BTCUSD"]}, {"name": "ob_l1", "symbols": ["BTCUSD"]}])
    msgs = collect(ws, 12)
    ws.close()
    tick_t = [m["_rx"] for m in msgs if m.get("type") == "ticker"]
    l1_t = [m["_rx"] for m in msgs if m.get("type") == "ob_l1"]
    lag = [round(m["_rx"] - m["ts"] / 1e6, 3) for m in msgs if m.get("type") == "ob_l1"]
    gaps = lambda ts: [round(b - a, 2) for a, b in zip(ts, ts[1:])]
    return {"ticker_intervals_s": gaps(tick_t), "ob_l1_msgs_in_12s": len(l1_t),
            "ob_l1_median_interval_s": sorted(gaps(l1_t))[len(l1_t) // 2] if len(l1_t) > 2 else None,
            "receive_minus_publish_s(incl. clock skew)": sorted(lag)[len(lag) // 2] if lag else None}


if __name__ == "__main__":
    for tid, title, fn in [
        ("PW01", "connect to public + private endpoints", t_connect_both),
        ("PW02", "all documented public channels (20 s)", t_all_public_channels),
        ("PW03", "other/legacy/private channels on PUBLIC endpoint", t_public_endpoint_other_channels),
        ("PW04", "legacy + new channels on PRIVATE endpoint", t_private_endpoint_public_channels),
        ("PW05", "ob_updates seq + CRC32 checksum (30 s)", t_ob_updates_checksum),
        ("PW06", "subscription error formats", t_subscription_errors),
        ("PW07", "'all' and category subscriptions", t_all_and_categories),
        ("PW08", "option chain subscription", t_option_chain),
        ("PW09", "unsubscribe", t_unsubscribe),
        ("PW10", "ping / pong", t_ping),
        ("PW11", "message rates and lag", t_ticker_vs_rest_freshness),
        ("PW12", "private endpoint auth error formats", t_private_auth_errors),
        ("PW13", "idle timeout + heartbeat interval (100 s, 4 sockets)", t_idle_and_heartbeat),
    ]:
        S.run(tid, title, fn)
    S.save()
