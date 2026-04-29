# SEO Toolkit

A focused, single-site SEO toolkit written in Python (FastAPI + Scikit-learn).

**Two main capabilities:**

1. **Keyword Research** — expand a seed keyword via Google Suggest (alphabet + question + commercial chains), classify each result by intent (informational / commercial / transactional / navigational), and cluster them.
2. **Content Optimization** — fetch your page and the top SERP results for a target keyword, then compute:
   - Word-count gap vs. top 10
   - Keyword presence in title / H1 / meta / first 100 words
   - Keyword density
   - Readability (Flesch)
   - **Semantic-gap analysis** (TF-IDF) — terms competitors use that you don't
   - Heading structure check
   - Image alt-text and Open Graph audit
   - Concrete, prioritized suggestions

It runs **completely locally** with **no API keys required** by default (uses DuckDuckGo HTML for SERPs and Google Suggest for keyword expansion). You can plug in **SerpAPI** or **SearchAPI** for real Google SERPs if you want.

---

## Install

```bash
cd seo_toolkit
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

> **Note:** Python 3.10+ required. First scikit-learn install can take a couple of minutes.

Optional, for higher-quality keyword clustering with semantic embeddings:

```bash
pip install -e .[embeddings]
```

---

## Quick Start

### 1. Web Dashboard (recommended)

```bash
seo-tk serve
```

Open http://127.0.0.1:8000 — you get:
- A keyword-research form
- A content-analysis form
- Lists of past runs (saved to a local SQLite DB at `~/.seo_toolkit/seo_toolkit.sqlite3`)
- API docs at `/docs`

### 2. CLI

```bash
# keyword expansion
seo-tk keywords "best mt5 expert advisor" --locale en-US

# arabic example
seo-tk keywords "افضل اكسبيرت ذهب" --locale ar-SA

# content analysis (compares your page to top-10 SERP for the keyword)
seo-tk analyze https://yoursite.com/best-ea-gold "best mt5 expert advisor"

# list past runs
seo-tk runs
seo-tk analyses
```

The CLI saves results to the same local DB and can also dump full JSON with `--json output.json`.

### 3. REST API

```bash
seo-tk serve
# in another shell:
curl -X POST http://127.0.0.1:8000/api/keywords/research \
  -H "Content-Type: application/json" \
  -d '{"seed":"best mt5 ea","locale":"en-US"}'

curl -X POST http://127.0.0.1:8000/api/content/analyze \
  -H "Content-Type: application/json" \
  -d '{"url":"https://yoursite.com/post","target_keyword":"best mt5 ea"}'
```

---

## Configuration (env vars)

| Variable | Default | Purpose |
|---|---|---|
| `SEO_TK_DATA_DIR` | `~/.seo_toolkit` | Where SQLite DB and caches live |
| `SEO_TK_USER_AGENT` | desktop Chrome | Used for fetching pages and SERPs |
| `SEO_TK_TIMEOUT` | `20` | HTTP timeout (seconds) |
| `SEO_TK_SERP_PROVIDER` | `auto` | `auto` / `ddg` / `serpapi` / `searchapi` |
| `SEO_TK_CACHE_TTL` | `86400` | SERP cache TTL in seconds (24h) |
| `SERPAPI_KEY` | _(unset)_ | If set, Google SERPs via [SerpAPI](https://serpapi.com) |
| `SEARCHAPI_KEY` | _(unset)_ | If set, Google SERPs via [SearchAPI.io](https://www.searchapi.io) |

Default behavior with no keys: keyword expansion uses Google Suggest (free, public endpoint) and SERPs come from DuckDuckGo HTML. This is sufficient for personal use.

---

## What's inside

```
seo_toolkit/
├── pyproject.toml
├── README.md
└── seo_toolkit/
    ├── api.py                # FastAPI app + dashboard routes
    ├── cli.py                # Typer CLI (seo-tk)
    ├── config.py             # Env var settings
    ├── db.py                 # SQLite storage
    ├── modules/
    │   ├── keyword_research.py  # Google Suggest expansion + intent
    │   ├── serp.py              # DuckDuckGo / SerpAPI / SearchAPI
    │   ├── page_fetch.py        # HTML parsing of your page + competitors
    │   └── content_analyzer.py  # TF-IDF gap analysis + on-page audit
    ├── templates/            # Jinja2 + Tailwind UI
    └── static/
```

---

## How the Semantic-Gap Analysis Works

For each content-analysis run:

1. The toolkit fetches the **top 8–10 SERP results** for the target keyword.
2. Each competitor page is downloaded and stripped down to its main body text.
3. A **TF-IDF vectorizer** (1- and 2-grams, English stopwords removed) is fitted across the competitor corpus.
4. For each top-ranked term, the toolkit measures how often it appears in **your page**.
5. Terms that competitors use heavily but your page barely covers are surfaced as "gap terms."
6. Suggestions are generated based on:
   - Word-count delta vs. competitors
   - Missing on-page elements (H1, meta, OG, canonical)
   - Keyword placement and density
   - Top gap terms

This mirrors the core of premium tools like SurferSEO / Frase / Clearscope at a basic level, suitable for a single-site personal workflow.

---

## Roadmap (if you want me to extend it)

- [ ] Internal-link graph builder (full-site crawl)
- [ ] Schema.org / JSON-LD validator
- [ ] Rank tracker (daily scheduled job + history charts)
- [ ] Multi-language sentence-transformer clustering
- [ ] Auto-generated content briefs (export to Markdown)
- [ ] Google Search Console integration

---

## License

MIT — use it however you like for your own site.
