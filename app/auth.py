"""API-key header authentication."""

from __future__ import annotations

import os

from fastapi import Header, HTTPException, status


async def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """FastAPI dependency that validates the X-API-Key header.

    The expected value is read from the API_KEY environment variable.
    If API_KEY is not set, the server refuses to start.
    """
    expected = os.getenv("API_KEY")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server misconfigured: API_KEY env var is not set",
        )
    if not x_api_key or x_api_key != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header",
        )
