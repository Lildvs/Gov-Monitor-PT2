from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class MilitaryDirectiveResponse(BaseModel):
    id: int
    organization_id: int
    source_id: str
    directive_number: str | None
    title: str
    summary: str | None
    directive_type: str
    effective_date: datetime | None
    status: str
    supersedes: str | None
    source_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PersonnelActionResponse(BaseModel):
    id: int
    organization_id: int
    official_id: int | None
    source_id: str
    action_type: str
    person_name: str
    person_rank: str | None
    title: str | None
    summary: str | None
    action_date: datetime | None
    source_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
