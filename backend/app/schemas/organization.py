from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class OrganizationBase(BaseModel):
    name: str
    abbreviation: str | None = None
    org_type: str
    branch: str | None = None
    parent_id: int | None = None
    website_url: str | None = None
    description: str | None = None
    is_active: bool


class OrganizationCreate(OrganizationBase):
    pass


class OrganizationResponse(OrganizationBase):
    id: int
    federal_register_id: int | None = None
    govman_entity_id: int | None = None
    address: str | None = None
    logo_url: str | None = None
    budget_authority_cents: int | None = None
    total_obligations_cents: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrganizationFeedBase(BaseModel):
    feed_url: str
    feed_type: str
    content_type: str
    poll_interval_minutes: int
    organization_id: int


class OrganizationFeedResponse(OrganizationFeedBase):
    id: int
    is_active: bool
    last_polled_at: datetime | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrganizationTreeResponse(OrganizationResponse):
    """Organization with immediate child organizations only."""

    children: list[OrganizationResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
