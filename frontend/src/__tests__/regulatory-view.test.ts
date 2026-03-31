import { describe, it, expect, vi, beforeEach } from "vitest";

describe("regulatory view comment progress", () => {
  function commentProgress(start: string | null, end: string | null): number | null {
    if (!start || !end) return null;
    const s = new Date(start).getTime();
    const e = new Date(end).getTime();
    const now = Date.now();
    if (now < s) return 0;
    if (now > e) return 100;
    return Math.round(((now - s) / (e - s)) * 100);
  }

  it("returns null when no dates", () => {
    expect(commentProgress(null, null)).toBeNull();
    expect(commentProgress("2026-01-01", null)).toBeNull();
    expect(commentProgress(null, "2026-12-31")).toBeNull();
  });

  it("returns 100 when past end date", () => {
    const result = commentProgress("2020-01-01", "2020-06-01");
    expect(result).toBe(100);
  });

  it("returns 0 when before start date", () => {
    const result = commentProgress("2099-01-01", "2099-06-01");
    expect(result).toBe(0);
  });

  it("returns value between 0 and 100 for active period", () => {
    const now = new Date();
    const start = new Date(now.getTime() - 86400000 * 30).toISOString();
    const end = new Date(now.getTime() + 86400000 * 30).toISOString();
    const result = commentProgress(start, end);
    expect(result).not.toBeNull();
    expect(result!).toBeGreaterThanOrEqual(0);
    expect(result!).toBeLessThanOrEqual(100);
  });
});
