from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class FoiaReleaseResponse(BaseModel):
    id: int
    organization_id: int | None
    source_id: str
    title: str
    summary: str | None
    release_date: datetime | None
    document_count: int | None
    collection_name: str | None
    source_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
