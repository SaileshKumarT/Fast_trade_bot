import { useCallback, useEffect, useRef, useState } from "react";
import type { Snapshot } from "../api/types";
import { fmtUsd, num } from "../lib/format";
import type { Toast } from "../components/Overlays";

/** What changed between two snapshots that a human should notice. Pure, so it is unit-tested. */
export function diffSnapshots(prev: Snapshot, next: Snapshot): Omit<Toast, "id">[] {
  const out: Omit<Toast, "id">[] = [];
  const before = new Map(prev.trades.map((t) => [t.id, t]));
  for (const t of next.trades) {
    const old = before.get(t.id);
    if (!old) {
      out.push({ tone: "info", title: `${t.side === "buy" ? "Long" : "Short"} ${t.symbol} opened`, body: `${t.size} contract @ ${t.entry_price ?? "?"}` });
    } else if (old.exit_ts === null && t.exit_ts !== null) {
      const pnl = num(t.pnl_usd);
      out.push({ tone: pnl !== null && pnl < 0 ? "down" : "up", title: `${t.symbol} closed ${fmtUsd(pnl, 3, true)}`, body: t.reason ?? "exit" });
    }
  }
  const newest = prev.events[0]?.ts ?? 0;
  for (const e of next.events) {
    if (e.ts <= newest) break; // events arrive newest first
    if (e.level === "ERROR" || e.level === "CRITICAL") {
      out.push({ tone: "down", title: `${e.level}: ${e.kind}`, body: String(e.data.symbol ?? e.data.error ?? "") });
    }
  }
  const ks0 = prev.health?.kill_state, ks1 = next.health?.kill_state;
  if (ks0 && ks1 && ks0 !== ks1) {
    out.push({ tone: ks1 === "NORMAL" ? "up" : "warn", title: `Kill state ${ks0} → ${ks1}`, body: next.guard?.reason ?? "" });
  }
  const l0 = prev.liveness.state, l1 = next.liveness.state;
  if (l0 !== l1 && (l1 === "stale" || l1 === "stopped" || l0 !== "running")) {
    out.push({ tone: l1 === "running" ? "up" : "warn", title: `Bot ${l1}`, body: next.liveness.label });
  }
  return out;
}

export function useNotifications(snapshot: Snapshot | null) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const prev = useRef<Snapshot | null>(null);
  const seq = useRef(0);

  const dismiss = useCallback((id: number) => setToasts((ts) => ts.filter((t) => t.id !== id)), []);

  useEffect(() => {
    if (!snapshot) return;
    const p = prev.current;
    prev.current = snapshot;
    if (!p) return; // nothing to announce on first load
    const fresh = diffSnapshots(p, snapshot).slice(0, 4).map((t) => ({ ...t, id: ++seq.current }));
    if (!fresh.length) return;
    setToasts((ts) => [...ts, ...fresh].slice(-4));
    for (const t of fresh) window.setTimeout(() => dismiss(t.id), 6000);
  }, [snapshot, dismiss]);

  return { toasts, dismiss };
}
