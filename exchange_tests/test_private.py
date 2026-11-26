"""Authenticated tests against Delta Exchange DEMO (virtual funds only).

Needs DELTA_API_KEY / DELTA_API_SECRET of a DEMO key in ../.env.
Hosts are hard-wired to testnet in common.py, so nothing here can reach the live exchange.
Trades at most a few 1-contract BTCUSD orders (~0.001 BTC notional each) and always flattens at the end.
"""
import hashlib
import hmac
import json
import sys
import threading
import time
from decimal import ROUND_DOWN, Decimal

import websocket

from common import UA, WS_PRIVATE, Suite, call, load_env

KEY, SECRET = load_env()
if not KEY or not SECRET:
    sys.exit("Put DELTA_API_KEY and DELTA_API_SECRET (demo key) in ../.env first")

S = Suite("private")
SYM = "BTCUSD"
st, d, *_ = call("GET", f"/v2/products/{SYM}")
PROD = d["result"]
PID, TICK = PROD["id"], Decimal(PROD["tick_size"])
RUN = str(int(time.time()))[-6:]
_n = 0


def cid(tag):
    global _n
    _n += 1
    return f"t{RUN}-{tag}-{_n}"[:32]


def A(method, path, params=None, body=None, **kw):
    return call(method, path, params, body, key=KEY, secret=SECRET, **kw)


def ok(r):
    st, d, h, ms = r
    assert st == 200 and isinstance(d, dict) and d.get("success"), (st, d)
    return d


def mark():
    return Decimal(call("GET", f"/v2/l2orderbook/{SYM}", {"depth": 1})[1]["result"]["buy"][0]["price"])


def px(p):
    return format((Decimal(p) / TICK).to_integral_value(rounding=ROUND_DOWN) * TICK, "f")


def place(**o):
    o.setdefault("product_id", PID)
    return A("POST", "/v2/orders", body=o)


def err(r):
    st, d, h, ms = r
    e = d.get("error") if isinstance(d, dict) else d
    return {"status": st, "error": e, "ms": ms}


def position_size():
    d = ok(A("GET", "/v2/positions", {"product_id": PID}))
    return d["result"].get("size", 0) if d["result"] else 0


def flatten():
    sz = position_size()
    if sz:
        place(size=abs(sz), side="sell" if sz > 0 else "buy", order_type="market_order", reduce_only=True, client_order_id=cid("flat"))
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    return position_size()


# ---------------- private WebSocket recorder (runs during all tests) ----------------
WS_EVENTS, WS_STATE = [], {}


def ws_recorder(stop):
    ws = websocket.create_connection(WS_PRIVATE, timeout=10, header=[f"User-Agent: {UA}"])
    ts = str(int(time.time()))
    sig = hmac.new(SECRET.encode(), ("GET" + ts + "/live").encode(), hashlib.sha256).hexdigest()
    ws.send(json.dumps({"type": "enable_heartbeat"}))
    ws.send(json.dumps({"type": "key-auth", "payload": {"api-key": KEY, "signature": sig, "timestamp": ts}}))
    ws.settimeout(1)
    while not stop.is_set():
        try:
            m = json.loads(ws.recv())
        except websocket.WebSocketTimeoutException:
            continue
        except Exception as e:  # noqa: BLE001
            WS_STATE["error"] = repr(e)
            break
        m["_rx"] = time.time()
        if m.get("type") == "heartbeat":
            continue
        WS_EVENTS.append(m)
        if m.get("type") == "key-auth":
            WS_STATE["auth"] = m
            if m.get("success"):
                ws.send(json.dumps({"type": "subscribe", "payload": {"channels": [
                    {"name": "orders", "symbols": ["all"]}, {"name": "positions", "symbols": ["all"]},
                    {"name": "v2/user_trades", "symbols": ["all"]}, {"name": "user_trades", "symbols": ["all"]},
                    {"name": "margins"}, {"name": "portfolio_margins", "symbols": [".DEXBTUSD"]}]}}))
    ws.close()


