"""FastAPI application: REST endpoints + HTML dashboard."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, AnyHttpUrl

from . import db
from .config import SETTINGS
from .modules.content_analyzer import analyze_content
from .modules.keyword_research import (
    cluster_by_first_word,
    cluster_by_intent,
    expand_keywords,
    summarize,
)
from .modules.serp import fetch_paa_and_related, fetch_serp


_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="SEO Toolkit",
    version="0.1.0",
    description="Personal SEO toolkit: keyword research + content optimization.",
)
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

# Initialize DB at import time (also re-run safely on startup)
db.init_db()


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


# -------- Schemas --------------------------------------------------------------


class KeywordRequest(BaseModel):
    seed: str = Field(..., min_length=1, max_length=200)
    locale: str = "en-US"
    use_alphabet: bool = True
    use_question_prefixes: bool = True
    use_commercial_prefixes: bool = True
    max_per_source: int = Field(10, ge=1, le=20)


class ContentAnalyzeRequest(BaseModel):
    url: AnyHttpUrl
    target_keyword: str = Field(..., min_length=1, max_length=200)
    locale: str = "en-US"
    competitor_limit: int = Field(8, ge=1, le=10)
    serp_provider: str | None = None  # "auto"|"ddg"|"serpapi"|"searchapi"


# -------- API endpoints --------------------------------------------------------


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "version": "0.1.0", "serp_provider_default": SETTINGS.serp_provider}


@app.post("/api/keywords/research")
async def keywords_research(req: KeywordRequest) -> dict[str, Any]:
    items = await expand_keywords(
        req.seed,
        locale=req.locale,
        use_alphabet=req.use_alphabet,
        use_question_prefixes=req.use_question_prefixes,
        use_commercial_prefixes=req.use_commercial_prefixes,
        max_per_source=req.max_per_source,
    )
    related = await fetch_paa_and_related(req.seed, req.locale)
    payload = {
        "seed": req.seed,
        "locale": req.locale,
        "summary": summarize(items),
        "keywords": [k.as_dict() for k in items],
        "clusters_by_intent": {
            k: [x.as_dict() for x in v] for k, v in cluster_by_intent(items).items()
        },
        "clusters_by_first_word": {
            k: [x.as_dict() for x in v] for k, v in cluster_by_first_word(items).items()
        },
        "related_searches": related["related"],
    }
    run_id = db.save_keyword_run(req.seed, req.locale, payload)
    payload["run_id"] = run_id
    return payload


@app.get("/api/keywords/runs")
async def keywords_runs(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return {"runs": db.list_keyword_runs(limit=limit)}


@app.get("/api/keywords/runs/{run_id}")
async def keywords_run(run_id: int) -> dict[str, Any]:
    row = db.get_keyword_run(run_id)
    if not row:
        raise HTTPException(404, f"keyword run {run_id} not found")
    return row


@app.post("/api/content/analyze")
async def content_analyze(req: ContentAnalyzeRequest) -> dict[str, Any]:
    serp_results, provider = await fetch_serp(
        req.target_keyword,
        locale=req.locale,
        limit=req.competitor_limit + 2,
        provider=req.serp_provider,
    )
    report = await analyze_content(
        target_url=str(req.url),
        target_keyword=req.target_keyword,
        serp_results=serp_results,
        competitor_limit=req.competitor_limit,
    )
    payload = report.as_dict()
    payload["serp_provider"] = provider
    payload["serp_results"] = [r.as_dict() for r in serp_results]
    aid = db.save_content_analysis(str(req.url), req.target_keyword, req.locale, payload)
    payload["analysis_id"] = aid
    return payload


@app.get("/api/content/analyses")
async def content_analyses(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return {"analyses": db.list_content_analyses(limit=limit)}


@app.get("/api/content/analyses/{aid}")
async def content_analysis(aid: int) -> dict[str, Any]:
    row = db.get_content_analysis(aid)
    if not row:
        raise HTTPException(404, f"analysis {aid} not found")
    return row


# -------- HTML dashboard -------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    runs = db.list_keyword_runs(limit=10)
    analyses = db.list_content_analyses(limit=10)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "runs": runs,
            "analyses": analyses,
            "settings": {
                "serp_provider": SETTINGS.serp_provider,
                "has_serpapi": bool(SETTINGS.serpapi_key),
                "has_searchapi": bool(SETTINGS.searchapi_key),
                "db_path": str(SETTINGS.db_path),
            },
        },
    )


@app.get("/keywords/{run_id}", response_class=HTMLResponse)
async def keywords_view(request: Request, run_id: int) -> HTMLResponse:
    row = db.get_keyword_run(run_id)
    if not row:
        raise HTTPException(404)
    return templates.TemplateResponse(request, "keywords.html", {"run": row})


@app.get("/content/{aid}", response_class=HTMLResponse)
async def content_view(request: Request, aid: int) -> HTMLResponse:
    row = db.get_content_analysis(aid)
    if not row:
        raise HTTPException(404)
    return templates.TemplateResponse(request, "content.html", {"analysis": row})
