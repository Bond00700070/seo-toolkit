"""SQLite storage for cached SERPs, keyword research runs, and analyses."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    create_engine,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import SETTINGS


class Base(DeclarativeBase):
    pass


class SerpCache(Base):
    __tablename__ = "serp_cache"
    id = Column(Integer, primary_key=True, autoincrement=True)
    query = Column(String(512), nullable=False, index=True)
    locale = Column(String(16), nullable=False, default="en-US")
    provider = Column(String(32), nullable=False)
    fetched_at = Column(Float, nullable=False)
    payload = Column(JSON, nullable=False)


class KeywordRun(Base):
    __tablename__ = "keyword_runs"
    id = Column(Integer, primary_key=True, autoincrement=True)
    seed = Column(String(512), nullable=False, index=True)
    locale = Column(String(16), nullable=False, default="en-US")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    payload = Column(JSON, nullable=False)


class ContentAnalysis(Base):
    __tablename__ = "content_analyses"
    id = Column(Integer, primary_key=True, autoincrement=True)
    target_url = Column(String(2048), nullable=False, index=True)
    target_keyword = Column(String(512), nullable=False)
    locale = Column(String(16), nullable=False, default="en-US")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    payload = Column(JSON, nullable=False)


def _engine():
    db_path: Path = SETTINGS.db_path
    return create_engine(f"sqlite:///{db_path}", future=True)


_engine_instance = _engine()
SessionLocal = sessionmaker(bind=_engine_instance, autoflush=False, autocommit=False)


def init_db() -> None:
    Base.metadata.create_all(_engine_instance)


def get_serp_from_cache(query: str, locale: str, provider: str, ttl: int) -> dict[str, Any] | None:
    with SessionLocal() as s:
        row = s.execute(
            select(SerpCache)
            .where(SerpCache.query == query)
            .where(SerpCache.locale == locale)
            .where(SerpCache.provider == provider)
            .order_by(SerpCache.fetched_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            return None
        if time.time() - float(row.fetched_at) > ttl:
            return None
        return dict(row.payload)


def save_serp_to_cache(query: str, locale: str, provider: str, payload: dict[str, Any]) -> None:
    with SessionLocal() as s:
        s.add(
            SerpCache(
                query=query,
                locale=locale,
                provider=provider,
                fetched_at=time.time(),
                payload=payload,
            )
        )
        s.commit()


def save_keyword_run(seed: str, locale: str, payload: dict[str, Any]) -> int:
    with SessionLocal() as s:
        row = KeywordRun(seed=seed, locale=locale, payload=payload)
        s.add(row)
        s.commit()
        s.refresh(row)
        return int(row.id)


def list_keyword_runs(limit: int = 50) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.execute(
            select(KeywordRun).order_by(KeywordRun.created_at.desc()).limit(limit)
        ).scalars().all()
        return [
            {
                "id": r.id,
                "seed": r.seed,
                "locale": r.locale,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "keyword_count": len(r.payload.get("keywords", [])),
            }
            for r in rows
        ]


def get_keyword_run(run_id: int) -> dict[str, Any] | None:
    with SessionLocal() as s:
        row = s.get(KeywordRun, run_id)
        if not row:
            return None
        return {
            "id": row.id,
            "seed": row.seed,
            "locale": row.locale,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "payload": row.payload,
        }


def save_content_analysis(target_url: str, target_keyword: str, locale: str, payload: dict[str, Any]) -> int:
    with SessionLocal() as s:
        row = ContentAnalysis(
            target_url=target_url,
            target_keyword=target_keyword,
            locale=locale,
            payload=payload,
        )
        s.add(row)
        s.commit()
        s.refresh(row)
        return int(row.id)


def list_content_analyses(limit: int = 50) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.execute(
            select(ContentAnalysis).order_by(ContentAnalysis.created_at.desc()).limit(limit)
        ).scalars().all()
        return [
            {
                "id": r.id,
                "target_url": r.target_url,
                "target_keyword": r.target_keyword,
                "locale": r.locale,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]


def get_content_analysis(aid: int) -> dict[str, Any] | None:
    with SessionLocal() as s:
        row = s.get(ContentAnalysis, aid)
        if not row:
            return None
        return {
            "id": row.id,
            "target_url": row.target_url,
            "target_keyword": row.target_keyword,
            "locale": row.locale,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "payload": row.payload,
        }
