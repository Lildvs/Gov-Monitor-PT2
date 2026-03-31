from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ContractAwardResponse(BaseModel):
    id: int
    organization_id: int | None
    source_id: str
    contract_number: str | None
    title: str
    summary: str | None
    vendor: str | None
    amount_cents: int | None
    award_date: datetime | None
    piid: str | None
    source_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
