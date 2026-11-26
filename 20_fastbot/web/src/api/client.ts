import type { Snapshot } from "./types";

export const SNAPSHOT_URL = "/api/v1/snapshot";

export type FetchResult =
  | { kind: "data"; snapshot: Snapshot; etag: string | null; latencyMs: number }
  | { kind: "unchanged"; latencyMs: number };

/** One conditional GET. Throws on network/HTTP/shape errors so the poller can back off. */
export async function fetchSnapshot(etag: string | null, signal?: AbortSignal): Promise<FetchResult> {
  const started = performance.now();
  const res = await fetch(SNAPSHOT_URL, {
    method: "GET",
    headers: etag ? { "If-None-Match": etag, Accept: "application/json" } : { Accept: "application/json" },
    cache: "no-cache",
    credentials: "same-origin",
    signal,
  });
  const latencyMs = performance.now() - started;
  if (res.status === 304) return { kind: "unchanged", latencyMs };
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const body = (await res.json()) as Snapshot;
  if (typeof body !== "object" || body === null || body.schema !== 1) throw new Error("unexpected snapshot schema");
  return { kind: "data", snapshot: body, etag: res.headers.get("ETag"), latencyMs };
}

/** Poll delay: fast while visible, slow while hidden, exponential backoff (capped) after failures. */
export function nextDelay(failures: number, hidden: boolean, baseMs = 2000): number {
  if (failures > 0) return Math.min(30_000, baseMs * 2 ** Math.min(failures, 4));
  return hidden ? 15_000 : baseMs;
}