def ws_events_for(order_id=None, client_oid=None, since=0):
    out = []
    for m in WS_EVENTS:
        if m["_rx"] < since:
            continue
        if order_id and (m.get("order_id") == order_id or m.get("o") == order_id) or \
           client_oid and (m.get("client_order_id") == client_oid or m.get("c") == client_oid):
            out.append({k: m.get(k) for k in ("type", "action", "reason", "state", "unfilled_size", "seq_no", "s", "po", "R", "r", "se") if k in m}
                       | {"dt_ms": round((m["_rx"] - since) * 1000)})
    return out


# ---------------- tests ----------------
def t_balances():
    st, d, h, ms = A("GET", "/v2/wallet/balances")
    if st != 200:
        return "FAIL", {"status": st, "body": d, "hint": "ip_not_whitelisted -> whitelist the IP in body; invalid_api_key -> not a demo key?"}
    w = [{k: x[k] for k in ("asset_symbol", "balance", "available_balance", "blocked_margin")} for x in d["result"] if Decimal(x["balance"]) != 0]
    return {"non_zero_wallets": w, "meta": d.get("meta"), "ms": ms, "all_assets": [x["asset_symbol"] for x in d["result"]]}


def t_signature_variants():
    out = {}
    # query param order differs between signed string and URL
    ts = str(int(time.time()))
    path, q_signed = "/v2/orders", "?states=open&product_ids=%d" % PID
    sig = hmac.new(SECRET.encode(), ("GET" + ts + path + q_signed).encode(), hashlib.sha256).hexdigest()
    out["query_order_mismatch"] = err(call("GET", path, {"product_ids": PID, "states": "open"}, key=KEY, secret=SECRET, ts_override=ts, sign_override=sig))
    # signed without /v2 prefix
    sig = hmac.new(SECRET.encode(), ("GET" + ts + "/wallet/balances").encode(), hashlib.sha256).hexdigest()
    out["path_without_v2"] = err(call("GET", "/v2/wallet/balances", key=KEY, secret=SECRET, ts_override=ts, sign_override=sig))
    # lower-case method in prehash
    sig = hmac.new(SECRET.encode(), ("get" + ts + "/v2/wallet/balances").encode(), hashlib.sha256).hexdigest()
    out["lowercase_method"] = err(call("GET", "/v2/wallet/balances", key=KEY, secret=SECRET, ts_override=ts, sign_override=sig))
    # body signed compact but sent with spaces
    body = {"product_id": PID, "size": 1, "side": "buy", "order_type": "limit_order", "limit_price": px(mark() * Decimal("0.8")), "post_only": True}
    compact = json.dumps(body, separators=(",", ":"))
    sig = hmac.new(SECRET.encode(), ("POST" + ts + "/v2/orders" + compact).encode(), hashlib.sha256).hexdigest()
    import requests
    r = requests.post("https://cdn-ind.testnet.deltaex.org/v2/orders", data=json.dumps(body),
                      headers={"api-key": KEY, "timestamp": ts, "signature": sig, "User-Agent": UA, "Content-Type": "application/json"}, timeout=15)
    out["body_whitespace_mismatch"] = {"status": r.status_code, "body": r.text[:200]}
    # timestamps
    for off in (4, 6, 30, -10, -60):
        out[f"ts_offset_{off}s"] = err(A("GET", "/v2/wallet/balances", ts_override=str(int(time.time()) - off)))
    out["ts_in_ms"] = err(A("GET", "/v2/wallet/balances", ts_override=str(int(time.time() * 1000))))
    out["no_user_agent_signed"] = err(A("GET", "/v2/wallet/balances", ua=None, headers_override={"User-Agent": ""}))
    out["query_unsorted_ok"] = err(A("GET", "/v2/orders", {"states": "open", "product_ids": PID}))
    return out


def t_profile_and_prefs():
    return {"profile": err(A("GET", "/v2/profile")), "trading_preferences": A("GET", "/v2/users/trading_preferences")[:2],
            "sub_accounts": err(A("GET", "/v2/sub_accounts"))}


