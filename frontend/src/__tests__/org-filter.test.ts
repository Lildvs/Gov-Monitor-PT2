import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderOrgFilter } from "../components/org-filter.js";
import type { Organization } from "../types/api.js";

function makeOrg(id: number, name: string, abbr: string | null = null): Organization {
  return {
    id,
    name,
    abbreviation: abbr,
    org_type: "department",
    branch: null,
    parent_id: null,
    website_url: null,
    description: null,
    is_active: true,
    federal_register_id: null,
    govman_entity_id: null,
    address: null,
    logo_url: null,
    budget_authority_cents: null,
    total_obligations_cents: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

describe("renderOrgFilter", () => {
  let container: HTMLElement;

  beforeEach(() => {
    container = document.createElement("div");
  });

  it("renders select with All option", () => {
    renderOrgFilter(container, [], null, vi.fn());
    const select = container.querySelector("select") as HTMLSelectElement;
    expect(select).not.toBeNull();
    expect(select.options.length).toBe(1);
    expect(select.options[0]!.textContent).toBe("All Organizations");
  });

  it("renders organizations sorted by name", () => {
    const orgs = [
      makeOrg(2, "Department of Defense", "DOD"),
      makeOrg(1, "Department of Agriculture", "USDA"),
    ];

    renderOrgFilter(container, orgs, null, vi.fn());
    const select = container.querySelector("select") as HTMLSelectElement;

    expect(select.options.length).toBe(3);
    expect(select.options[1]!.textContent).toContain("Agriculture");
    expect(select.options[2]!.textContent).toContain("Defense");
  });

  it("pre-selects the given organization", () => {
    const orgs = [makeOrg(5, "FBI")];
    renderOrgFilter(container, orgs, 5, vi.fn());
    const select = container.querySelector("select") as HTMLSelectElement;
    expect(select.value).toBe("5");
  });

  it("calls onChange with org id", () => {
    const onChange = vi.fn();
    const orgs = [makeOrg(3, "NSA")];
    renderOrgFilter(container, orgs, null, onChange);

    const select = container.querySelector("select") as HTMLSelectElement;
    select.value = "3";
    select.dispatchEvent(new Event("change"));

    expect(onChange).toHaveBeenCalledWith(3);
  });

  it("calls onChange with null for All", () => {
    const onChange = vi.fn();
    const orgs = [makeOrg(3, "NSA")];
    renderOrgFilter(container, orgs, 3, onChange);

    const select = container.querySelector("select") as HTMLSelectElement;
    select.value = "";
    select.dispatchEvent(new Event("change"));

    expect(onChange).toHaveBeenCalledWith(null);
  });
});
