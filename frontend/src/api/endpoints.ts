import { get, post, buildQuery } from "./client.js";
import type {
  StatsResponse,
  Jurisdiction,
  Organization,
  Bill,
  ExecutiveOrder,
  RegulatoryAction,
  PressEvent,
  MilitaryDirective,
  GuidanceDocument,
  JudicialDecision,
  JudicialSourceDetail,
  Interview,
  ContractAward,
  CongressionalTestimony,
  SearchResult,
  WorkerHealthItem,
  JurisdictionActivity,
} from "../types/api.js";

export type Scope = "federal" | "states" | "all";

type ListParams = {
  jurisdiction_id?: number;
  organization_id?: number;
  status?: string;
  scope?: Scope;
  limit?: number;
  offset?: number;
};

export const fetchStats = () => get<StatsResponse>("/stats/");
export const fetchStatsByJurisdiction = () =>
  get<JurisdictionActivity[]>("/stats/by-jurisdiction");
export const fetchJurisdictions = () => get<Jurisdiction[]>("/jurisdictions/");

export const fetchOrganizations = (params?: ListParams) =>
  get<Organization[]>(`/organizations/${buildQuery(params ?? {})}`);

export const fetchBills = (params?: ListParams) =>
  get<Bill[]>(`/bills/${buildQuery(params ?? {})}`);

export const fetchExecutiveOrders = (params?: ListParams) =>
  get<ExecutiveOrder[]>(`/executive-orders/${buildQuery(params ?? {})}`);

export const fetchRegulatoryActions = (params?: ListParams) =>
  get<RegulatoryAction[]>(`/regulatory/${buildQuery(params ?? {})}`);

export const fetchRegulatoryCount = (
  params?: { jurisdiction_id?: number; status?: string; scope?: Scope },
) => get<{ total: number }>(`/regulatory/count${buildQuery(params ?? {})}`);

export const fetchPressEvents = (params?: ListParams) =>
  get<PressEvent[]>(`/media/${buildQuery(params ?? {})}`);

export const fetchMilitaryDirectives = (params?: ListParams) =>
  get<MilitaryDirective[]>(`/military/directives${buildQuery(params ?? {})}`);

export const fetchGuidanceDocuments = (params?: ListParams) =>
  get<GuidanceDocument[]>(`/guidance/${buildQuery(params ?? {})}`);

export const fetchGuidanceCount = (
  params?: {
    jurisdiction_id?: number;
    organization_id?: number;
    status?: string;
    scope?: Scope;
  },
) => get<{ total: number }>(`/guidance/count${buildQuery(params ?? {})}`);

export const fetchJudicialDecisions = (params?: ListParams) =>
  get<JudicialDecision[]>(`/judicial/${buildQuery(params ?? {})}`);

export const fetchJudicialCount = (params?: { jurisdiction_id?: number; court?: string }) =>
  get<{ total: number }>(`/judicial/count${buildQuery(params ?? {})}`);

export const fetchJudicialSourceDetail = (id: number) =>
  get<JudicialSourceDetail>(`/judicial/${id}/source`);

export const fetchInterviews = (params?: ListParams) =>
  get<Interview[]>(`/interviews/${buildQuery(params ?? {})}`);

export const fetchInterviewsCount = (
  params?: { jurisdiction_id?: number; organization_id?: number; source?: string },
) => get<{ total: number }>(`/interviews/count${buildQuery(params ?? {})}`);

export const fetchContractAwards = (params?: ListParams) =>
  get<ContractAward[]>(`/contracts/${buildQuery(params ?? {})}`);

export const fetchTestimony = (params?: ListParams) =>
  get<CongressionalTestimony[]>(`/testimony/${buildQuery(params ?? {})}`);

export const fetchSearchResults = (q: string, types?: string, limit?: number) =>
  get<SearchResult[]>(`/search/${buildQuery({ q, types, limit })}`);

export const fetchWorkerHealth = () =>
  get<WorkerHealthItem[]>("/worker-health/");

interface TriggerUpdateResult {
  status: string;
  workers_launched: number;
  worker_ids: string[];
}

export const triggerUpdate = () =>
  post<TriggerUpdateResult>("/admin/trigger-update", {});

export interface StatePackStatus {
  available: boolean;
  version: string | null;
  state_count: number;
  install_url: string;
}

export const fetchStatePackStatus = () =>
  get<StatePackStatus>("/admin/state-pack/status");