def t_leverage():
    out = {"get": A("GET", f"/v2/products/{PID}/orders/leverage")[1]}
    out["set_5_string"] = A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "5"})[1]
    out["set_10_int"] = A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": 10})[1]
    out["set_1000"] = err(A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "1000"}))
    out["set_0"] = err(A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "0"}))
    out["set_abc"] = err(A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "abc"}))
    out["set_2.5"] = A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "2.5"})[1]
    out["restore_10"] = A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "10"})[1]
    return out


def t_margin_mode():
    return {"set_isolated": A("PUT", "/v2/users/margin_mode", body={"margin_mode": "isolated"})[:2],
            "settings_modes": call("GET", "/v2/settings")[1]["result"]["allowed_margin_modes"]}


def t_limit_lifecycle():
    t0 = time.time()
    c = cid("life")
    p = px(mark() * Decimal("0.9"))
    st, d, h, ms = place(size=1, side="buy", order_type="limit_order", limit_price=p, post_only=True, client_order_id=c)
    assert st == 200, (st, d)
    o = d["result"]
    oid = o["id"]
    out = {"place_ms": ms, "order_keys": sorted(o.keys()), "state": o["state"], "created_at": o["created_at"],
           "limit_price_type": type(o["limit_price"]).__name__, "size_type": type(o["size"]).__name__}
    out["get_by_id"] = A("GET", f"/v2/orders/{oid}")[1]["result"]["state"]
    out["get_by_cid"] = A("GET", f"/v2/orders/client_order_id/{c}")[1]["result"]["id"] == oid
    lst = A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]
    out["in_open_list"] = any(x["id"] == oid for x in lst["result"])
    out["open_list_meta"] = lst.get("meta")
    e = A("PUT", "/v2/orders", body={"id": oid, "product_id": PID, "limit_price": px(Decimal(p) - 10), "size": 2})
    out["edit"] = {"status": e[0], "size": e[1].get("result", {}).get("size"), "price": e[1].get("result", {}).get("limit_price"),
                   "same_id": e[1].get("result", {}).get("id") == oid, "ms": e[3]}
    out["edit_without_size"] = err(A("PUT", "/v2/orders", body={"id": oid, "product_id": PID, "limit_price": px(Decimal(p) - 20)}))
    cx = A("DELETE", "/v2/orders", body={"id": oid, "product_id": PID})
    out["cancel"] = {"status": cx[0], "state": cx[1].get("result", {}).get("state"), "reason": cx[1].get("result", {}).get("cancellation_reason"), "ms": cx[3]}
    out["cancel_again"] = err(A("DELETE", "/v2/orders", body={"id": oid, "product_id": PID}))
    out["edit_cancelled"] = err(A("PUT", "/v2/orders", body={"id": oid, "product_id": PID, "limit_price": p, "size": 1}))
    out["get_after_cancel"] = A("GET", f"/v2/orders/{oid}")[1].get("result", {}).get("state")
    out["get_by_cid_after_cancel"] = err(A("GET", f"/v2/orders/client_order_id/{c}"))
    out["get_unknown_id"] = err(A("GET", "/v2/orders/999999999999"))
    out["get_unknown_cid"] = err(A("GET", "/v2/orders/client_order_id/nope-nope"))
    time.sleep(1.5)
    out["ws_events"] = ws_events_for(order_id=oid, since=t0)
    return out


def t_cancel_by_client_id():
    c = cid("ccid")
    place(size=1, side="buy", order_type="limit_order", limit_price=px(mark() * Decimal("0.9")), post_only=True, client_order_id=c)
    r = A("DELETE", "/v2/orders", body={"client_order_id": c, "product_id": PID})
    return {"status": r[0], "state": r[1].get("result", {}).get("state") if isinstance(r[1].get("result"), dict) else r[1]}


