import { describe, it, expect } from "vitest";
import type {
  RegulatoryAction,
  MilitaryDirective,
  ContractAward,
  CongressionalTestimony,
  GuidanceDocument,
  JudicialDecision,
  Interview,
} from "../types/api.js";

describe("API type completeness", () => {
  it("RegulatoryAction has docket_id", () => {
    const ra: RegulatoryAction = {
      id: 1,
      jurisdiction_id: 1,
      organization_id: null,
      source_id: "test",
      agency: null,
      docket_id: "EPA-HQ-2026-001",
      action_type: "Rule",
      title: "Test Rule",
      summary: null,
      comment_start_date: null,
      comment_end_date: null,
      source_url: null,
      status: "proposed",
      jurisdiction_abbreviation: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    expect(ra.docket_id).toBe("EPA-HQ-2026-001");
  });

  it("MilitaryDirective has directive_type", () => {
    const md: MilitaryDirective = {
      id: 1,
      organization_id: 1,
      source_id: "test",
      directive_number: "5000.01",
      title: "Test Directive",
      summary: null,
      directive_type: "instruction",
      effective_date: null,
      status: "active",
      supersedes: null,
      source_url: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    expect(md.directive_type).toBe("instruction");
  });

  it("ContractAward has award_amount_cents", () => {
    const ca: ContractAward = {
      id: 1,
      organization_id: 1,
      source_id: "test",
      contract_number: "W911NF-26-C-0001",
      title: "Test Contract",
      summary: null,
      vendor_name: "Acme Corp",
      award_amount_cents: 5000000,
      award_date: "2026-01-15T00:00:00Z",
      naics_code: "541330",
      place_of_performance: null,
      source_url: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    expect(ca.award_amount_cents).toBe(5000000);
  });

  it("CongressionalTestimony has committee", () => {
    const ct: CongressionalTestimony = {
      id: 1,
      organization_id: null,
      official_id: null,
      source_id: "test",
      committee: "Senate Armed Services",
      title: "Test Hearing",
      summary: null,
      hearing_date: null,
      witness_name: null,
      witness_title: null,
      transcript_url: null,
      video_url: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    expect(ct.committee).toBe("Senate Armed Services");
  });

  it("GuidanceDocument has category and effective_date", () => {
    const gd: GuidanceDocument = {
      id: 1,
      jurisdiction_id: 1,
      organization_id: null,
      source_id: "test",
      title: "Test Guidance",
      summary: null,
      agency: "EPA",
      category: "advisory",
      effective_date: null,
      source_url: null,
      status: "active",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    expect(gd.category).toBe("advisory");
  });
});
