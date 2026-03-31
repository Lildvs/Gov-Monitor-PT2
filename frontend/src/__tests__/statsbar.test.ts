import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderStatsBar } from "../components/statsbar.js";
import type { StatsResponse } from "../types/api.js";

describe("renderStatsBar", () => {
  let container: HTMLElement;

  beforeEach(() => {
    container = document.createElement("div");
  });

  it("renders stat cells when stats provided", () => {
    const stats: StatsResponse = {
      bills: { last_7_days: 10, last_30_days: 50, last_90_days: 200 },
      executive_orders: { last_7_days: 2, last_30_days: 5, last_90_days: 10 },
      regulatory_actions: { last_7_days: 3, last_30_days: 12, last_90_days: 40 },
      guidance_documents: { last_7_days: 1, last_30_days: 4, last_90_days: 8 },
      judicial_decisions: { last_7_days: 5, last_30_days: 20, last_90_days: 60 },
      press_events: { last_7_days: 15, last_30_days: 80, last_90_days: 300 },
      interviews: { last_7_days: 7, last_30_days: 30, last_90_days: 90 },
      jurisdictions: { last_7_days: 0, last_30_days: 0, last_90_days: 52 },
      organizations: { last_7_days: 0, last_30_days: 5, last_90_days: 100 },
    };

    renderStatsBar(container, stats, vi.fn());

    const cells = container.querySelectorAll(".stat-cell");
    expect(cells.length).toBe(8);
  });

  it("renders zero values when stats is null", () => {
    renderStatsBar(container, null, vi.fn());
    const cells = container.querySelectorAll(".stat-cell");
    expect(cells.length).toBe(8);

    const values = container.querySelectorAll(".stat-cell__value");
    for (const v of values) {
      expect(v.textContent).toBe("0");
    }
  });

  it("calls onClick handler when cell is clicked", () => {
    const onClick = vi.fn();
    renderStatsBar(container, null, onClick);

    const firstCell = container.querySelector(".stat-cell") as HTMLElement;
    firstCell.click();

    expect(onClick).toHaveBeenCalledWith("legislation");
  });
});
