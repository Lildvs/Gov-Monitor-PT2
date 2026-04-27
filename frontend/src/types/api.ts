export interface WindowCounts {
  last_7_days: number;
  last_30_days: number;
  last_90_days: number;
}

export interface StatsResponse {
  bills: WindowCounts;
  executive_orders: WindowCounts;
  regulatory_actions: WindowCounts;
  guidance_documents: WindowCounts;
  judicial_decisions: WindowCounts;
  press_events: WindowCounts;
  interviews: WindowCounts;
  jurisdictions: WindowCounts;
  organizations: WindowCounts;
}

export interface Jurisdiction {
  id: number;
  name: string;
  abbreviation: string;
  type: string;
  fips_code: string | null;
  created_at: string;
  updated_at: string;
}

export interface Organization {
  id: number;
  name: string;
  abbreviation: string | null;
  org_type: string;
  branch: string | null;
  parent_id: number | null;
  website_url: string | null;
  description: string | null;
  is_active: boolean;
  federal_register_id: number | null;
  govman_entity_id: number | null;
  address: string | null;
  logo_url: string | null;
  budget_authority_cents: number | null;
  total_obligations_cents: number | null;
  created_at: string;
  updated_at: string;
}

export interface OrganizationTree extends Organization {
  children: Organization[];
}

export interface Bill {
  id: number;
  jurisdiction_id: number;
  source_id: string;
  bill_number: string;
  title: string;
  summary: string | null;
  status: string;
  introduced_date: string | null;
  last_action_date: string | null;
  chamber: string | null;
  session: string | null;
  subjects: string | null;
  full_text_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface ExecutiveOrder {
  id: number;
  jurisdiction_id: number;
  organization_id: number | null;
  source_id: string;
  order_number: string | null;
  title: string;
  summary: string | null;
  signing_date: string | null;
  federal_register_number: string | null;
  status: string;
  full_text_url: string | null;
  governor_label: string | null;
  jurisdiction_abbreviation: string | null;
  created_at: string;
  updated_at: string;
}

export interface RegulatoryAction {
  id: number;
  jurisdiction_id: number;
  organization_id: number | null;
  source_id: string;
  agency: string | null;
  docket_id: string | null;
  action_type: string | null;
  title: string;
  summary: string | null;
  comment_start_date: string | null;
  comment_end_date: string | null;
  source_url: string | null;
  status: string;
  jurisdiction_abbreviation: string | null;
  created_at: string;
  updated_at: string;
}

export interface PressEvent {
  id: number;
  jurisdiction_id: number | null;
  organization_id: number | null;
  source: string | null;
  event_type: string | null;
  title: string;
  summary: string | null;
  published_at: string | null;
  url: string | null;
  source_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface MilitaryDirective {
  id: number;
  organization_id: number;
  source_id: string;
  directive_number: string | null;
  title: string;
  summary: string | null;
  directive_type: string;
  effective_date: string | null;
  status: string;
  supersedes: string | null;
  source_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface GuidanceDocument {
  id: number;
  jurisdiction_id: number;
  organization_id: number | null;
  source_id: string;
  title: string;
  summary: string | null;
  agency: string | null;
  category: string | null;
  effective_date: string | null;
  source_url: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface JudicialDecision {
  id: number;
  jurisdiction_id: number;
  source_id: string;
  court: string;
  case_number: string | null;
  title: string;
  summary: string | null;
  decision_date: string | null;
  opinion_type: string | null;
  opinion_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpinionDetail {
  opinion_id: number | null;
  type: string | null;
  author: string | null;
  text: string | null;
  download_url: string | null;
  page_count: number | null;
  per_curiam: boolean | null;
  opinions_cited_count: number | null;
}

export interface JudicialSourceDetail {
  case_name: string | null;
  case_name_full: string | null;
  docket_number: string | null;
  court_name: string | null;
  court_id: string | null;
  date_filed: string | null;
  date_terminated: string | null;
  date_last_filing: string | null;

  cause: string | null;
  nature_of_suit: string | null;
  jurisdiction_type: string | null;
  jury_demand: string | null;

  disposition: string | null;
  procedural_history: string | null;
  posture: string | null;
  syllabus: string | null;
  headnotes: string | null;

  judges: string | null;
  assigned_to: string | null;
  referred_to: string | null;

  precedential_status: string | null;
  citation_count: number | null;
  citations: string[] | null;
  cross_reference: string | null;

  attorneys: string | null;

  opinions: OpinionDetail[] | null;

  opinion_page_url: string | null;
  pacer_case_id: string | null;
}

export interface Interview {
  id: number;
  jurisdiction_id: number | null;
  organization_id: number | null;
  official_id: number | null;
  source_id: string | null;
  title: string;
  source: string | null;
  summary: string | null;
  interview_date: string | null;
  transcript_url: string | null;
  video_url: string | null;
  topics: string | null;
  created_at: string;
  updated_at: string;
}

export interface ContractAward {
  id: number;
  organization_id: number;
  source_id: string;
  contract_number: string | null;
  title: string;
  summary: string | null;
  vendor_name: string | null;
  award_amount_cents: number | null;
  award_date: string | null;
  naics_code: string | null;
  place_of_performance: string | null;
  source_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface CongressionalTestimony {
  id: number;
  organization_id: number | null;
  official_id: number | null;
  source_id: string;
  committee: string;
  title: string;
  summary: string | null;
  hearing_date: string | null;
  witness_name: string | null;
  witness_title: string | null;
  transcript_url: string | null;
  video_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface HealthStatus {
  status: string;
  database: string;
  redis: string;
}

export interface SearchResult {
  type: string;
  id: number;
  title: string;
  detail: string | null;
  extra: string | null;
  created_at: string | null;
}

export interface WorkerHealthItem {
  source_name: string;
  status: string;
  last_poll_at: string | null;
  last_success_at: string | null;
  records_fetched: number;
  error_count: number;
  minutes_since_poll: number | null;
  minutes_since_success: number | null;
  is_stale: boolean;
}

export interface JurisdictionActivity {
  jurisdiction_id: number;
  name: string;
  abbreviation: string;
  bills: number;
  executive_orders: number;
  regulatory_actions: number;
  judicial_decisions: number;
  press_events: number;
  interviews: number;
  guidance_documents: number;
  total: number;
}

export interface CrossReference {
  id: number;
  source_type: string;
  source_entity_id: number;
  target_type: string;
  target_entity_id: number;
  relationship_type: string | null;
  created_at: string;
}

export type ViewId =
  | "map"
  | "legislation"
  | "executive"
  | "regulatory"
  | "judicial"
  | "press"
  | "interviews"
  | "guidance"
  | "military"
  | "contracts"
  | "testimony"
  | "organizations"
  | "search"
  | "worker-health";

export interface WsMessage {
  type: string;
  source: string;
  count?: number;
  data?: Record<string, unknown>;
}

export interface ScraperAlertMessage {
  type: "scraper_alert";
  source: string;
  state: string;
  reason: string;
  failures: number;
  broken_since: string | null;
}

export interface GovernorChangeMessage {
  type: "governor_change_detected";
  state: string;
  state_name: string;
  detected_name: string;
  count: number;
  current_governor: string;
  term_ended: string | null;
}

export interface GovernorTransitionWarningMessage {
  type: "governor_transition_warning";
  state: string;
  state_name: string;
  governor: string;
  term_end: string;
  days_remaining: number;
}
