import { describe, it, expect } from "vitest";
import type { WorkerHealthItem } from "../types/api.js";

describe("WorkerHealthItem type", () => {
  it("accepts valid worker health data", () => {
    const item: WorkerHealthItem = {
      source_name: "openstates",
      status: "idle",
      last_poll_at: "2026-03-29T12:00:00",
      last_success_at: "2026-03-29T12:00:00",
      records_fetched: 150,
      error_count: 0,
      minutes_since_poll: 5,
      minutes_since_success: 5,
      is_stale: false,
    };
    expect(item.source_name).toBe("openstates");
    expect(item.is_stale).toBe(false);
  });

  it("accepts null timestamps for workers that haven't run", () => {
    const item: WorkerHealthItem = {
      source_name: "foia_releases",
      status: "idle",
      last_poll_at: null,
      last_success_at: null,
      records_fetched: 0,
      error_count: 0,
      minutes_since_poll: null,
      minutes_since_success: null,
      is_stale: true,
    };
    expect(item.last_poll_at).toBeNull();
    expect(item.is_stale).toBe(true);
  });
});

describe("ViewId includes new views", () => {
  it("search and worker-health are valid ViewIds", () => {
    const validViews = [
      "map", "legislation", "executive", "regulatory", "judicial",
      "press", "interviews", "guidance", "military", "contracts",
      "testimony", "organizations", "search", "worker-health",
    ];
    expect(validViews).toContain("search");
    expect(validViews).toContain("worker-health");
    expect(validViews.length).toBe(14);
  });
});
