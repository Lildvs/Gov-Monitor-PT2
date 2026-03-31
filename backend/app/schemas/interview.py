from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class InterviewResponse(BaseModel):
    id: int
    jurisdiction_id: int | None
    organization_id: int | None
    official_id: int | None
    source: str | None
    title: str
    summary: str | None
    interview_date: datetime | None
    transcript_url: str | None
    video_url: str | None
    topics: str | None
    source_id: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
