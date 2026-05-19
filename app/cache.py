"""SQLite-backed verdict cache.

We cache the full verdict by (reg_code, language). Inforegister data updates
~daily at most; an Anthropic call costs $0.05–0.15 per request. Caching is the
single biggest cost lever — a cache hit is ~free.

Design notes:
- SQLite is plenty for a single-instance API. Switch to Redis only if you
  scale horizontally.
- TTL is a soft expiry: stale rows are kept on disk so we can still serve
  them on Anthropic outages — but `get()` returns None past TTL.
- The schema is intentionally flat so it's easy to inspect with `sqlite3`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import aiosqlite

DEFAULT_DB_PATH = os.getenv("CACHE_DB_PATH", "./cache.db")
DEFAULT_TTL_HOURS = int(os.getenv("CACHE_TTL_HOURS", "24"))


@dataclass
class CachedVerdict:
    reg_code: str
    language: str
    company_name: str
    source_url: str
    verdict_markdown: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_at: datetime


SCHEMA = """
CREATE TABLE IF NOT EXISTS score_cache (
    reg_code         TEXT NOT NULL,
    language         TEXT NOT NULL,
    company_name     TEXT NOT NULL,
    source_url       TEXT NOT NULL,
    verdict_markdown TEXT NOT NULL,
    model            TEXT NOT NULL,
    input_tokens     INTEGER NOT NULL,
    output_tokens    INTEGER NOT NULL,
    cached_at        TEXT NOT NULL,
    PRIMARY KEY (reg_code, language)
);
CREATE INDEX IF NOT EXISTS score_cache_cached_at_idx ON score_cache(cached_at);
"""


class Cache:
    """Async SQLite verdict cache."""

    def __init__(self, db_path: str | None = None, ttl_hours: int | None = None) -> None:
        self._db_path = db_path or DEFAULT_DB_PATH
        self._ttl = timedelta(hours=ttl_hours if ttl_hours is not None else DEFAULT_TTL_HOURS)

    async def init(self) -> None:
        """Create the schema if it doesn't exist. Safe to call multiple times."""
        async with aiosqlite.connect(self._db_path) as db:
            await db.executescript(SCHEMA)
            await db.commit()

    async def get(self, reg_code: str, language: str) -> CachedVerdict | None:
        """Return the cached verdict, or None if missing / expired."""
        async with aiosqlite.connect(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM score_cache WHERE reg_code = ? AND language = ?",
                (reg_code, language),
            ) as cur:
                row = await cur.fetchone()
        if row is None:
            return None
        cached_at = datetime.fromisoformat(row["cached_at"])
        if datetime.now(timezone.utc) - cached_at > self._ttl:
            return None
        return CachedVerdict(
            reg_code=row["reg_code"],
            language=row["language"],
            company_name=row["company_name"],
            source_url=row["source_url"],
            verdict_markdown=row["verdict_markdown"],
            model=row["model"],
            input_tokens=row["input_tokens"],
            output_tokens=row["output_tokens"],
            cached_at=cached_at,
        )

    async def set(self, verdict: CachedVerdict) -> None:
        """Insert or replace a verdict row."""
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO score_cache (
                    reg_code, language, company_name, source_url,
                    verdict_markdown, model, input_tokens, output_tokens, cached_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    verdict.reg_code,
                    verdict.language,
                    verdict.company_name,
                    verdict.source_url,
                    verdict.verdict_markdown,
                    verdict.model,
                    verdict.input_tokens,
                    verdict.output_tokens,
                    verdict.cached_at.isoformat(),
                ),
            )
            await db.commit()

    async def delete(self, reg_code: str, language: str | None = None) -> int:
        """Invalidate cache for one company. If language is None, drop all
        language variants for that company. Returns the number of rows removed.
        """
        async with aiosqlite.connect(self._db_path) as db:
            if language is None:
                cur = await db.execute(
                    "DELETE FROM score_cache WHERE reg_code = ?", (reg_code,)
                )
            else:
                cur = await db.execute(
                    "DELETE FROM score_cache WHERE reg_code = ? AND language = ?",
                    (reg_code, language),
                )
            await db.commit()
            return cur.rowcount or 0

    async def stats(self) -> dict:
        """Return basic counts for /cache/stats."""
        async with aiosqlite.connect(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            total = await (await db.execute("SELECT COUNT(*) AS n FROM score_cache")).fetchone()
            cutoff = (datetime.now(timezone.utc) - self._ttl).isoformat()
            fresh = await (
                await db.execute(
                    "SELECT COUNT(*) AS n FROM score_cache WHERE cached_at >= ?",
                    (cutoff,),
                )
            ).fetchone()
        return {
            "total_rows": total["n"] if total else 0,
            "fresh_rows": fresh["n"] if fresh else 0,
            "ttl_hours": self._ttl.total_seconds() / 3600,
            "db_path": self._db_path,
        }
