import { describe, expect, it } from "vitest";
import { score } from "./Overlays";

describe("palette score", () => {
  const rank = (labels: string[], q: string) =>
    labels.map((l) => [l, score(l, q)] as const).filter(([, s]) => s > 0).sort((a, b) => b[1] - a[1]).map(([l]) => l);

  it("a word-start substring beats a scattered subsequence", () => {
    expect(rank(["Open the plain no-JS page", "Go to ETHUSD"], "eth")[0]).toBe("Go to ETHUSD");
  });
  it("non-matches are dropped", () => {
    expect(score("Show trades", "xyz")).toBe(0);
  });
  it("subsequence still matches", () => {
    expect(score("Switch to light theme", "swlt")).toBeGreaterThan(0);
  });
  it("empty query keeps everything", () => {
    expect(score("anything", "")).toBe(1);
  });
});
