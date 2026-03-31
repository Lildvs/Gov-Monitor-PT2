import { get, buildQuery } from "./client.js";
import type {
  StatsResponse,
  Jurisdiction,
  Organization,
  OrganizationTree,
  Bill,
  ExecutiveOrder,
  RegulatoryAction,
  PressEvent,
  MilitaryDirective,
  GuidanceDocument,
  JudicialDecision,
  Interview,
  ContractAward,
  CongressionalTestimony,
  HealthStatus,
  SearchResult,
  WorkerHealthItem,
  JurisdictionActivity,
} from "../types/api.js";

type ListParams = {
  jurisdiction_id?: number;
  organization_id?: number;
  status?: string;
  limit?: number;
  offset?: number;
};

export const fetchStats = () => get<StatsResponse>("/stats/");
export const fetchStatsByJurisdiction = () =>
  get<JurisdictionActivity[]>("/stats/by-jurisdiction");
export const fetchHealth = () => get<HealthStatus>("/health/");
export const fetchJurisdictions = () => get<Jurisdiction[]>("/jurisdictions/");

export const fetchOrganizations = (params?: ListParams) =>
  get<Organization[]>(`/organizations/${buildQuery(params ?? {})}`);

export const fetchOrganizationTree = (id: number) =>
  get<OrganizationTree>(`/organizations/${id}/tree`);

export const fetchBills = (params?: ListParams) =>
  get<Bill[]>(`/bills/${buildQuery(params ?? {})}`);

export const fetchExecutiveOrders = (params?: ListParams) =>
  get<ExecutiveOrder[]>(`/executive-orders/${buildQuery(params ?? {})}`);

export const fetchRegulatoryActions = (params?: ListParams) =>
  get<RegulatoryAction[]>(`/regulatory/${buildQuery(params ?? {})}`);

export const fetchPressEvents = (params?: ListParams) =>
  get<PressEvent[]>(`/media/${buildQuery(params ?? {})}`);

export const fetchMilitaryDirectives = (params?: ListParams) =>
  get<MilitaryDirective[]>(`/military/directives${buildQuery(params ?? {})}`);

export const fetchGuidanceDocuments = (params?: ListParams) =>
  get<GuidanceDocument[]>(`/guidance/${buildQuery(params ?? {})}`);

export const fetchJudicialDecisions = (params?: ListParams) =>
  get<JudicialDecision[]>(`/judicial/${buildQuery(params ?? {})}`);

export const fetchInterviews = (params?: ListParams) =>
  get<Interview[]>(`/interviews/${buildQuery(params ?? {})}`);

export const fetchContractAwards = (params?: ListParams) =>
  get<ContractAward[]>(`/contracts/${buildQuery(params ?? {})}`);

export const fetchTestimony = (params?: ListParams) =>
  get<CongressionalTestimony[]>(`/testimony/${buildQuery(params ?? {})}`);

export const fetchSearchResults = (q: string, types?: string, limit?: number) =>
  get<SearchResult[]>(`/search/${buildQuery({ q, types, limit })}`);

export const fetchWorkerHealth = () =>
  get<WorkerHealthItem[]>("/worker-health/");
