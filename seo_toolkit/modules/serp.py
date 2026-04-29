"""SERP fetcher with multiple providers (DuckDuckGo HTML default, optional SerpAPI/SearchAPI)."""
from __future__ import annotations

import asyncio
import re
import urllib.parse
from dataclasses import dataclass, asdict
from typing import Any

import httpx
from bs4 import BeautifulSoup

from ..config import SETTINGS
from ..db import get_serp_from_cache, save_serp_to_cache


@dataclass
class SerpResult:
    rank: int
    title: str
    url: str
    snippet: str

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# DuckDuckGo HTML (default — no API key required)
# ---------------------------------------------------------------------------

_DDG_URL = "https://html.duckduckgo.com/html/"


def _clean_ddg_url(url: str) -> str:
    # DDG uses /l/?uddg=<encoded_real_url>
    if url.startswith("//"):
        url = "https:" + url
    if "/l/?" in url and "uddg=" in url:
        m = re.search(r"uddg=([^&]+)", url)
        if m:
            return urllib.parse.unquote(m.group(1))
    return url


async def fetch_ddg(query: str, locale: str = "en-US", limit: int = 10) -> list[SerpResult]:
    headers = {"User-Agent": SETTINGS.user_agent, "Accept-Language": locale}
    data = {"q": query, "kl": locale.replace("-", "_").lower()}
    async with httpx.AsyncClient(
        headers=headers,
        timeout=SETTINGS.request_timeout,
        follow_redirects=True,
    ) as client:
        r = await client.post(_DDG_URL, data=data)
        r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    out: list[SerpResult] = []
    for i, result in enumerate(soup.select("div.result, div.web-result"), start=1):
        a = result.select_one("a.result__a") or result.select_one("a.result__url") or result.find("a")
        snippet_el = result.select_one(".result__snippet") or result.select_one(".result-snippet")
        if not a or not a.get_text(strip=True):
            continue
        url = _clean_ddg_url(a.get("href", ""))
        title = a.get_text(strip=True)
        snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
        out.append(SerpResult(rank=len(out) + 1, title=title, url=url, snippet=snippet))
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# SerpAPI (optional, requires SERPAPI_KEY)
# ---------------------------------------------------------------------------

async def fetch_serpapi(query: str, locale: str = "en-US", limit: int = 10) -> list[SerpResult]:
    key = SETTINGS.serpapi_key
    if not key:
        raise RuntimeError("SERPAPI_KEY not set")
    hl, gl = (locale.split("-", 1) + ["us"])[:2]
    params = {
        "q": query,
        "engine": "google",
        "api_key": key,
        "hl": hl.lower(),
        "gl": gl.lower(),
        "num": str(limit),
    }
    async with httpx.AsyncClient(timeout=SETTINGS.request_timeout) as client:
        r = await client.get("https://serpapi.com/search", params=params)
        r.raise_for_status()
        data = r.json()
    out: list[SerpResult] = []
    for i, item in enumerate(data.get("organic_results", []), start=1):
        out.append(
            SerpResult(
                rank=i,
                title=item.get("title", ""),
                url=item.get("link", ""),
                snippet=item.get("snippet", ""),
            )
        )
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# SearchAPI.io (optional, requires SEARCHAPI_KEY)
# ---------------------------------------------------------------------------

async def fetch_searchapi(query: str, locale: str = "en-US", limit: int = 10) -> list[SerpResult]:
    key = SETTINGS.searchapi_key
    if not key:
        raise RuntimeError("SEARCHAPI_KEY not set")
    hl, gl = (locale.split("-", 1) + ["us"])[:2]
    params = {
        "q": query,
        "engine": "google",
        "api_key": key,
        "hl": hl.lower(),
        "gl": gl.lower(),
        "num": str(limit),
    }
    async with httpx.AsyncClient(timeout=SETTINGS.request_timeout) as client:
        r = await client.get("https://www.searchapi.io/api/v1/search", params=params)
        r.raise_for_status()
        data = r.json()
    out: list[SerpResult] = []
    for i, item in enumerate(data.get("organic_results", []), start=1):
        out.append(
            SerpResult(
                rank=i,
                title=item.get("title", ""),
                url=item.get("link", ""),
                snippet=item.get("snippet", ""),
            )
        )
        if len(out) >= limit:
            break
    return out


async def fetch_serp(
    query: str,
    locale: str = "en-US",
    limit: int = 10,
    *,
    provider: str | None = None,
    use_cache: bool = True,
) -> tuple[list[SerpResult], str]:
    """Returns (results, provider_used)."""

    chosen = provider or SETTINGS.serp_provider
    if chosen == "auto":
        if SETTINGS.serpapi_key:
            chosen = "serpapi"
        elif SETTINGS.searchapi_key:
            chosen = "searchapi"
        else:
            chosen = "ddg"

    if use_cache:
        cached = get_serp_from_cache(query, locale, chosen, SETTINGS.cache_ttl_seconds)
        if cached:
            results = [SerpResult(**r) for r in cached["results"][:limit]]
            return results, chosen

    if chosen == "ddg":
        results = await fetch_ddg(query, locale, limit)
    elif chosen == "serpapi":
        results = await fetch_serpapi(query, locale, limit)
    elif chosen == "searchapi":
        results = await fetch_searchapi(query, locale, limit)
    else:
        raise ValueError(f"Unknown SERP provider: {chosen}")

    save_serp_to_cache(
        query, locale, chosen,
        {"results": [r.as_dict() for r in results]},
    )
    return results, chosen


# ---------------------------------------------------------------------------
# People Also Ask + Related Searches (best-effort scrape from DDG/Google)
# ---------------------------------------------------------------------------

async def fetch_paa_and_related(query: str, locale: str = "en-US") -> dict[str, list[str]]:
    """Best-effort PAA / related questions via DuckDuckGo Lite suggestions."""
    headers = {"User-Agent": SETTINGS.user_agent, "Accept-Language": locale}
    url = "https://html.duckduckgo.com/html/"
    try:
        async with httpx.AsyncClient(
            headers=headers,
            timeout=SETTINGS.request_timeout,
            follow_redirects=True,
        ) as client:
            r = await client.get(url, params={"q": query})
            r.raise_for_status()
    except httpx.HTTPError:
        return {"related": [], "paa": []}
    soup = BeautifulSoup(r.text, "lxml")
    related: list[str] = []
    for a in soup.select(".related-searches__link, a.zci__more-at"):
        text = a.get_text(strip=True)
        if text and text.lower() != query.lower():
            related.append(text)
    return {"related": related[:15], "paa": []}
