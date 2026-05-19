"""Anthropic SDK wrapper.

Keeps Claude-specific concerns (model selection, token caps, prompt assembly)
out of the route handler.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from anthropic import AsyncAnthropic

from .prompts import USER_TEMPLATE, system_prompt

DEFAULT_MODEL = "claude-opus-4-6"
DEFAULT_MAX_TOKENS = 4096
# Inforegister pages are large. Keep the dump bounded so we don't blow the
# context window or burn unnecessary tokens. ~30K chars ≈ ~8K tokens, plenty
# of room to surface every relevant section.
MAX_CONTEXT_CHARS = 30_000


@dataclass
class VerdictResult:
    markdown: str
    model: str
    usage: dict


def _truncate(text: str, limit: int = MAX_CONTEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = text[: int(limit * 0.85)]
    tail = text[-int(limit * 0.15):]
    return f"{head}\n\n[... {len(text) - limit} chars truncated ...]\n\n{tail}"


class ClaudeClient:
    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY env var is not set")
        self._client = AsyncAnthropic(api_key=key)
        self._model = model or os.getenv("CLAUDE_MODEL") or DEFAULT_MODEL

    async def score(
        self,
        *,
        raw_text: str,
        reg_code: str,
        source_url: str,
        language: str = "en",
    ) -> VerdictResult:
        bounded = _truncate(raw_text)
        user_message = USER_TEMPLATE.format(
            source_url=source_url,
            reg_code=reg_code,
            raw_text=bounded,
        )

        response = await self._client.messages.create(
            model=self._model,
            max_tokens=DEFAULT_MAX_TOKENS,
            system=system_prompt(language),
            messages=[{"role": "user", "content": user_message}],
        )

        # Concatenate any text blocks Anthropic returned.
        text_parts = [
            block.text
            for block in response.content
            if getattr(block, "type", None) == "text"
        ]
        markdown = "".join(text_parts).strip()

        usage = {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
        }

        return VerdictResult(markdown=markdown, model=self._model, usage=usage)
