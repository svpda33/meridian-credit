"""Pydantic v2 DTOs for Application Integrity & Anomaly Detection."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictIntegrityDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


FINDING_REVIEW_STATUS_LITERAL = Literal["Under Review", "Unable to Verify"]


class IntegrityReviewRequest(StrictIntegrityDTO):
    status: Optional[FINDING_REVIEW_STATUS_LITERAL] = None
    comment: str = Field(min_length=4, max_length=2000)
    assign_to_me: bool = True

    @field_validator("comment")
    @classmethod
    def _clean_comment(cls, v: str) -> str:
        c = v.strip()
        if len(c) < 4:
            raise ValueError("Review comment must be at least 4 characters.")
        return c


class IntegrityResolutionRequest(StrictIntegrityDTO):
    resolution_reason: str = Field(min_length=8, max_length=2000)
    comment: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("resolution_reason")
    @classmethod
    def _clean_reason(cls, v: str) -> str:
        c = v.strip()
        if len(c) < 8:
            raise ValueError("Resolution reason must be at least 8 characters.")
        return c


class IntegrityRuleConfigUpdateRequest(StrictIntegrityDTO):
    is_enabled: Optional[bool] = None
    window_days: Optional[int] = Field(default=None, ge=1, le=365)
