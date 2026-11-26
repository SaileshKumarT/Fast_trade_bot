import { useCallback, useEffect, useRef, useState } from "react";
import { fetchSnapshot, nextDelay } from "../api/client";
import type { Snapshot } from "../api/types";

export interface Feed {
  snapshot: Snapshot | null;
  /** Wall-clock ms of the last successful response (200 or 304). */
  lastOkAt: number | null;
  latencyMs: number | null;
  failures: number;
  error: string | null;
  polls: number;
  notModified: number;
  refresh: () => void;
}

/** Polls the read-only snapshot. Uses ETags, pauses to a slow beat while the tab is hidden, backs off on errors. */
export function useSnapshot(): Feed {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [state, setState] = useState({ lastOkAt: null as number | null, latencyMs: null as number | null, failures: 0, error: null as string | null, polls: 0, notModified: 0 });
  const etag = useRef<string | null>(null);
  const failures = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const inflight = useRef<AbortController | null>(null);

  const tick = useCallback(async () => {
    window.clearTimeout(timer.current);
    inflight.current?.abort();
    const ctl = new AbortController();
    inflight.current = ctl;
    const watchdog = window.setTimeout(() => ctl.abort(), 8000);
    try {
      const r = await fetchSnapshot(etag.current, ctl.signal);
      failures.current = 0;
      if (r.kind === "data") {
        etag.current = r.etag;
        setSnapshot(r.snapshot);
      }
      setState((s) => ({
        lastOkAt: Date.now(),
        latencyMs: r.latencyMs,
        failures: 0,
        error: null,
        polls: s.polls + 1,
        notModified: s.notModified + (r.kind === "unchanged" ? 1 : 0),
      }));
    } catch (e) {
      if (ctl.signal.aborted && inflight.current !== ctl) return; // superseded by a newer poll
      failures.current += 1;
      setState((s) => ({ ...s, failures: failures.current, error: e instanceof Error ? e.message : String(e), polls: s.polls + 1 }));
    } finally {
      window.clearTimeout(watchdog);
      if (inflight.current === ctl) {
        inflight.current = null;
        timer.current = window.setTimeout(tick, nextDelay(failures.current, document.hidden));
      }
    }
  }, []);

  useEffect(() => {
    void tick();
    const onVis = () => {
      if (!document.hidden) void tick(); // catch up immediately when the tab comes back
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      window.clearTimeout(timer.current);
      inflight.current?.abort();
    };
  }, [tick]);

  return { snapshot, ...state, refresh: () => void tick() };
}
