"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass


@dataclass
class Settings:
    db_path: Path
    user_agent: str
    serpapi_key: str | None
    searchapi_key: str | None
    request_timeout: float
    serp_provider: str
    enable_embeddings: bool
    cache_ttl_seconds: int


def _default_data_dir() -> Path:
    # Fly.io persistent volume is mounted at /data; prefer it when writable.
    fly_data = Path("/data")
    if fly_data.exists() and os.access(fly_data, os.W_OK):
        return fly_data / "seo_toolkit"
    return Path.home() / ".seo_toolkit"


def load_settings() -> Settings:
    base = Path(os.environ.get("SEO_TK_DATA_DIR", _default_data_dir()))
    base.mkdir(parents=True, exist_ok=True)
    return Settings(
        db_path=base / "seo_toolkit.sqlite3",
        user_agent=os.environ.get(
            "SEO_TK_USER_AGENT",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36",
        ),
        serpapi_key=os.environ.get("SERPAPI_KEY"),
        searchapi_key=os.environ.get("SEARCHAPI_KEY"),
        request_timeout=float(os.environ.get("SEO_TK_TIMEOUT", "20")),
        serp_provider=os.environ.get("SEO_TK_SERP_PROVIDER", "auto"),
        enable_embeddings=os.environ.get("SEO_TK_EMBEDDINGS", "0") == "1",
        cache_ttl_seconds=int(os.environ.get("SEO_TK_CACHE_TTL", "86400")),
    )


SETTINGS = load_settings()