def t_client_order_id_rules():
    p = px(mark() * Decimal("0.9"))
    c = cid("dup")
    a = place(size=1, side="buy", order_type="limit_order", limit_price=p, post_only=True, client_order_id=c)
    b = place(size=1, side="buy", order_type="limit_order", limit_price=p, post_only=True, client_order_id=c)
    long = place(size=1, side="buy", order_type="limit_order", limit_price=p, post_only=True, client_order_id="x" * 33)
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True})
    reuse = place(size=1, side="buy", order_type="limit_order", limit_price=p, post_only=True, client_order_id=c)
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True})
    return {"first": a[0], "duplicate_while_open": err(b), "len_33": err(long), "reuse_after_cancel": reuse[0]}


def t_validation_errors():
    m = mark()
    far = px(m * Decimal("0.9"))
    base = dict(size=1, side="buy", order_type="limit_order", limit_price=far, post_only=True)
    cases = {
        "size_0": base | {"size": 0}, "size_1.5": base | {"size": 1.5}, "size_string": base | {"size": "1"},
        "negative_price": base | {"limit_price": "-5"}, "zero_price": base | {"limit_price": "0"},
        "price_off_tick": base | {"limit_price": str(Decimal(far) + Decimal("0.03"))},
        "price_as_number": base | {"limit_price": float(far)},
        "missing_side": {k: v for k, v in base.items() if k != "side"}, "bad_side": base | {"side": "long"},
        "bad_order_type": base | {"order_type": "limit"}, "tif_fok": base | {"time_in_force": "fok"},
        "both_id_and_symbol": base | {"product_symbol": SYM}, "unknown_symbol": base | {"product_id": None, "product_symbol": "NOPEUSD"},
        "limit_without_price": {k: v for k, v in base.items() if k != "limit_price"},
        "market_with_price": dict(size=1, side="buy", order_type="market_order", limit_price=far, client_order_id=cid("mwp")),
        "post_only_crossing": base | {"limit_price": px(m * Decimal("1.01"))},
        "reduce_only_no_position": base | {"reduce_only": True, "post_only": False},
        "over_position_limit": base | {"size": PROD["position_size_limit"] + 1},
        "price_above_band": dict(size=1, side="sell", order_type="limit_order", limit_price=px(m * 3), post_only=True),
        "huge_size_margin": base | {"size": PROD["position_size_limit"]},
        "stop_without_price": dict(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order"),
        "sl_wrong_side_of_market": dict(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", stop_price=px(m * Decimal("1.05"))),
        "bad_trigger_method": dict(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", stop_price=px(m * Decimal("0.9")), stop_trigger_method="index"),
    }
    out = {}
    for name, body in cases.items():
        body = {k: v for k, v in body.items() if v is not None}
        if "product_symbol" in body and body.get("product_symbol") == "NOPEUSD":
            r = A("POST", "/v2/orders", body=body)
        else:
            r = place(**body)
        out[name] = err(r) if r[0] != 200 else {"status": 200, "ACCEPTED_state": r[1]["result"]["state"], "id": r[1]["result"]["id"]}
    out["_cleanup_position_after"] = flatten()
    return out


def t_market_round_trip():
    t0 = time.time()
    c1 = cid("mbuy")
    b = place(size=1, side="buy", order_type="market_order", client_order_id=c1)
    assert b[0] == 200, b
    bo = b[1]["result"]
    t_resp = time.time()
    rt = {"buy_state": bo["state"], "buy_avg": bo.get("average_fill_price"), "unfilled": bo["unfilled_size"], "ms": b[3],
          "paid_commission": bo.get("paid_commission")}
    rt["position_immediate"] = A("GET", "/v2/positions", {"product_id": PID})[1]["result"]
    mg = A("GET", "/v2/positions/margined", {"product_ids": PID})[1]["result"]
    rt["margined_immediate"] = [{k: x.get(k) for k in ("size", "entry_price", "margin", "liquidation_price", "unrealized_pnl", "margin_mode")} for x in mg]
    time.sleep(3)
    rt["ws_after_buy"] = ws_events_for(order_id=bo["id"], client_oid=c1, since=t0)
    pos_ev = [m for m in WS_EVENTS if m.get("type") == "positions" and m["_rx"] >= t0]
    rt["ws_positions_events"] = [{k: m.get(k) for k in ("action", "reason", "size", "entry_price", "liquidation_price")} | {"dt_ms": round((m["_rx"] - t_resp) * 1000)} for m in pos_ev][:4]
    mar = [m for m in WS_EVENTS if m.get("type") == "margins" and m["_rx"] >= t0]
    rt["ws_margins_events"] = len(mar)
    rt["ws_margins_sample"] = {k: mar[0].get(k) for k in ("asset_symbol", "balance", "available_balance", "blocked_margin", "position_margin")} if mar else None
    fills = A("GET", "/v2/fills", {"product_ids": PID, "page_size": 5})[1]["result"]
    rt["fill_rest"] = {k: fills[0].get(k) for k in ("order_id", "size", "price", "role", "commission", "fill_type", "created_at")} if fills else None
    for _ in range(12):
        mg = A("GET", "/v2/positions/margined", {"product_ids": PID})[1]["result"]
        if mg:
            break
        time.sleep(1)
    rt["margined_after_wait"] = [{k: x.get(k) for k in ("size", "entry_price", "margin", "liquidation_price", "bankruptcy_price", "unrealized_pnl", "margin_mode", "auto_topup")} for x in mg]
    return rt


def t_position_controls():
    out = {"change_margin_add": A("POST", "/v2/positions/change_margin", body={"product_id": PID, "delta_margin": "5"})[:2]}
    out["change_margin_remove"] = A("POST", "/v2/positions/change_margin", body={"product_id": PID, "delta_margin": "-2"})[:2]
    out["auto_topup_on"] = A("PUT", "/v2/positions/auto_topup", body={"product_id": PID, "auto_topup": True})[:2]
    out["auto_topup_off"] = A("PUT", "/v2/positions/auto_topup", body={"product_id": PID, "auto_topup": False})[:2]
    return {k: (v[0], json.dumps(v[1])[:300]) if isinstance(v, tuple) else v for k, v in out.items()}


def t_stops_and_brackets():
    t0 = time.time()
    m = mark()
    out = {}
    br = A("POST", "/v2/orders/bracket", body={"product_id": PID, "stop_loss_order": {"order_type": "market_order", "stop_price": px(m * Decimal("0.9"))},
                                              "take_profit_order": {"order_type": "limit_order", "stop_price": px(m * Decimal("1.1")), "limit_price": px(m * Decimal("1.099"))},
                                              "bracket_stop_trigger_method": "mark_price"})
    out["bracket_on_position"] = (br[0], br[1])
    out["bracket_second"] = err(A("POST", "/v2/orders/bracket", body={"product_id": PID, "stop_loss_order": {"order_type": "market_order", "stop_price": px(m * Decimal("0.85"))}}))
    pend = A("GET", "/v2/orders", {"product_ids": PID, "states": "pending"})[1]["result"]
    out["pending_after_bracket"] = [{k: x.get(k) for k in ("id", "side", "size", "state", "stop_order_type", "stop_price", "limit_price", "order_type", "bracket_order", "reduce_only", "stop_trigger_method")} for x in pend]
    if pend:
        e = A("PUT", "/v2/orders/bracket", body={"id": pend[0]["id"], "product_id": PID, "bracket_stop_loss_price": px(m * Decimal("0.88"))})
        out["edit_bracket_put"] = (e[0], json.dumps(e[1])[:300])
        e2 = A("PUT", "/v2/orders", body={"id": pend[0]["id"], "product_id": PID, "size": pend[0]["size"], "stop_price": px(m * Decimal("0.87"))})
        out["edit_stop_via_put_orders"] = (e2[0], json.dumps(e2[1])[:300])
    sl = place(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", stop_price=px(m * Decimal("0.8")), stop_trigger_method="mark_price", reduce_only=True, client_order_id=cid("sl"))
    out["stop_loss_market"] = {"status": sl[0], "state": sl[1].get("result", {}).get("state"), "err": sl[1].get("error")}
    tp = place(size=1, side="sell", order_type="limit_order", stop_order_type="take_profit_order", stop_price=px(m * Decimal("1.2")), limit_price=px(m * Decimal("1.19")), stop_trigger_method="last_traded_price", reduce_only=True, client_order_id=cid("tp"))
    out["take_profit_limit"] = {"status": tp[0], "state": tp[1].get("result", {}).get("state"), "err": tp[1].get("error")}
    tr = place(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", trail_amount="1000", stop_trigger_method="mark_price", reduce_only=True, client_order_id=cid("trl"))
    res = tr[1].get("result", {})
    out["trailing_stop"] = {"status": tr[0], "state": res.get("state"), "stop_price": res.get("stop_price"), "trail_amount": res.get("trail_amount"), "err": tr[1].get("error")}
    entry = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), bracket_stop_loss_price=px(m * Decimal("0.85")),
                  bracket_take_profit_price=px(m * Decimal("0.95")), bracket_stop_trigger_method="mark_price", client_order_id=cid("ebr"))
    er = entry[1].get("result", {})
    out["entry_with_bracket"] = {"status": entry[0], "state": er.get("state"), "bracket_order": er.get("bracket_order"),
                                 "bsl": er.get("bracket_stop_loss_price"), "btp": er.get("bracket_take_profit_price"), "err": entry[1].get("error")}
    allp = A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"]
    out["open_pending_count"] = len(allp)
    out["order_types_filter_all_stop"] = len(A("GET", "/v2/orders", {"product_ids": PID, "order_types": "all_stop"})[1]["result"])
    time.sleep(1.5)
    out["ws_reasons_seen"] = sorted({str(m.get("reason")) for m in WS_EVENTS if m.get("type") == "orders" and m["_rx"] >= t0})
    out["ws_states_seen"] = sorted({str(m.get("state")) for m in WS_EVENTS if m.get("type") == "orders" and m["_rx"] >= t0})
    return out


def t_cancel_all_filters():
    before = len(A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"])
    r1 = A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": False, "cancel_reduce_only_orders": False})
    mid = len(A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"])
    r2 = A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    after = len(A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"])
    return {"before": before, "after_limit_only": mid, "after_all": after, "resp1": r1[1], "resp2": r2[1]}


def t_close_position():
    sz = position_size()
    out = {"size_before": sz}
    r = place(size=abs(sz) + 1, side="sell" if sz > 0 else "buy", order_type="market_order", reduce_only=True, client_order_id=cid("cl"))
    out["reduce_only_bigger_than_position"] = {"status": r[0], "state": r[1].get("result", {}).get("state"), "size": r[1].get("result", {}).get("size"),
                                               "unfilled": r[1].get("result", {}).get("unfilled_size"), "err": r[1].get("error")}
    out["size_after"] = position_size()
    out["reduce_only_flat"] = err(place(size=1, side="sell", order_type="market_order", reduce_only=True, client_order_id=cid("cl2")))
    return out


def t_ioc():
    m = mark()
    far = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), time_in_force="ioc", client_order_id=cid("ioc1"))
    fr = far[1].get("result", {})
    cross = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("1.002")), time_in_force="ioc", client_order_id=cid("ioc2"))
    cr = cross[1].get("result", {})
    out = {"ioc_far": {"status": far[0], "state": fr.get("state"), "reason": fr.get("cancellation_reason"), "err": far[1].get("error")},
           "ioc_cross": {"status": cross[0], "state": cr.get("state"), "avg": cr.get("average_fill_price"), "unfilled": cr.get("unfilled_size")}}
    out["flat_after"] = flatten()
    return out


def t_batch():
    m = mark()
    orders = [{"size": 1, "side": "buy", "order_type": "limit_order", "limit_price": px(m * Decimal(str(0.9 - i * 0.001))), "post_only": True, "client_order_id": cid(f"b{i}")} for i in range(3)]
    c = A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": orders})
    out = {"create": {"status": c[0], "ms": c[3], "shape": json.dumps(c[1])[:400]}}
    ids = [o["id"] for o in c[1].get("result", []) if isinstance(o, dict) and "id" in o]
    e = A("PUT", "/v2/orders/batch", body={"product_id": PID, "orders": [{"id": i, "limit_price": px(m * Decimal("0.89")), "size": 2} for i in ids]})
    out["edit"] = {"status": e[0], "shape": json.dumps(e[1])[:300]}
    d = A("DELETE", "/v2/orders/batch", body={"product_id": PID, "orders": [{"id": i} for i in ids]})
    out["delete"] = {"status": d[0], "shape": json.dumps(d[1])[:300]}
    mixed = [orders[0] | {"client_order_id": cid("bm1")}, orders[1] | {"client_order_id": cid("bm2"), "limit_price": "-1"}]
    mx = A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": mixed})
    out["partial_invalid"] = {"status": mx[0], "shape": json.dumps(mx[1])[:500]}
    io = A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": [orders[0] | {"time_in_force": "ioc", "client_order_id": cid("bi")}]})
    out["with_ioc"] = {"status": io[0], "shape": json.dumps(io[1])[:300]}
    big = [orders[0] | {"client_order_id": cid(f"bb{i}"), "limit_price": px(m * Decimal("0.8"))} for i in range(51)]
    bg = A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": big})
    out["51_orders"] = {"status": bg[0], "shape": json.dumps(bg[1])[:300]}
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    return out


def t_history_pagination():
    h = A("GET", "/v2/orders/history", {"product_ids": PID, "page_size": 60})
    f = A("GET", "/v2/fills", {"product_ids": PID, "page_size": 60})
    tx = A("GET", "/v2/wallet/transactions", {"page_size": 10})
    ids11 = ",".join(str(i) for i in range(1, 12))
    return {"history_n": len(h[1]["result"]), "history_meta": h[1].get("meta"), "history_states": sorted({x["state"] for x in h[1]["result"]}),
            "cancellation_reasons": sorted({str(x.get("cancellation_reason")) for x in h[1]["result"]}),
            "fills_n": len(f[1]["result"]), "fills_meta": f[1].get("meta"),
            "tx_types": sorted({x.get("transaction_type") for x in tx[1].get("result", [])}), "tx_sample": json.dumps(tx[1].get("result", [None])[0])[:300],
            "orders_11_ids": err(A("GET", "/v2/orders", {"product_ids": ids11}))}


def t_rate_headers():
    st, d, h, ms = A("GET", "/v2/wallet/balances")
    q = call("GET", "/v2/rate_limits/quota")[1]
    return {"rate_like_headers": {k: v for k, v in h.items() if "rate" in k.lower() or "limit" in k.lower()}, "quota": q}


def t_dead_man_switch():
    hb = f"tests-{RUN}"
    out = {"create": A("POST", "/v2/heartbeat/create", body={"heartbeat_id": hb, "impact": "products", "product_symbols": [SYM],
                                                             "config": [{"action": "cancel_orders", "unhealthy_count": 1}]})[:2]}
    out["ack"] = A("POST", "/v2/heartbeat", body={"heartbeat_id": hb, "ttl": 5000})[:2]
    out["get"] = A("GET", "/v2/heartbeat", {"heartbeat_id": hb})[:2]
    m = mark()
    lim = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), post_only=True, client_order_id=cid("dms"))[1]["result"]["id"]
    stp = place(size=1, side="buy", order_type="market_order", stop_order_type="stop_loss_order", stop_price=px(m * Decimal("1.2")), stop_trigger_method="mark_price", client_order_id=cid("dmss"))
    stp_id = stp[1].get("result", {}).get("id")
    out["stop_order_placed"] = (stp[0], stp[1].get("result", {}).get("state"), stp[1].get("error"))
    time.sleep(15)  # stop acking: ttl 5 s expired
    out["limit_state_after_expiry"] = A("GET", f"/v2/orders/{lim}")[1]["result"]["state"]
    out["limit_cancel_reason"] = A("GET", f"/v2/orders/{lim}")[1]["result"].get("cancellation_reason")
    if stp_id:
        out["stop_state_after_expiry"] = A("GET", f"/v2/orders/{stp_id}")[1]["result"]["state"]
    out["get_after_expiry"] = A("GET", "/v2/heartbeat", {"heartbeat_id": hb})[:2]
    lim2 = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), post_only=True, client_order_id=cid("dms2"))
    out["place_while_unhealthy"] = (lim2[0], lim2[1].get("result", {}).get("state"), lim2[1].get("error"))
    out["re_ack"] = A("POST", "/v2/heartbeat", body={"heartbeat_id": hb, "ttl": 30000})[:2]
    out["disable"] = A("POST", "/v2/heartbeat", body={"heartbeat_id": hb, "ttl": 0})[:2]
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    return {k: json.dumps(v, default=str)[:400] for k, v in out.items()}


