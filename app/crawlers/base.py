"""크롤러 공통 인터페이스 + 유틸."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

import feedparser
import httpx
from loguru import logger


@dataclass
class RawArticle:
    source: str
    url: str
    title: str
    body: str | None
    published_at: datetime | None
    # 선택: 크롤러가 미리 계산한 감성/티커가 있으면 LLM 안 거침.
    # 예) CryptoPanic 군중 투표 → 바로 sentiment 계산
    precomputed_sentiment: float | None = None
    precomputed_tickers: list[str] | None = None
    precomputed_impact: str | None = None       # low|medium|high
    precomputed_summary_ko: str | None = None


class BaseCrawler:
    source_name: str = "base"

    async def fetch(self) -> list[RawArticle]:
        raise NotImplementedError


class RSSCrawler(BaseCrawler):
    """RSS 피드 한 개 → RawArticle 리스트."""

    feed_url: str = ""

    async def fetch(self) -> list[RawArticle]:
        # feedparser는 동기 → to_thread
        feed = await asyncio.to_thread(feedparser.parse, self.feed_url)
        out: list[RawArticle] = []
        for e in feed.entries:
            pub: datetime | None = None
            if getattr(e, "published_parsed", None):
                try:
                    pub = datetime(*e.published_parsed[:6])
                except Exception:
                    pub = None
            body = (
                getattr(e, "summary", None)
                or getattr(e, "description", None)
                or ""
            )
            out.append(
                RawArticle(
                    source=self.source_name,
                    url=e.link,
                    title=getattr(e, "title", "").strip(),
                    body=str(body)[:4000],
                    published_at=pub,
                )
            )
        logger.info("[{}] fetched {} items", self.source_name, len(out))
        return out


async def fetch_all(crawlers: Iterable[BaseCrawler]) -> list[RawArticle]:
    """여러 크롤러 병렬 실행 → 합쳐서 반환. 실패한 건 빈 리스트."""
    results = await asyncio.gather(
        *(c.fetch() for c in crawlers), return_exceptions=True
    )
    out: list[RawArticle] = []
    for r in results:
        if isinstance(r, Exception):
            logger.exception("crawler failed: {}", r)
            continue
        out.extend(r)
    return out
