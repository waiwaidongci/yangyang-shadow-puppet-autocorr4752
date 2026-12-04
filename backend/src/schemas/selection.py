from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StudySealInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    group: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    dataset_ids: list[UUID] = Field(min_length=1, max_length=50)
    candidates: list[float] = Field(min_length=1, max_length=32, description="Candidate minimum repeat strengths.")
    active_threshold: float | None = Field(None, ge=0.45, le=0.8,
                                           description="Value in use; defaults to the latest signed value.")
    blind_venues: list[str] = Field(min_length=2, max_length=64, description="Theatres held out for validation.")
    tuning_venues: list[str] = Field(default_factory=list, max_length=64,
                                     description="Theatres already used to choose candidates.")


class StudyItem(BaseModel):
    id: UUID
    group: str
    state: str
    seal_order: int
    sealed_at: datetime
    revealed_at: datetime | None
    candidates: list[float]
    active_threshold: float
    blind_venues: list[str]
    signed_threshold: float | None
    status_detail: dict[str, Any]


class StudyCollectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_ids: list[UUID] = Field(min_length=1, max_length=50)
    blind_venues: list[str] = Field(default_factory=list, max_length=64,
                                     description="Additional blind theatres collected to fill a short seal.")


class StudyDetail(StudyItem):
    tuning_venues: list[str]
    seal_sha256: str
    result: dict[str, Any] | None
