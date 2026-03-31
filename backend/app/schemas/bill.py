from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class BillResponse(BaseModel):
    id: int
    jurisdiction_id: int
    source_id: str
    bill_number: str
    title: str
    summary: str | None
    status: str
    introduced_date: datetime | None
    last_action_date: datetime | None
    chamber: str | None
    session: str | None
    subjects: str | None
    full_text_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BillActionResponse(BaseModel):
    id: int
    bill_id: int
    action_date: datetime | None
    action_type: str | None
    description: str | None
    chamber: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OfficialBrief(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class BillSponsorResponse(BaseModel):
    id: int
    bill_id: int
    official_id: int | None
    sponsor_type: str | None
    created_at: datetime
    official: OfficialBrief | None = None

    model_config = ConfigDict(from_attributes=True)


class BillDetailResponse(BillResponse):
    actions: list[BillActionResponse]
    sponsors: list[BillSponsorResponse]

    model_config = ConfigDict(from_attributes=True)
