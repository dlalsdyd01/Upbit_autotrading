"""크롤링 → 감성 분석 → DB upsert 파이프라인."""

from __future__ import annotations

import asyncio
from datetime import datetime

from loguru import logger
from sqlalchemy import select

from app.core import upbit_client
from app.core.db import SessionLocal
from app.crawlers.base import RawArticle, fetch_all
from app.crawlers.beincrypto_kr import BeInCryptoKRCrawler
from app.crawlers.bitcoinist import BitcoinistCrawler
from app.crawlers.blockmedia import BlockMediaCrawler
from app.crawlers.coindesk import CoinDeskCrawler
from app.crawlers.cointelegraph import CointelegraphCrawler
from app.crawlers.cryptopanic import CryptoPanicCrawler
from app.crawlers.cryptoslate import CryptoSlateCrawler
from app.crawlers.decrypt import DecryptCrawler
from app.crawlers.reddit_crypto import RedditCrawler
from app.crawlers.theblock import TheBlockCrawler
from app.crawlers.tokenpost import TokenPostCrawler
from app.models.news import NewsArticle
from app.models.score import SentimentScore
from app.sentiment.analyzer import SentimentResult, analyze_article, normalize_tickers

CRAWLERS = [
    # 한국
    TokenPostCrawler(),
    BlockMediaCrawler(),
    BeInCryptoKRCrawler(),
    # 영어 메이저
    CoinDeskCrawler(),
    CointelegraphCrawler(),
    DecryptCrawler(),
    TheBlockCrawler(),
    CryptoSlateCrawler(),
    BitcoinistCrawler(),
    # 커뮤니티
    RedditCrawler(),
    # 애그리게이터 (군중투표 기반, LLM 안 거침)
    CryptoPanicCrawler(),
]


async def _existing_urls(urls: list[str]) -> set[str]:
    if not urls:
        return set()
    async with SessionLocal() as s:
        rows = await s.execute(
            select(NewsArticle.url).where(NewsArticle.url.in_(urls))
        )
        return {r[0] for r in rows.all()}


async def _persist(article: RawArticle, krw_markets: set[str]) -> NewsArticle | None:
    """1건 분석 + 저장. 이미 있는 URL은 skip. precomputed_sentiment 있으면 LLM 건너뜀."""
    async with SessionLocal() as s:
        exists = await s.execute(select(NewsArticle.id).where(NewsArticle.url == article.url))
        if exists.first():
            return None

    if article.precomputed_sentiment is not None:
        result = SentimentResult(
            sentiment=article.precomputed_sentiment,
            tickers=article.precomputed_tickers or [],
            summary_ko=article.precomputed_summary_ko or "",
            impact=article.precomputed_impact or "low",
        )
    else:
        result = await analyze_article(article.title, article.body, article.source)

    async with SessionLocal() as s:
        news = NewsArticle(
            source=article.source,
            url=article.url,
            title=article.title,
            body=article.body,
            published_at=article.published_at,
        )
        if result is not None:
            news.sentiment = result.sentiment
            news.impact = result.impact
            news.summary_ko = result.summary_ko
            news.analyzed_at = datetime.utcnow()
            tickers = normalize_tickers(result.tickers, krw_markets)
            news.tickers = tickers

            s.add(news)
            await s.flush()  # need news.id

            for t in tickers:
                s.add(
                    SentimentScore(
                        news_id=news.id,
                        ticker=t,
                        sentiment=result.sentiment,
                        impact_weight=result.impact_weight,
                    )
                )
        else:
            s.add(news)  # 분석 실패해도 본문은 저장
        await s.commit()
        return news


async def run_pipeline() -> dict:
    """크롤 → 신규만 분석 → DB. 통계 반환."""
    articles = await fetch_all(CRAWLERS)
    urls = [a.url for a in articles]
    existing = await _existing_urls(urls)
    new_articles = [a for a in articles if a.url not in existing]
    logger.info(
        "crawl: {} fetched, {} existing, {} new",
        len(articles),
        len(existing),
        len(new_articles),
    )

    if not new_articles:
        return {"fetched": len(articles), "new": 0, "analyzed": 0}

    krw_markets = set(await upbit_client.get_krw_markets())

    results = await asyncio.gather(
        *(_persist(a, krw_markets) for a in new_articles),
        return_exceptions=True,
    )
    analyzed = sum(1 for r in results if isinstance(r, NewsArticle) and r.sentiment is not None)
    return {"fetched": len(articles), "new": len(new_articles), "analyzed": analyzed}
