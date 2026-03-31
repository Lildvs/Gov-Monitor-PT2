import { describe, it, expect } from "vitest";
import { buildQuery } from "../api/client.js";

describe("buildQuery", () => {
  it("returns empty string for empty params", () => {
    expect(buildQuery({})).toBe("");
  });

  it("returns empty string when all values are null/undefined", () => {
    expect(buildQuery({ a: null, b: undefined })).toBe("");
  });

  it("builds query string from params", () => {
    const result = buildQuery({ limit: 50, offset: 0 });
    expect(result).toContain("limit=50");
    expect(result).toContain("offset=0");
    expect(result.startsWith("?")).toBe(true);
  });

  it("filters out null values", () => {
    const result = buildQuery({ limit: 50, status: null });
    expect(result).toContain("limit=50");
    expect(result).not.toContain("status");
  });

  it("handles string values", () => {
    const result = buildQuery({ status: "active" });
    expect(result).toBe("?status=active");
  });
});
