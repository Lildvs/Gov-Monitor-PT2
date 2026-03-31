from __future__ import annotations

from pydantic import BaseModel


class HealthResponse(BaseModel):
    database: str
    redis: str
