from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class GuidanceDocumentResponse(BaseModel):
    id: int
    jurisdiction_id: int
    organization_id: int | None
    source_id: str
    agency: str
    title: str
    summary: str | None
    category: str | None
    effective_date: datetime | None
    status: str
    source_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
