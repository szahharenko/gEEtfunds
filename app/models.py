"""Pydantic request/response models."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ScoreRequest(BaseModel):
    """Request payload for POST /score.

    Accepts any of:
      - 8-digit Estonian registration code (e.g. "12853618")
      - Inforegister URL (https://www.inforegister.ee/.../12853618-...)
      - Teatmik URL (https://www.teatmik.ee/.../12853618-...)
      - e-Äriregister URL (https://ariregister.rik.ee/.../12853618/...)
      - Plain company name (will be resolved to reg code via Inforegister search)
    """

    company: str = Field(
        ...,
        min_length=2,
        description="Company name, reg code, or registry URL",
        examples=["HIGHWAY ENGINEERING OÜ", "12853618"],
    )
    language: str = Field(
        default="en",
        description="Output language: 'en', 'ru', or 'et'",
        pattern="^(en|ru|et)$",
    )
    force_refresh: bool = Field(
        default=False,
        description="Bypass the cache and force a fresh fetch + Claude call",
    )


class ScoreResponse(BaseModel):
    """Response from POST /score."""

    reg_code: str = Field(..., description="Resolved 8-digit registration code")
    company_name: str = Field(..., description="Resolved legal name")
    source_url: str = Field(..., description="Inforegister URL used for analysis")
    verdict_markdown: str = Field(
        ..., description="The full grant scorecard as Markdown, ready to render"
    )
    model: str = Field(..., description="Claude model that produced the verdict")
    usage: dict = Field(default_factory=dict, description="Token usage from Anthropic API")
    cached: bool = Field(
        default=False,
        description="True if this response was served from the local cache",
    )
    cached_at: datetime | None = Field(
        default=None,
        description="UTC timestamp when the cached verdict was originally generated",
    )


class CacheStatsResponse(BaseModel):
    total_rows: int
    fresh_rows: int
    ttl_hours: float
    db_path: str


class DeleteCacheResponse(BaseModel):
    reg_code: str
    language: str | None
    deleted_rows: int


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
