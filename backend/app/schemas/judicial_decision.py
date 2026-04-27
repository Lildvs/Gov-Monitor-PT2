from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class JudicialDecisionResponse(BaseModel):
    id: int
    jurisdiction_id: int
    source_id: str
    court: str
    case_number: str | None
    title: str
    summary: str | None
    decision_date: datetime | None
    opinion_type: str | None
    opinion_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OpinionDetail(BaseModel):
    opinion_id: int | None = None
    type: str | None = None
    author: str | None = None
    text: str | None = None
    download_url: str | None = None
    page_count: int | None = None
    per_curiam: bool | None = None
    opinions_cited_count: int | None = None


class CourtListenerSourceDetail(BaseModel):
    """Enriched detail fetched from the CourtListener API on behalf of the user."""

    case_name: str | None = None
    case_name_full: str | None = None
    docket_number: str | None = None
    court_name: str | None = None
    court_id: str | None = None
    date_filed: str | None = None
    date_terminated: str | None = None
    date_last_filing: str | None = None

    cause: str | None = None
    nature_of_suit: str | None = None
    jurisdiction_type: str | None = None
    jury_demand: str | None = None

    disposition: str | None = None
    procedural_history: str | None = None
    posture: str | None = None
    syllabus: str | None = None
    headnotes: str | None = None

    judges: str | None = None
    assigned_to: str | None = None
    referred_to: str | None = None

    precedential_status: str | None = None
    citation_count: int | None = None
    citations: list[str] | None = None
    cross_reference: str | None = None

    attorneys: str | None = None

    opinions: list[OpinionDetail] | None = None

    opinion_page_url: str | None = None
    pacer_case_id: str | None = None