def t_close_all_endpoint():
    b = place(size=1, side="buy", order_type="market_order", client_order_id=cid("ca"))
    uid = b[1].get("result", {}).get("user_id")
    r = A("POST", "/v2/positions/close_all", body={"close_all_portfolio": True, "close_all_isolated": True, "user_id": uid})
    time.sleep(1)
    return {"user_id_from_order": uid, "resp": (r[0], r[1]), "size_after": position_size()}


def t_ws_private_summary():
    types = {}
    for m in WS_EVENTS:
        k = (m.get("type"), m.get("action"))
        types.setdefault(str(k), {"n": 0, "sample": json.dumps({kk: vv for kk, vv in m.items() if kk != "_rx"})[:350]})
        types[str(k)]["n"] += 1
    return {"auth": WS_STATE.get("auth"), "ws_error": WS_STATE.get("error"), "by_type_action": types}


if __name__ == "__main__":
    stop = threading.Event()
    th = threading.Thread(target=ws_recorder, args=(stop,), daemon=True)
    th.start()
    time.sleep(4)
    first = S.run("A01", "signed GET wallet balances", t_balances)
    if S.results[-1]["status"] != "PASS":
        S.save()
        sys.exit("Auth failed - fix key / IP whitelist first (see detail above)")
    flatten()
    for tid, title, fn in [
        ("A02", "signature + timestamp variants", t_signature_variants),
        ("A03", "profile / prefs / sub-accounts", t_profile_and_prefs),
        ("A04", "leverage get/set/errors", t_leverage),
        ("A05", "margin mode", t_margin_mode),
        ("A06", "limit order full lifecycle", t_limit_lifecycle),
        ("A07", "cancel by client_order_id", t_cancel_by_client_id),
        ("A08", "client_order_id rules", t_client_order_id_rules),
        ("A09", "order validation errors (22 cases)", t_validation_errors),
        ("A10", "market buy 1 + position/fill/WS timing", t_market_round_trip),
        ("A11", "position margin + auto topup", t_position_controls),
        ("A12", "brackets, stops, TP, trailing", t_stops_and_brackets),
        ("A13", "cancel-all filters", t_cancel_all_filters),
        ("A14", "close position (reduce-only)", t_close_position),
        ("A15", "IOC orders", t_ioc),
        ("A16", "batch create/edit/delete + limits", t_batch),
        ("A17", "history / fills / transactions pagination", t_history_pagination),
        ("A18", "rate-limit headers + quota", t_rate_headers),
        ("A19", "dead man switch end-to-end", t_dead_man_switch),
        ("A20", "close_all positions endpoint", t_close_all_endpoint),
    ]:
        S.run(tid, title, fn)
    S.run("A99", "final flatten", lambda: {"position_after": flatten(),
                                          "open_orders": len(A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"])})
    time.sleep(2)
    S.run("AW", "private WebSocket events summary", t_ws_private_summary)
    stop.set()
    S.save()
