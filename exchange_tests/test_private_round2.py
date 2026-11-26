"""Round 2 authenticated tests: follow-ups on surprises found by test_private.py. DEMO only."""
import json
import time
from decimal import Decimal

import test_private as T  # reuses key loading, helpers, and starts nothing on import except module setup
from common import Suite

S = Suite("private_round2")
A, place, px, mark, err, cid, flatten, PID = T.A, T.place, T.px, T.mark, T.err, T.cid, T.flatten, T.PID


def t_sig_window():
    out = {}
    for off in (5, 7, 8, 9, 10, 12, 15, 20, 25):
        out[f"past_{off}s"] = A("GET", "/v2/wallet/balances", ts_override=str(int(time.time()) - off))[0]
    for off in (1, 2, 3, 5, 8):
        out[f"future_{off}s"] = A("GET", "/v2/wallet/balances", ts_override=str(int(time.time()) + off))[0]
    return out


def t_stored_values():
    m = mark()
    far = Decimal(px(m * Decimal("0.9")))
    out = {}
    for name, body in {
        "zero_price": {"limit_price": "0"},
        "off_tick_+0.03": {"limit_price": str(far + Decimal("0.03"))},
        "off_tick_+0.07": {"limit_price": str(far + Decimal("0.07"))},
        "price_as_float": {"limit_price": float(far)},
        "size_as_string": {"size": "1"},
        "both_id_and_symbol_mismatch": {"product_symbol": "ETHUSD"},
    }.items():
        b = {"size": 1, "side": "buy", "order_type": "limit_order", "limit_price": str(far), "post_only": True, "client_order_id": cid("sv")} | body
        r = place(**b)
        res = r[1].get("result") or {}
        out[name] = {"status": r[0], "sent_price": b["limit_price"], "stored_price": res.get("limit_price"), "state": res.get("state"),
                     "product": res.get("product_symbol"), "err": r[1].get("error")}
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    return out


def t_trailing_and_brackets():
    out = {"flat_start": flatten()}
    m = mark()
    # entry order with attached bracket while flat
    e = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), bracket_stop_loss_price=px(m * Decimal("0.85")),
              bracket_take_profit_price=px(m * Decimal("0.95")), bracket_stop_trigger_method="mark_price", client_order_id=cid("ebr"))
    er = e[1].get("result") or {}
    out["entry_with_bracket"] = {"status": e[0], "state": er.get("state"), "bracket_order": er.get("bracket_order"),
                                 "bsl": er.get("bracket_stop_loss_price"), "btp": er.get("bracket_take_profit_price"), "err": e[1].get("error")}
    if er.get("id"):
        eb = A("PUT", "/v2/orders/bracket", body={"id": er["id"], "product_id": PID, "bracket_stop_loss_price": px(m * Decimal("0.84")),
                                                 "bracket_take_profit_price": px(m * Decimal("0.96")), "bracket_stop_trigger_method": "mark_price"})
        out["edit_bracket_of_entry"] = {"status": eb[0], "body": json.dumps(eb[1])[:300]}
        out["entry_after_edit"] = {k: A("GET", f"/v2/orders/{er['id']}")[1]["result"].get(k) for k in ("bracket_stop_loss_price", "bracket_take_profit_price")}
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    # open 1 contract, then trailing stop with negative trail
    place(size=1, side="buy", order_type="market_order", client_order_id=cid("tb"))
    m = mark()
    tr = place(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", trail_amount="-1000",
               stop_trigger_method="mark_price", reduce_only=True, client_order_id=cid("trl"))
    t = tr[1].get("result") or {}
    out["trailing_sell_neg"] = {"status": tr[0], "state": t.get("state"), "stop_price": t.get("stop_price"), "trail_amount": t.get("trail_amount"),
                                "mark": str(m), "err": tr[1].get("error")}
    trp = place(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", trail_amount="1000",
                stop_trigger_method="mark_price", reduce_only=True, client_order_id=cid("trl2"))
    out["trailing_sell_pos"] = err(trp)
    # SL edit via PUT /v2/orders
    sl = place(size=1, side="sell", order_type="market_order", stop_order_type="stop_loss_order", stop_price=px(m * Decimal("0.8")),
               stop_trigger_method="mark_price", reduce_only=True, client_order_id=cid("sle"))
    sid = (sl[1].get("result") or {}).get("id")
    ed = A("PUT", "/v2/orders", body={"id": sid, "product_id": PID, "size": 1, "stop_price": px(m * Decimal("0.79"))})
    out["edit_sl_stop_price"] = {"status": ed[0], "new_stop": (ed[1].get("result") or {}).get("stop_price"), "err": ed[1].get("error")}
    # position bracket, then edit the bracket legs
    b = A("POST", "/v2/orders/bracket", body={"product_id": PID, "stop_loss_order": {"order_type": "market_order", "stop_price": px(m * Decimal("0.9"))},
                                             "take_profit_order": {"order_type": "market_order", "stop_price": px(m * Decimal("1.1"))}})
    out["position_bracket"] = b[0]
    legs = b[1].get("result") or {}
    slid = (legs.get("stop_loss_order") or {}).get("id")
    if slid:
        e1 = A("PUT", "/v2/orders/bracket", body={"id": slid, "product_id": PID, "bracket_stop_loss_price": px(m * Decimal("0.88"))})
        out["edit_bracket_leg_via_bracket_put"] = {"status": e1[0], "body": json.dumps(e1[1])[:200]}
        e2 = A("PUT", "/v2/orders", body={"id": slid, "product_id": PID, "size": 1, "stop_price": px(m * Decimal("0.88"))})
        out["edit_bracket_leg_via_orders_put"] = {"status": e2[0], "new_stop": (e2[1].get("result") or {}).get("stop_price"), "err": e2[1].get("error")}
    # what happens to bracket legs when the position closes?
    flat_sz = T.position_size()
    place(size=abs(flat_sz), side="sell", order_type="market_order", reduce_only=True, client_order_id=cid("cl"))
    time.sleep(2)
    left = A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"]
    out["orders_left_after_position_closed"] = [{k: x.get(k) for k in ("stop_order_type", "bracket_order", "reduce_only", "state")} for x in left]
    out["flat_end"] = flatten()
    return out


