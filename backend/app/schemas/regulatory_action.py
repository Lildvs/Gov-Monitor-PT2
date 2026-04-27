from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RegulatoryActionResponse(BaseModel):
    id: int
    jurisdiction_id: int
    organization_id: int | None
    source_id: str
    agency: str | None
    docket_id: str | None
    action_type: str | None
    title: str
    summary: str | None
    comment_start_date: datetime | None
    comment_end_date: datetime | None
    source_url: str | None
    status: str
    jurisdiction_abbreviation: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
