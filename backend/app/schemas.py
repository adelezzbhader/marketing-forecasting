"""Pydantic schemas for the API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class MappingUpdate(BaseModel):
    mapping: dict[str, str | None] = Field(default_factory=dict)


class ForecastConfig(BaseModel):
    target: str = Field(default="revenue")
    frequency: str = Field(default="D")
    horizon: int = Field(default=30)
    models: list[str] = Field(default_factory=list)
    refund_treatment: str = Field(default="exclude")
    missing_policy: str = Field(default="auto")
    filters: dict[str, Any] = Field(default_factory=dict)
    use_auto_selection: bool = Field(default=True)
    progress_callback: bool = Field(default=False)


class ForecastRequest(BaseModel):
    session_id: str
    config: ForecastConfig = Field(default_factory=ForecastConfig)
