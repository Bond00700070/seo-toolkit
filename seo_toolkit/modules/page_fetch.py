"""Fetch and parse a web page for SEO-relevant fields."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from urllib.parse import urljoin, urlparse

import httpx
import tldextract
from bs4 import BeautifulSoup

from ..config import SETTINGS


@dataclass
class PageInfo:
    url: str
    final_url: str
    status_code: int
    title: str
    meta_description: str
    canonical: str
    og_title: str
    og_description: str
    og_image: str
    headings: dict[str, list[str]] = field(default_factory=dict)
    word_count: int = 0
    text: str = ""
    images_total: int = 0
    images_missing_alt: int = 0
    internal_links: int = 0
    external_links: int = 0
    external_domains: list[str] = field(default_factory=list)
    error: str | None = None

    def as_dict(self) -> dict:
        d = asdict(self)
        d.pop("text", None)  # text is large; expose via .text directly when needed
        return d


def _domain(url: str) -> str:
    e = tldextract.extract(url)
    if not e.domain:
        return ""
    if e.suffix:
        return f"{e.domain}.{e.suffix}"
    return e.domain


def _strip_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside", "form"]):
        tag.decompose()
    main = (
        soup.find("main")
        or soup.find("article")
        or soup.find(attrs={"role": "main"})
        or soup.body
        or soup
    )
    text = main.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    return text


async def fetch_page(url: str) -> PageInfo:
    headers = {"User-Agent": SETTINGS.user_agent, "Accept-Language": "en-US"}
    info = PageInfo(
        url=url, final_url=url, status_code=0, title="",
        meta_description="", canonical="", og_title="",
        og_description="", og_image="",
    )
    try:
        async with httpx.AsyncClient(
            headers=headers, follow_redirects=True, timeout=SETTINGS.request_timeout
        ) as client:
            r = await client.get(url)
        info.status_code = r.status_code
        info.final_url = str(r.url)
        if r.status_code >= 400:
            info.error = f"HTTP {r.status_code}"
            return info
        html = r.text
    except httpx.HTTPError as e:
        info.error = f"fetch_error: {e}"
        return info

    soup = BeautifulSoup(html, "lxml")

    if soup.title and soup.title.string:
        info.title = soup.title.string.strip()
    md = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if md and md.get("content"):
        info.meta_description = md["content"].strip()
    cn = soup.find("link", rel=lambda v: v and "canonical" in v)
    if cn and cn.get("href"):
        info.canonical = urljoin(info.final_url, cn["href"])

    for prop, attr in (
        ("og:title", "og_title"),
        ("og:description", "og_description"),
        ("og:image", "og_image"),
    ):
        m = soup.find("meta", attrs={"property": prop})
        if m and m.get("content"):
            setattr(info, attr, m["content"].strip())

    for level in range(1, 7):
        items = [h.get_text(" ", strip=True) for h in soup.find_all(f"h{level}")]
        info.headings[f"h{level}"] = items

    text = _strip_text(html)
    info.text = text
    info.word_count = len(text.split())

    images = soup.find_all("img")
    info.images_total = len(images)
    info.images_missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())

    page_domain = _domain(info.final_url)
    ext_domains: set[str] = set()
    int_count = 0
    ext_count = 0
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("#") or href.startswith("javascript:") or href.startswith("mailto:"):
            continue
        absolute = urljoin(info.final_url, href)
        d = _domain(absolute)
        if not d:
            continue
        if d == page_domain:
            int_count += 1
        else:
            ext_count += 1
            ext_domains.add(d)
    info.internal_links = int_count
    info.external_links = ext_count
    info.external_domains = sorted(ext_domains)[:50]

    return info
