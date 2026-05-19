"""FastAPI entry point — POST /score, GET /health, cache management routes."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .auth import verify_api_key
from .cache import Cache, CachedVerdict
from .claude_client import ClaudeClient
from .inforegister import CompanyResolutionError, fetch_company
from .models import (
    CacheStatsResponse,
    DeleteCacheResponse,
    ErrorResponse,
    ScoreRequest,
    ScoreResponse,
)

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("grant-scorer")


_claude: ClaudeClient | None = None
_cache: Cache | None = None


def get_claude() -> ClaudeClient:
    global _claude
    if _claude is None:
        _claude = ClaudeClient()
    return _claude


def get_cache() -> Cache:
    global _cache
    if _cache is None:
        _cache = Cache()
    return _cache


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await get_cache().init()
    log.info("cache initialised at %s", os.getenv("CACHE_DB_PATH", "./cache.db"))
    yield


app = FastAPI(
    title="Grant Scorer API",
    description=(
        "Scores Estonian SMBs for EIS / AIRE grant eligibility. "
        "Inforegister is the data source, Claude is the analyst. "
        "Results are cached in SQLite by (reg_code, language)."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

# CORS whitelist — set CORS_ORIGINS to a comma-separated list of allowed
# origins. Default: production frontend only.
_default_origins = "https://ai.undercover.ee"
_cors_origins = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", _default_origins).split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
    max_age=86400,
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/score",
    response_model=ScoreResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)
async def score(
    payload: ScoreRequest,
    _: None = Depends(verify_api_key),
) -> ScoreResponse:
    log.info(
        "scoring company=%r language=%s force_refresh=%s",
        payload.company,
        payload.language,
        payload.force_refresh,
    )

    cache = get_cache()

    try:
        fetched = await fetch_company(payload.company)
    except CompanyResolutionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("inforegister fetch failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch Inforegister page: {exc}",
        )

    if not payload.force_refresh:
        cached = await cache.get(fetched.reg_code, payload.language)
        if cached is not None:
            log.info("cache HIT reg_code=%s language=%s", fetched.reg_code, payload.language)
            return ScoreResponse(
                reg_code=cached.reg_code,
                company_name=cached.company_name,
                source_url=cached.source_url,
                verdict_markdown=cached.verdict_markdown,
                model=cached.model,
                usage={
                    "input_tokens": cached.input_tokens,
                    "output_tokens": cached.output_tokens,
                },
                cached=True,
                cached_at=cached.cached_at,
            )

    log.info("cache MISS reg_code=%s language=%s", fetched.reg_code, payload.language)

    try:
        verdict = await get_claude().score(
            raw_text=fetched.raw_text,
            reg_code=fetched.reg_code,
            source_url=fetched.source_url,
            language=payload.language,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("claude scoring failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Claude API call failed: {exc}",
        )

    now = datetime.now(timezone.utc)
    await cache.set(
        CachedVerdict(
            reg_code=fetched.reg_code,
            language=payload.language,
            company_name=fetched.company_name,
            source_url=fetched.source_url,
            verdict_markdown=verdict.markdown,
            model=verdict.model,
            input_tokens=verdict.usage.get("input_tokens", 0),
            output_tokens=verdict.usage.get("output_tokens", 0),
            cached_at=now,
        )
    )

    log.info(
        "scored reg_code=%s in_tokens=%s out_tokens=%s",
        fetched.reg_code,
        verdict.usage.get("input_tokens"),
        verdict.usage.get("output_tokens"),
    )

    return ScoreResponse(
        reg_code=fetched.reg_code,
        company_name=fetched.company_name,
        source_url=fetched.source_url,
        verdict_markdown=verdict.markdown,
        model=verdict.model,
        usage=verdict.usage,
        cached=False,
        cached_at=now,
    )


@app.get("/cache/stats", response_model=CacheStatsResponse)
async def cache_stats(_: None = Depends(verify_api_key)) -> CacheStatsResponse:
    return CacheStatsResponse(**await get_cache().stats())


@app.delete("/cache/{reg_code}", response_model=DeleteCacheResponse)
async def cache_invalidate(
    reg_code: str,
    language: str | None = Query(default=None, pattern="^(en|ru|et)$"),
    _: None = Depends(verify_api_key),
) -> DeleteCacheResponse:
    if not reg_code.isdigit() or len(reg_code) != 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reg_code must be exactly 8 digits",
        )
    deleted = await get_cache().delete(reg_code, language)
    return DeleteCacheResponse(reg_code=reg_code, language=language, deleted_rows=deleted)


@app.exception_handler(HTTPException)
async def http_exception_handler(_request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.detail},
    )
