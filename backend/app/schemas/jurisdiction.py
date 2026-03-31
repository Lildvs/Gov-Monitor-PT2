from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class JurisdictionBase(BaseModel):
    name: str
    abbreviation: str
    type: str
    fips_code: str | None = None


class JurisdictionCreate(JurisdictionBase):
    pass


class JurisdictionResponse(JurisdictionBase):
    id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
