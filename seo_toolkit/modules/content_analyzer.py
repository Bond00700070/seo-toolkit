"""Content gap + on-page audit using TF-IDF over top SERP results."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field, asdict
from typing import Iterable

import math
from collections import Counter

from .page_fetch import PageInfo, fetch_page
from .serp import SerpResult


@dataclass
class GapTerm:
    term: str
    competitor_score: float
    target_score: float
    gap: float

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ContentAnalysisReport:
    target_url: str
    target_keyword: str
    target: dict
    competitor_pages: list[dict]
    avg_competitor_word_count: int
    target_word_count: int
    word_count_gap: int
    keyword_density: float
    keyword_in_title: bool
    keyword_in_h1: bool
    keyword_in_meta: bool
    keyword_in_first_100_words: bool
    readability_flesch: float
    headings_summary: dict[str, int]
    missing_terms: list[GapTerm]
    extra_terms: list[GapTerm]  # terms target uses that competitors don't (less critical)
    suggestions: list[str] = field(default_factory=list)
    competitor_titles: list[str] = field(default_factory=list)
    competitor_h1_examples: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["missing_terms"] = [t.as_dict() if hasattr(t, "as_dict") else t for t in d["missing_terms"]]
        d["extra_terms"] = [t.as_dict() if hasattr(t, "as_dict") else t for t in d["extra_terms"]]
        return d


# Compact English stopword list (curated subset of NLTK / sklearn lists).
_STOPWORDS: set[str] = {
    "a","about","above","after","again","against","all","am","an","and","any",
    "are","as","at","be","because","been","before","being","below","between",
    "both","but","by","can","could","did","do","does","doing","don","down",
    "during","each","few","for","from","further","had","has","have","having",
    "he","her","here","hers","herself","him","himself","his","how","i","if",
    "in","into","is","it","its","itself","just","me","more","most","my",
    "myself","no","nor","not","now","of","off","on","once","only","or",
    "other","our","ours","ourselves","out","over","own","same","she",
    "should","so","some","such","than","that","the","their","theirs",
    "them","themselves","then","there","these","they","this","those",
    "through","to","too","under","until","up","very","was","we","were",
    "what","when","where","which","while","who","whom","why","will","with",
    "would","you","your","yours","yourself","yourselves",
    "use","using","used","uses","make","makes","made","way",
    "thing","things","really","like","also","may","many",
    "much","see","get","want","need","best","new",
}


def _normalize_keyword(kw: str) -> str:
    return re.sub(r"\s+", " ", kw).strip().lower()


def _keyword_in(text: str, kw: str) -> bool:
    return kw.lower() in text.lower()


def _density(text: str, kw: str) -> float:
    if not text:
        return 0.0
    text_lc = text.lower()
    matches = len(re.findall(rf"\b{re.escape(kw.lower())}\b", text_lc))
    words = max(len(text.split()), 1)
    return round(matches / words * 100, 3)


def _heading_count(headings: dict[str, list[str]]) -> dict[str, int]:
    return {k: len(v) for k, v in headings.items()}


def _first_n_words(text: str, n: int) -> str:
    return " ".join(text.split()[:n])


_VOWEL_GROUPS_RE = re.compile(r"[aeiouy]+", re.I)


def _count_syllables(word: str) -> int:
    """Approximate syllable count using vowel groups (good enough for Flesch)."""
    w = word.lower().strip()
    if not w or not any(c.isalpha() for c in w):
        return 0
    if w.endswith("e") and len(w) > 2 and not w.endswith("le"):
        w = w[:-1]
    groups = _VOWEL_GROUPS_RE.findall(w)
    return max(len(groups), 1)


def _flesch_reading_ease(text: str) -> float:
    """Pure-Python Flesch Reading Ease score."""
    if not text:
        return 0.0
    sentences = re.split(r"[.!?]+", text)
    sentences = [s for s in sentences if s.strip()]
    n_sentences = max(len(sentences), 1)
    words = re.findall(r"[A-Za-z][A-Za-z'\-]*", text)
    n_words = max(len(words), 1)
    n_syllables = sum(_count_syllables(w) for w in words)
    asl = n_words / n_sentences
    asw = n_syllables / n_words
    return round(206.835 - 1.015 * asl - 84.6 * asw, 2)


_TOKEN_RE = re.compile(r"\b[a-zA-Z][a-zA-Z\-']{2,}\b")


def _tokenize_for_tfidf(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text)]


def _doc_terms(text: str) -> Counter[str]:
    """Unigrams + bigrams (skip-stopword), counts."""
    toks = [t for t in _tokenize_for_tfidf(text) if t not in _STOPWORDS and len(t) >= 3]
    counts: Counter[str] = Counter(toks)
    # bigrams (only when neither side is a stopword and both ≥ 3 chars)
    raw = _tokenize_for_tfidf(text)
    for a, b in zip(raw, raw[1:]):
        if a in _STOPWORDS or b in _STOPWORDS or len(a) < 3 or len(b) < 3:
            continue
        counts[f"{a} {b}"] += 1
    return counts


def _build_corpus_terms(corpus: list[str], top_n: int = 100) -> tuple[list[str], list[float]]:
    """Pure-Python TF-IDF: return top_n terms by mean TF-IDF across the corpus."""
    if not any(corpus):
        return [], []
    n_docs = len(corpus)
    doc_term_counts: list[Counter[str]] = [_doc_terms(d) for d in corpus]
    doc_lengths = [max(sum(c.values()), 1) for c in doc_term_counts]
    df: Counter[str] = Counter()
    for c in doc_term_counts:
        df.update(c.keys())
    # cap at max_df=0.95 when there are multiple docs
    max_df = int(n_docs * 0.95) if n_docs >= 4 else n_docs
    mean_scores: dict[str, float] = {}
    for term, doc_freq in df.items():
        if doc_freq > max_df:
            continue
        idf = math.log((1 + n_docs) / (1 + doc_freq)) + 1.0
        total = 0.0
        for c, length in zip(doc_term_counts, doc_lengths):
            tf = c.get(term, 0) / length
            total += tf * idf
        mean_scores[term] = total / n_docs
    ordered = sorted(mean_scores.items(), key=lambda x: x[1], reverse=True)[:top_n]
    return [t for t, _ in ordered], [s for _, s in ordered]


def _term_score_in_doc(term: str, doc: str) -> float:
    if not doc:
        return 0.0
    doc_lc = doc.lower()
    occurrences = len(re.findall(rf"\b{re.escape(term)}\b", doc_lc))
    return occurrences / max(len(doc.split()), 1) * 1000.0  # per 1000 words


async def analyze_content(
    target_url: str,
    target_keyword: str,
    serp_results: list[SerpResult],
    *,
    competitor_limit: int = 8,
    target_page: PageInfo | None = None,
) -> ContentAnalysisReport:
    """Fetch target + top competitors, compute gaps and produce a report."""

    target = target_page or await fetch_page(target_url)

    competitor_urls = [r.url for r in serp_results if r.url and r.url != target.final_url][:competitor_limit]
    competitor_pages: list[PageInfo] = []
    if competitor_urls:
        competitor_pages = await asyncio.gather(*[fetch_page(u) for u in competitor_urls])
    competitor_pages = [p for p in competitor_pages if p.error is None and p.word_count > 50]

    keyword_lc = _normalize_keyword(target_keyword)
    target_text = target.text or ""

    # word counts
    target_wc = target.word_count
    avg_comp_wc = (
        int(sum(p.word_count for p in competitor_pages) / len(competitor_pages))
        if competitor_pages else 0
    )

    # term gap
    if competitor_pages:
        comp_corpus = [p.text for p in competitor_pages]
        comp_terms, comp_scores = _build_corpus_terms(comp_corpus, top_n=80)
    else:
        comp_terms, comp_scores = [], []

    missing: list[GapTerm] = []
    extra: list[GapTerm] = []
    if comp_terms:
        for term, c_score in zip(comp_terms, comp_scores):
            t_score = _term_score_in_doc(term, target_text)
            gap = float(c_score) * 1000 - t_score
            if t_score == 0.0 and float(c_score) > 0.0:
                missing.append(
                    GapTerm(
                        term=term,
                        competitor_score=round(float(c_score) * 1000, 3),
                        target_score=round(t_score, 3),
                        gap=round(gap, 3),
                    )
                )
            elif t_score > 0.0 and float(c_score) == 0.0:
                extra.append(
                    GapTerm(
                        term=term,
                        competitor_score=0.0,
                        target_score=round(t_score, 3),
                        gap=-round(t_score, 3),
                    )
                )

    missing.sort(key=lambda x: x.gap, reverse=True)
    missing = missing[:25]
    extra = extra[:15]

    # heading checks
    h1s = target.headings.get("h1", []) if target.headings else []
    headings_summary = _heading_count(target.headings or {})

    keyword_in_title = _keyword_in(target.title, keyword_lc)
    keyword_in_h1 = any(_keyword_in(h, keyword_lc) for h in h1s)
    keyword_in_meta = _keyword_in(target.meta_description, keyword_lc)
    first100 = _first_n_words(target_text, 100)
    keyword_in_first_100 = _keyword_in(first100, keyword_lc)
    density = _density(target_text, keyword_lc)

    # readability
    try:
        flesch = _flesch_reading_ease(target_text) if target_text else 0.0
    except Exception:
        flesch = 0.0

    # suggestions
    suggestions: list[str] = []
    if not keyword_in_title:
        suggestions.append(
            f'Add the target keyword "{target_keyword}" to the page <title> '
            f"(ideally near the beginning)."
        )
    if not keyword_in_h1:
        suggestions.append(
            f'Add the target keyword "{target_keyword}" to an <h1> heading.'
        )
    if len(h1s) == 0:
        suggestions.append("The page is missing an <h1>. Add exactly one <h1> with the target keyword.")
    elif len(h1s) > 1:
        suggestions.append(
            f"There are {len(h1s)} <h1> tags — keep exactly one <h1> per page."
        )
    if not keyword_in_meta:
        suggestions.append(
            f'Add the target keyword "{target_keyword}" to the meta description.'
        )
    if not keyword_in_first_100:
        suggestions.append(
            f'Mention "{target_keyword}" in the first 100 words of the body.'
        )
    if density < 0.3:
        suggestions.append(
            f"Keyword density is low ({density}%). Aim for ~0.5-1.5% (don't keyword-stuff)."
        )
    elif density > 3.0:
        suggestions.append(
            f"Keyword density is too high ({density}%). Trim repetitions to stay below ~2%."
        )
    if avg_comp_wc and target_wc < int(avg_comp_wc * 0.7):
        suggestions.append(
            f"Your content is shorter ({target_wc} words) than the top-10 average "
            f"({avg_comp_wc} words). Consider expanding with the missing terms below."
        )
    if target.images_total and target.images_missing_alt:
        suggestions.append(
            f"{target.images_missing_alt}/{target.images_total} images are missing alt text. "
            "Add descriptive alt attributes for accessibility + image SEO."
        )
    if not target.canonical:
        suggestions.append("No canonical URL found. Add <link rel='canonical' href='…'>.")
    if not target.og_title or not target.og_description:
        suggestions.append("Add Open Graph tags (og:title, og:description, og:image) for social previews.")
    if missing:
        top_missing = ", ".join(t.term for t in missing[:6])
        suggestions.append(
            f"Top semantic gaps vs top-10: weave these naturally into your copy → {top_missing}."
        )

    # competitor metadata snapshots
    comp_titles = [p.title for p in competitor_pages if p.title][:competitor_limit]
    comp_h1s: list[str] = []
    for p in competitor_pages:
        for h in p.headings.get("h1", []):
            comp_h1s.append(h)
            if len(comp_h1s) >= 8:
                break
        if len(comp_h1s) >= 8:
            break

    return ContentAnalysisReport(
        target_url=target.final_url,
        target_keyword=target_keyword,
        target=target.as_dict(),
        competitor_pages=[p.as_dict() for p in competitor_pages],
        avg_competitor_word_count=avg_comp_wc,
        target_word_count=target_wc,
        word_count_gap=avg_comp_wc - target_wc if avg_comp_wc else 0,
        keyword_density=density,
        keyword_in_title=keyword_in_title,
        keyword_in_h1=keyword_in_h1,
        keyword_in_meta=keyword_in_meta,
        keyword_in_first_100_words=keyword_in_first_100,
        readability_flesch=round(flesch, 2),
        headings_summary=headings_summary,
        missing_terms=missing,
        extra_terms=extra,
        suggestions=suggestions,
        competitor_titles=comp_titles,
        competitor_h1_examples=comp_h1s,
    )