def t_batch_details():
    m = mark()
    out = {}
    mixed = [{"size": 1, "side": "buy", "order_type": "limit_order", "limit_price": px(m * Decimal("0.9")), "post_only": True, "client_order_id": cid("bm1")},
             {"size": 1, "side": "buy", "order_type": "limit_order", "limit_price": px(m * Decimal("1.05")), "post_only": True, "client_order_id": cid("bm2")}]
    r = A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": mixed})
    out["one_ok_one_postonly_cross"] = {"status": r[0], "items": [{k: x.get(k) for k in ("client_order_id", "state", "cancellation_reason", "id", "error", "success")} for x in (r[1].get("result") or [])],
                                        "top_err": r[1].get("error")}
    A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "200"})
    big = [{"size": 1, "side": "buy", "order_type": "limit_order", "limit_price": px(m * Decimal("0.8") - i), "post_only": True, "client_order_id": cid(f"bb{i}")} for i in range(51)]
    out["51_orders_lev200"] = err(A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": big}))
    r50 = A("POST", "/v2/orders/batch", body={"product_id": PID, "orders": big[:50]})
    out["50_orders_lev200"] = {"status": r50[0], "n": len(r50[1].get("result") or []), "ms": r50[3], "err": r50[1].get("error")}
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    A("POST", f"/v2/products/{PID}/orders/leverage", body={"leverage": "10"})
    out["open_after_cleanup"] = len(A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"])
    return out


def t_dead_man_switch():
    hb = f"t2-{T.RUN}"
    out = {}
    c = A("POST", "/v2/heartbeat/create", body={"heartbeat_id": hb, "impact": "products", "product_symbols": [T.SYM], "default_ttl": 10000,
                                               "config": [{"action": "cancel_orders", "unhealthy_count": 1}]})
    out["create"] = (c[0], c[1])
    if c[0] != 200:
        c = A("POST", "/v2/heartbeat/create", body={"heartbeat_id": hb, "impact": "contracts", "contract_types": ["perpetual_futures"], "default_ttl": 10000,
                                                   "config": [{"action": "cancel_orders", "unhealthy_count": 1}]})
        out["create_contracts"] = (c[0], c[1])
    a = A("POST", "/v2/heartbeat", body={"heartbeat_id": hb, "ttl": 10000})
    out["ack"] = (a[0], a[1])
    out["get"] = A("GET", "/v2/heartbeat", {"heartbeat_id": hb})[1]
    m = mark()
    lim = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), post_only=True, client_order_id=cid("dms"))[1]["result"]["id"]
    stp = place(size=1, side="buy", order_type="market_order", stop_order_type="stop_loss_order", stop_price=px(m * Decimal("1.2")),
                stop_trigger_method="mark_price", client_order_id=cid("dmss"))[1].get("result", {}).get("id")
    t0 = time.time()
    states = []
    while time.time() - t0 < 40:
        o = A("GET", f"/v2/orders/{lim}")[1]["result"]
        states.append((round(time.time() - t0, 1), o["state"], o.get("cancellation_reason")))
        if o["state"] == "cancelled":
            break
        time.sleep(2)
    out["limit_timeline_after_last_ack"] = states
    if stp:
        so = A("GET", f"/v2/orders/{stp}")[1]["result"]
        out["stop_after"] = (so["state"], so.get("cancellation_reason"))
    out["get_after_expiry"] = A("GET", "/v2/heartbeat", {"heartbeat_id": hb})[1]
    p2 = place(size=1, side="buy", order_type="limit_order", limit_price=px(m * Decimal("0.9")), post_only=True, client_order_id=cid("dms2"))
    out["place_while_unhealthy"] = (p2[0], (p2[1].get("result") or {}).get("state"), p2[1].get("error"))
    out["re_ack"] = A("POST", "/v2/heartbeat", body={"heartbeat_id": hb, "ttl": 10000})[1]
    out["disable_ttl0"] = A("POST", "/v2/heartbeat", body={"heartbeat_id": hb, "ttl": 0})[1]
    out["get_after_disable"] = A("GET", "/v2/heartbeat", {"heartbeat_id": hb})[1]
    A("DELETE", "/v2/orders/all", body={"product_id": PID, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    return {k: json.dumps(v, default=str)[:700] for k, v in out.items()}


def t_margin_mode_and_misc():
    uid = A("GET", "/v2/users/trading_preferences")[1]["result"]["user_id"]
    out = {"user_id": uid}
    out["margin_mode_isolated_with_uid"] = A("PUT", "/v2/users/margin_mode", body={"margin_mode": "isolated", "subaccount_user_id": str(uid)})[:2]
    out["profile"] = json.dumps(A("GET", "/v2/profile")[1])[:300]
    out["sub_accounts"] = json.dumps(A("GET", "/v2/sub_accounts")[1])[:300]
    out["fills_page_size_100"] = len(A("GET", "/v2/fills", {"page_size": 100})[1]["result"])
    out["history_page_size_100"] = len(A("GET", "/v2/orders/history", {"page_size": 100})[1]["result"])
    tx = A("GET", "/v2/wallet/transactions", {"page_size": 3})[1]["result"]
    out["tx_full_sample"] = tx[0] if tx else None
    return {k: (json.dumps(v, default=str)[:600] if not isinstance(v, (int, str)) else v) for k, v in out.items()}


def t_order_ws_fields():
    since = time.time()
    c = cid("wsf")
    o = place(size=1, side="buy", order_type="limit_order", limit_price=px(mark() * Decimal("0.9")), post_only=True, client_order_id=c)[1]["result"]
    t_rest = time.time()
    A("DELETE", "/v2/orders", body={"id": o["id"], "product_id": PID})
    time.sleep(2)
    evs = [m for m in T.WS_EVENTS if m.get("type") == "orders" and m["_rx"] >= since and m.get("client_order_id") == c]
    return {"n": len(evs), "keys": sorted(evs[0].keys()) if evs else None, "id_field": evs[0].get("id") == o["id"] if evs else None,
            "actions": [(e.get("action"), e.get("state"), e.get("reason"), e.get("seq_no"), round((e["_rx"] - t_rest) * 1000)) for e in evs]}


if __name__ == "__main__":
    import threading
    stop = threading.Event()
    threading.Thread(target=T.ws_recorder, args=(stop,), daemon=True).start()
    time.sleep(4)
    flatten()
    for tid, title, fn in [
        ("B01", "signature timestamp window", t_sig_window),
        ("B02", "what the exchange stores for odd inputs", t_stored_values),
        ("B03", "trailing stops, entry brackets, bracket edits", t_trailing_and_brackets),
        ("B04", "batch per-item results and 50/51 limit", t_batch_details),
        ("B05", "dead man switch with default_ttl", t_dead_man_switch),
        ("B06", "margin mode, profile, page sizes, tx", t_margin_mode_and_misc),
        ("B07", "orders WS event fields + latency", t_order_ws_fields),
    ]:
        S.run(tid, title, fn)
    S.run("B99", "final state", lambda: {"position": flatten(), "open_orders": len(A("GET", "/v2/orders", {"product_ids": PID, "states": "open,pending"})[1]["result"]),
                                         "balance": A("GET", "/v2/wallet/balances")[1]["meta"]["net_equity"]})
    stop.set()
    S.save()
