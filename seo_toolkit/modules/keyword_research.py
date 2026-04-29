"""Keyword research: Google Suggest expansion + intent classification."""
from __future__ import annotations

import asyncio
import re
import string
from dataclasses import dataclass, asdict
from typing import Iterable

import httpx

from ..config import SETTINGS

_GOOGLE_SUGGEST_URL = "https://suggestqueries.google.com/complete/search"


@dataclass
class KeywordItem:
    keyword: str
    source: str  # "seed" | "suggest" | "paa" | "related"
    intent: str  # "informational" | "commercial" | "transactional" | "navigational"
    intent_score: float
    word_count: int
    contains_seed: bool

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Intent classification (rules-based — fast, no model required)
# ---------------------------------------------------------------------------

_TRANSACTIONAL = {
    "buy", "purchase", "order", "shop", "deal", "deals", "discount", "coupon",
    "price", "cheap", "cheapest", "free shipping", "for sale",
}
_COMMERCIAL = {
    "best", "top", "review", "reviews", "vs", "comparison", "compare",
    "alternative", "alternatives", "pros and cons", "worth it",
}
_NAVIGATIONAL = {
    "login", "log in", "sign in", "signup", "sign up", "official site",
    "official website", "homepage", "download",
}
_INFORMATIONAL = {
    "how", "what", "why", "where", "when", "who", "guide", "tutorial",
    "learn", "explain", "explanation", "definition", "meaning",
}


def classify_intent(keyword: str) -> tuple[str, float]:
    text = keyword.lower()
    tokens = set(re.findall(r"[a-z']+", text))
    bigrams = {f"{a} {b}" for a, b in zip(text.split(), text.split()[1:])}
    haystack = tokens | bigrams

    scores = {
        "transactional": len(haystack & _TRANSACTIONAL) * 2.0,
        "commercial": len(haystack & _COMMERCIAL) * 1.5,
        "navigational": len(haystack & _NAVIGATIONAL) * 1.5,
        "informational": len(haystack & _INFORMATIONAL) * 1.0,
    }
    if not any(scores.values()):
        return ("informational", 0.5)

    intent = max(scores, key=lambda k: scores[k])
    total = sum(scores.values()) or 1.0
    return (intent, scores[intent] / total)


# ---------------------------------------------------------------------------
# Google Suggest fetcher
# ---------------------------------------------------------------------------

async def _fetch_suggest(client: httpx.AsyncClient, query: str, locale: str) -> list[str]:
    hl, gl = _split_locale(locale)
    params = {"client": "firefox", "q": query, "hl": hl, "gl": gl}
    try:
        r = await client.get(_GOOGLE_SUGGEST_URL, params=params, timeout=SETTINGS.request_timeout)
        if r.status_code != 200:
            return []
        data = r.json()
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
            return [str(s) for s in data[1] if isinstance(s, str)]
    except (httpx.HTTPError, ValueError):
        return []
    return []


def _split_locale(locale: str) -> tuple[str, str]:
    if "-" in locale:
        hl, gl = locale.split("-", 1)
        return hl.lower(), gl.upper()
    return (locale.lower(), "US")


def _alphabet_modifiers() -> list[str]:
    # a..z + 0..9 single-char chains and a few question prefixes
    return list(string.ascii_lowercase) + list("0123456789")


_QUESTION_PREFIXES = ["how", "what", "why", "where", "when", "who", "is", "can", "are", "does", "do"]
_COMMERCIAL_PREFIXES = ["best", "top", "vs", "alternative to", "review of", "buy", "cheap"]


async def expand_keywords(
    seed: str,
    locale: str = "en-US",
    *,
    use_alphabet: bool = True,
    use_question_prefixes: bool = True,
    use_commercial_prefixes: bool = True,
    max_per_source: int = 10,
) -> list[KeywordItem]:
    """Expand a seed keyword via Google Suggest, returning a deduped list."""

    headers = {"User-Agent": SETTINGS.user_agent, "Accept-Language": locale}
    queries: list[tuple[str, str]] = [(seed, "seed")]

    if use_alphabet:
        for c in _alphabet_modifiers():
            queries.append((f"{seed} {c}", "alpha"))
    if use_question_prefixes:
        for p in _QUESTION_PREFIXES:
            queries.append((f"{p} {seed}", "question"))
    if use_commercial_prefixes:
        for p in _COMMERCIAL_PREFIXES:
            queries.append((f"{p} {seed}", "commercial"))

    seen: dict[str, KeywordItem] = {}
    seed_lc = seed.lower()

    async with httpx.AsyncClient(headers=headers) as client:
        results = await asyncio.gather(
            *[_fetch_suggest(client, q, locale) for q, _ in queries],
            return_exceptions=False,
        )

    # Add the seed itself first
    intent, score = classify_intent(seed)
    seen[seed_lc] = KeywordItem(
        keyword=seed,
        source="seed",
        intent=intent,
        intent_score=round(score, 3),
        word_count=len(seed.split()),
        contains_seed=True,
    )

    for (query, source), suggestions in zip(queries, results):
        for s in suggestions[:max_per_source]:
            key = s.strip().lower()
            if not key or key in seen:
                continue
            intent, score = classify_intent(s)
            seen[key] = KeywordItem(
                keyword=s.strip(),
                source="suggest",
                intent=intent,
                intent_score=round(score, 3),
                word_count=len(s.split()),
                contains_seed=seed_lc in key,
            )

    return list(seen.values())


def cluster_by_first_word(keywords: list[KeywordItem]) -> dict[str, list[KeywordItem]]:
    """Quick & dirty clustering by leading question/commercial token."""
    clusters: dict[str, list[KeywordItem]] = {}
    for kw in keywords:
        first = kw.keyword.split()[0].lower() if kw.keyword.split() else "_"
        bucket = first if first in _QUESTION_PREFIXES + _COMMERCIAL_PREFIXES + [
            "best", "top", "buy", "review",
        ] else "core"
        clusters.setdefault(bucket, []).append(kw)
    return clusters


def cluster_by_intent(keywords: list[KeywordItem]) -> dict[str, list[KeywordItem]]:
    out: dict[str, list[KeywordItem]] = {}
    for kw in keywords:
        out.setdefault(kw.intent, []).append(kw)
    return out


def summarize(keywords: Iterable[KeywordItem]) -> dict:
    keywords = list(keywords)
    by_intent: dict[str, int] = {}
    by_source: dict[str, int] = {}
    by_wordcount: dict[str, int] = {"short_1_2": 0, "mid_3_4": 0, "long_5_plus": 0}
    for kw in keywords:
        by_intent[kw.intent] = by_intent.get(kw.intent, 0) + 1
        by_source[kw.source] = by_source.get(kw.source, 0) + 1
        if kw.word_count <= 2:
            by_wordcount["short_1_2"] += 1
        elif kw.word_count <= 4:
            by_wordcount["mid_3_4"] += 1
        else:
            by_wordcount["long_5_plus"] += 1
    return {
        "total": len(keywords),
        "by_intent": by_intent,
        "by_source": by_source,
        "by_wordcount": by_wordcount,
    }
