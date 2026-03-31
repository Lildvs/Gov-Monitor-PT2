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
