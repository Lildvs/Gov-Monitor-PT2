import { describe, it, expect } from "vitest";
import { formatDate, formatDateTime, formatCents, truncate, statusColor } from "../utils/format.js";

describe("formatDate", () => {
  it("returns em-dash for null", () => {
    expect(formatDate(null)).toBe("—");
  });

  it("returns em-dash for undefined", () => {
    expect(formatDate(undefined)).toBe("—");
  });

  it("formats valid ISO date", () => {
    const result = formatDate("2026-03-15T12:00:00Z");
    expect(result).toContain("Mar");
    expect(result).toContain("2026");
  });
});

describe("formatDateTime", () => {
  it("returns em-dash for null", () => {
    expect(formatDateTime(null)).toBe("—");
  });

  it("formats valid ISO datetime", () => {
    const result = formatDateTime("2026-03-15T14:30:00Z");
    expect(result).toContain("2026");
  });
});

describe("formatCents", () => {
  it("returns em-dash for null", () => {
    expect(formatCents(null)).toBe("—");
  });

  it("returns em-dash for undefined", () => {
    expect(formatCents(undefined)).toBe("—");
  });

  it("formats cents to dollars", () => {
    const result = formatCents(150000);
    expect(result).toContain("1,500");
  });

  it("formats zero", () => {
    const result = formatCents(0);
    expect(result).toContain("0");
  });
});

describe("truncate", () => {
  it("returns empty string for null", () => {
    expect(truncate(null)).toBe("");
  });

  it("returns empty string for undefined", () => {
    expect(truncate(undefined)).toBe("");
  });

  it("does not truncate short text", () => {
    expect(truncate("hello")).toBe("hello");
  });

  it("truncates long text with ellipsis", () => {
    const long = "a".repeat(300);
    const result = truncate(long, 200);
    expect(result.length).toBe(201);
    expect(result.endsWith("…")).toBe(true);
  });
});

describe("statusColor", () => {
  it("returns active color for active status", () => {
    expect(statusColor("active")).toBe("var(--color-active)");
  });

  it("returns active color for signed status", () => {
    expect(statusColor("Signed")).toBe("var(--color-active)");
  });

  it("returns pending color for introduced", () => {
    expect(statusColor("Introduced")).toBe("var(--color-pending)");
  });

  it("returns error color for vetoed", () => {
    expect(statusColor("Vetoed")).toBe("var(--color-error)");
  });

  it("returns neutral for unknown", () => {
    expect(statusColor("unknown")).toBe("var(--color-neutral)");
  });
});
