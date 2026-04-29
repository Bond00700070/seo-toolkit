"""Command-line interface."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import db
from .modules.content_analyzer import analyze_content
from .modules.keyword_research import expand_keywords, summarize
from .modules.serp import fetch_serp


app = typer.Typer(add_completion=False, help="SEO Toolkit CLI")
console = Console()


@app.callback()
def _init() -> None:
    db.init_db()


@app.command("keywords")
def keywords_cmd(
    seed: str = typer.Argument(..., help="Seed keyword."),
    locale: str = typer.Option("en-US", help="Locale, e.g. en-US, ar-SA, fr-FR."),
    no_alphabet: bool = typer.Option(False, "--no-alphabet"),
    no_questions: bool = typer.Option(False, "--no-questions"),
    no_commercial: bool = typer.Option(False, "--no-commercial"),
    max_per_source: int = typer.Option(10, "--max-per-source", min=1, max=20),
    output_json: Path | None = typer.Option(None, "--json", help="Write full JSON to this path."),
    save: bool = typer.Option(True, "--save/--no-save", help="Save run to local DB."),
) -> None:
    """Expand a seed keyword into a research list."""

    items = asyncio.run(
        expand_keywords(
            seed,
            locale=locale,
            use_alphabet=not no_alphabet,
            use_question_prefixes=not no_questions,
            use_commercial_prefixes=not no_commercial,
            max_per_source=max_per_source,
        )
    )
    summary = summarize(items)

    table = Table(title=f"Keyword Research: '{seed}' ({summary['total']} keywords)")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Keyword", style="bold")
    table.add_column("Intent")
    table.add_column("Words", justify="right")
    table.add_column("Source")
    for i, kw in enumerate(items, start=1):
        table.add_row(str(i), kw.keyword, kw.intent, str(kw.word_count), kw.source)
        if i >= 50 and not output_json:
            table.add_row("…", f"(+{summary['total'] - 50} more — use --json to dump full list)", "", "", "")
            break
    console.print(table)
    console.print("Summary:", summary)

    if output_json:
        payload = {
            "seed": seed,
            "locale": locale,
            "summary": summary,
            "keywords": [k.as_dict() for k in items],
        }
        output_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
        console.print(f"[green]Saved JSON →[/green] {output_json}")
    if save:
        run_id = db.save_keyword_run(
            seed, locale,
            {"seed": seed, "locale": locale, "summary": summary, "keywords": [k.as_dict() for k in items]},
        )
        console.print(f"[blue]Saved run id:[/blue] {run_id}")


@app.command("analyze")
def analyze_cmd(
    url: str = typer.Argument(..., help="Target URL on your own site."),
    target_keyword: str = typer.Argument(..., help="Primary keyword to optimize for."),
    locale: str = typer.Option("en-US"),
    competitor_limit: int = typer.Option(8, "--competitors", min=1, max=10),
    provider: str | None = typer.Option(None, "--provider", help="auto|ddg|serpapi|searchapi"),
    output_json: Path | None = typer.Option(None, "--json"),
    save: bool = typer.Option(True, "--save/--no-save"),
) -> None:
    """Analyze a page against the top SERP results for a keyword."""

    serp_results, used = asyncio.run(
        fetch_serp(target_keyword, locale=locale, limit=competitor_limit + 2, provider=provider)
    )
    console.print(f"[green]SERP via {used}[/green]: {len(serp_results)} results")

    report = asyncio.run(
        analyze_content(
            target_url=url,
            target_keyword=target_keyword,
            serp_results=serp_results,
            competitor_limit=competitor_limit,
        )
    )

    console.rule(f"Target: {report.target_url}")
    console.print(f"Title:    {report.target.get('title', '')}")
    console.print(f"Meta:     {report.target.get('meta_description', '')}")
    console.print(
        f"Words:    [bold]{report.target_word_count}[/bold]  "
        f"(competitor avg {report.avg_competitor_word_count}, "
        f"gap {report.word_count_gap:+d})"
    )
    console.print(
        f"Keyword:  in_title={report.keyword_in_title}  "
        f"in_h1={report.keyword_in_h1}  in_meta={report.keyword_in_meta}  "
        f"in_first_100={report.keyword_in_first_100_words}  "
        f"density={report.keyword_density}%"
    )
    console.print(f"Readability (Flesch): {report.readability_flesch}")
    console.print(f"Headings:  {report.headings_summary}")

    if report.missing_terms:
        t = Table(title="Top semantic gaps vs top-10 (terms competitors use, you don't)")
        t.add_column("#", justify="right", style="dim")
        t.add_column("Term", style="bold")
        t.add_column("Comp score", justify="right")
        t.add_column("Your score", justify="right")
        t.add_column("Gap", justify="right")
        for i, term in enumerate(report.missing_terms[:20], start=1):
            t.add_row(str(i), term.term, f"{term.competitor_score:.2f}",
                      f"{term.target_score:.2f}", f"{term.gap:.2f}")
        console.print(t)

    if report.suggestions:
        console.rule("Suggestions")
        for i, s in enumerate(report.suggestions, start=1):
            console.print(f"[bold cyan]{i}.[/bold cyan] {s}")

    if output_json:
        payload = report.as_dict()
        payload["serp_provider"] = used
        payload["serp_results"] = [r.as_dict() for r in serp_results]
        output_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
        console.print(f"[green]Saved JSON →[/green] {output_json}")
    if save:
        payload = report.as_dict()
        payload["serp_provider"] = used
        payload["serp_results"] = [r.as_dict() for r in serp_results]
        aid = db.save_content_analysis(url, target_keyword, locale, payload)
        console.print(f"[blue]Saved analysis id:[/blue] {aid}")


@app.command("serve")
def serve_cmd(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8000),
    reload: bool = typer.Option(False, "--reload"),
) -> None:
    """Run the FastAPI dashboard."""
    import uvicorn

    uvicorn.run("seo_toolkit.api:app", host=host, port=port, reload=reload)


@app.command("runs")
def runs_cmd(limit: int = typer.Option(20, min=1, max=200)) -> None:
    """List previous keyword research runs."""
    rows = db.list_keyword_runs(limit=limit)
    t = Table(title="Keyword Research Runs")
    t.add_column("ID")
    t.add_column("Seed")
    t.add_column("Locale")
    t.add_column("Keywords", justify="right")
    t.add_column("Created")
    for r in rows:
        t.add_row(str(r["id"]), r["seed"], r["locale"], str(r["keyword_count"]), r["created_at"] or "")
    console.print(t)


@app.command("analyses")
def analyses_cmd(limit: int = typer.Option(20, min=1, max=200)) -> None:
    """List previous content analyses."""
    rows = db.list_content_analyses(limit=limit)
    t = Table(title="Content Analyses")
    t.add_column("ID")
    t.add_column("URL")
    t.add_column("Keyword")
    t.add_column("Created")
    for r in rows:
        t.add_row(str(r["id"]), r["target_url"], r["target_keyword"], r["created_at"] or "")
    console.print(t)


if __name__ == "__main__":
    app()
