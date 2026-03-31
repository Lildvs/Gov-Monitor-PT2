from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class PressEventResponse(BaseModel):
    id: int
    jurisdiction_id: int | None
    organization_id: int | None
    source: str | None
    event_type: str | None
    title: str
    summary: str | None
    published_at: datetime | None
    url: str | None
    source_id: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
