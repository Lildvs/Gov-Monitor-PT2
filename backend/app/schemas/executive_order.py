from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ExecutiveOrderResponse(BaseModel):
    id: int
    jurisdiction_id: int
    organization_id: int | None
    source_id: str
    order_number: str | None
    title: str
    summary: str | None
    signing_date: datetime | None
    federal_register_number: str | None
    status: str
    full_text_url: str | None
    governor_label: str | None = None
    jurisdiction_abbreviation: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
