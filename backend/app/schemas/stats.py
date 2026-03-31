from __future__ import annotations

from pydantic import BaseModel


class WindowCounts(BaseModel):
    last_7_days: int
    last_30_days: int
    last_90_days: int


class StatsResponse(BaseModel):
    bills: WindowCounts
    executive_orders: WindowCounts
    regulatory_actions: WindowCounts
    guidance_documents: WindowCounts
    judicial_decisions: WindowCounts
    press_events: WindowCounts
    interviews: WindowCounts
    jurisdictions: WindowCounts
    organizations: WindowCounts


class JurisdictionActivityCounts(BaseModel):
    jurisdiction_id: int
    name: str
    abbreviation: str
    bills: int
    executive_orders: int
    regulatory_actions: int
    judicial_decisions: int
    press_events: int
    interviews: int
    guidance_documents: int
    total: int
