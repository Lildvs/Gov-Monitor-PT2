from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CongressionalTestimonyResponse(BaseModel):
    id: int
    organization_id: int | None
    official_id: int | None
    source_id: str | None
    committee: str
    title: str
    summary: str | None
    testimony_date: datetime | None
    transcript_url: str | None
    video_url: str | None
    source_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
