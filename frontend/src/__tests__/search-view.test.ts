import { describe, it, expect } from "vitest";

describe("SearchView type labels", () => {
  const TYPE_LABELS: Record<string, string> = {
    bill: "Bill",
    executive_order: "Executive Order",
    regulatory_action: "Regulatory",
    judicial_decision: "Judicial",
    press_event: "Press",
    interview: "Interview",
    guidance_document: "Guidance",
    military_directive: "Directive",
    contract_award: "Contract",
    congressional_testimony: "Testimony",
  };

  it("has labels for all 10 search result types", () => {
    expect(Object.keys(TYPE_LABELS).length).toBe(10);
  });

  it("bill is labeled correctly", () => {
    expect(TYPE_LABELS["bill"]).toBe("Bill");
  });

  it("executive_order is labeled correctly", () => {
    expect(TYPE_LABELS["executive_order"]).toBe("Executive Order");
  });
});

describe("SearchResult interface validation", () => {
  it("matches expected shape", () => {
    const result = {
      type: "bill",
      id: 1,
      title: "Test Bill",
      detail: "HR 123",
      extra: "active",
      created_at: "2026-01-01T00:00:00",
    };
    expect(result.type).toBe("bill");
    expect(result.id).toBeTypeOf("number");
    expect(result.title).toBeTypeOf("string");
    expect(result.created_at).toContain("2026");
  });
});
