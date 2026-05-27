"""Reddit JSON API crawler — /r/CryptoCurrency + /r/Bitcoin 인기 글.

OAuth 없이도 .json 엔드포인트 사용 가능 (User-Agent 헤더만 필수).
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

import httpx
from loguru import logger

from app.crawlers.base import BaseCrawler, RawArticle


class RedditCrawler(BaseCrawler):
    source_name = "reddit"
    subreddits: tuple[str, ...] = (
        "CryptoCurrency", "Bitcoin", "ethereum", "altcoin", "CryptoMarkets",
    )
    limit_per_sub: int = 50

    async def _fetch_sub(self, client: httpx.AsyncClient, sub: str) -> list[RawArticle]:
        url = f"https://www.reddit.com/r/{sub}/hot.json?limit={self.limit_per_sub}"
        try:
            r = await client.get(url, headers={"User-Agent": "upbit2-bot/0.1"}, timeout=10)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            logger.warning("reddit {} fetch 실패: {}", sub, e)
            return []

        out: list[RawArticle] = []
        for post in data.get("data", {}).get("children", []):
            d = post.get("data", {})
            # 일일 디스커션 / FAQ / 모더레이터 공지 등 스티키 글은 시그널 약함
            if d.get("stickied"):
                continue
            ts = d.get("created_utc")
            pub = datetime.utcfromtimestamp(ts) if ts else None
            title = (d.get("title") or "").strip()
            body = (d.get("selftext") or "")[:2000]
            permalink = d.get("permalink") or ""
            link = f"https://www.reddit.com{permalink}" if permalink else d.get("url", "")
            if not title or not link:
                continue
            out.append(
                RawArticle(
                    source=f"reddit/{sub}",
                    url=link,
                    title=title,
                    body=body,
                    published_at=pub,
                )
            )
        return out

    async def fetch(self) -> list[RawArticle]:
        async with httpx.AsyncClient() as client:
            all_posts: list[RawArticle] = []
            for sub in self.subreddits:
                all_posts.extend(await self._fetch_sub(client, sub))
        logger.info("[{}] fetched {} items", self.source_name, len(all_posts))
        return all_posts
