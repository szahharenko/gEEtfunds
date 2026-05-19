"""Fetch and clean Inforegister company pages.

Public Inforegister view exposes everything we need: revenue history, employee
counts, tax-debt history, annual-report filings, court issues, prior subsidies,
ownership and public-sector transactions. This module handles only the fetch +
HTML→text reduction; all interpretation happens in Claude.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx
from bs4 import BeautifulSoup

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

REG_CODE_RE = re.compile(r"\b(\d{8})\b")
CANONICAL_RE = re.compile(
    r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


class CompanyResolutionError(Exception):
    """Raised when we can't resolve the input to a registration code."""


@dataclass
class CompanyFetch:
    reg_code: str
    company_name: str
    source_url: str
    raw_text: str


def extract_reg_code(value: str) -> str | None:
    """Pull an 8-digit reg code from arbitrary input (URL or plain code).

    Returns None if no 8-digit number is present.
    """
    if not value:
        return None
    cleaned = value.split("?")[0].split("#")[0]
    match = REG_CODE_RE.search(cleaned)
    return match.group(1) if match else None


async def resolve_reg_code_by_name(name: str, client: httpx.AsyncClient) -> str:
    """Try to find the reg code for a plain company name via Inforegister search."""
    # Inforegister WordPress search returns the search page; we grep result links.
    search_url = "https://www.inforegister.ee/en/"
    resp = await client.get(
        search_url,
        params={"s": name},
        headers={"User-Agent": UA},
        timeout=15,
        follow_redirects=True,
    )
    resp.raise_for_status()
    # Reg codes appear in result hrefs like /en/12853618-HIGHWAY-ENGINEERING-OU/
    for match in re.finditer(r"/en/(\d{8})-", resp.text):
        return match.group(1)

    raise CompanyResolutionError(
        f"Could not resolve registration code for '{name}'. "
        "Pass an 8-digit reg code or an Inforegister URL instead."
    )


def clean_html(html: str) -> str:
    """Strip Inforegister HTML down to readable text for the LLM context."""
    soup = BeautifulSoup(html, "html.parser")

    for selector in ("script", "style", "noscript", "header", "footer", "nav", "form"):
        for el in soup.find_all(selector):
            el.decompose()

    for class_name in ("cookie", "consent", "menu", "sidebar", "advertisement", "ads"):
        for el in soup.find_all(attrs={"class": re.compile(class_name, re.I)}):
            el.decompose()

    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


async def fetch_company(input_value: str) -> CompanyFetch:
    """Resolve input to a reg code and fetch the Inforegister page.

    Inforegister WordPress accepts /en/{reg_code}-{any-slug}/ and renders the
    canonical company page; the bare /en/{reg_code}/ returns 404. We use a
    placeholder slug, then read the canonical URL from the response body.
    """
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=10.0),
        follow_redirects=True,
        headers={"User-Agent": UA, "Accept-Language": "en,et;q=0.8,ru;q=0.6"},
    ) as client:
        reg_code = extract_reg_code(input_value)
        if not reg_code:
            reg_code = await resolve_reg_code_by_name(input_value.strip(), client)

        probe_url = f"https://www.inforegister.ee/en/{reg_code}-x/"
        resp = await client.get(probe_url)
        if resp.status_code == 404:
            raise CompanyResolutionError(f"Inforegister has no record for {reg_code}")
        resp.raise_for_status()
        html = resp.text

        if "<title>404" in html.lower():
            raise CompanyResolutionError(f"Inforegister has no record for {reg_code}")

        canonical_match = CANONICAL_RE.search(html)
        canonical_url = canonical_match.group(1) if canonical_match else probe_url

        text = clean_html(html)
        company_name = _extract_company_name(text) or input_value.strip()

        return CompanyFetch(
            reg_code=reg_code,
            company_name=company_name,
            source_url=canonical_url,
            raw_text=text,
        )


def _extract_company_name(text: str) -> str | None:
    """Best-effort grab of the legal name from Inforegister's cleaned text."""
    # Inforegister places the legal name on its own line as an <h1>. The page
    # title also matches the entity-suffix regex but contains decoration like
    # "🟢 ... - Overview @ Inforegister.ee" — skip those.
    skip_markers = ("@ Inforegister", "Overview", "Ülevaade", "Обзор")
    for line in text.splitlines()[:80]:
        line = line.strip()
        if not line or any(marker in line for marker in skip_markers):
            continue
        if re.search(r"\b(OÜ|AS|UÜ|MTÜ|FIE|TÜH)\b", line) and len(line) < 120:
            return re.sub(r"\s+info\s*$", "", line).strip()
    return None
