"""CryptoPanic — 뉴스 애그리게이터 + 사용자 bullish/bearish 투표.

군중 투표를 곧바로 감성 점수로 변환해 Ollama 호출을 생략.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
from loguru import logger

from app.crawlers.base import BaseCrawler, RawArticle
from config.settings import settings

API_URL = "https://cryptopanic.com/api/v1/posts/"


def _sentiment_from_votes(votes: dict[str, Any]) -> tuple[float, str]:
    """
    votes 예: {"negative":2,"positive":47,"important":23,"liked":12,"disliked":1,"lol":0,"toxic":0,"saved":3,"comments":4}

    bull = positive + 사용자 호재성 시그널, bear = negative + ...
    """
    pos = int(votes.get("positive", 0))
    neg = int(votes.get("negative", 0))
    liked = int(votes.get("liked", 0))
    disliked = int(votes.get("disliked", 0))
    important = int(votes.get("important", 0))
    toxic = int(votes.get("toxic", 0))

    bull = pos + liked
    bear = neg + disliked + toxic
    total = bull + bear

    if total < 2:
        # 표본 너무 작음 → 중립
        return 0.0, ("low" if important < 5 else "medium")

    sentiment = (bull - bear) / total  # -1 ~ +1
    if important >= 15:
        impact = "high"
    elif important >= 5:
        impact = "medium"
    else:
        impact = "low"
    return round(sentiment, 3), impact


class CryptoPanicCrawler(BaseCrawler):
    source_name = "cryptopanic"
    page_size = 50  # 무료 플랜 최대치

    async def fetch(self) -> list[RawArticle]:
        if not settings.CRYPTOPANIC_API_KEY:
            return []

        params = {
            "auth_token": settings.CRYPTOPANIC_API_KEY,
            "public": "true",
            "filter": "hot",  # hot | rising | bullish | bearish | important | saved | lol
            "kind": "news",   # news + media (소셜은 제외)
        }
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.get(API_URL, params=params)
                r.raise_for_status()
                data = r.json()
        except Exception as e:
            logger.warning("CryptoPanic fetch 실패: {}", e)
            return []

        out: list[RawArticle] = []
        for post in data.get("results", []):
            votes = post.get("votes") or {}
            sentiment, impact = _sentiment_from_votes(votes)

            # currencies: [{"code":"BTC","title":"Bitcoin","slug":"bitcoin","url":"..."}]
            tickers = [
                f"KRW-{c.get('code', '').upper()}"
                for c in (post.get("currencies") or [])
                if c.get("code")
            ]

            title = (post.get("title") or "").strip()
            url = post.get("url") or ""
            if not (title and url):
                continue

            # published_at 형식: "2025-05-26T18:45:00Z"
            pub: datetime | None = None
            try:
                pub_str = post.get("published_at") or post.get("created_at")
                if pub_str:
                    pub = datetime.strptime(pub_str.replace("Z", ""), "%Y-%m-%dT%H:%M:%S")
            except Exception:
                pass

            # body 에 votes JSON을 사람 읽기 좋게 박아둠 (디버깅/뉴스 페이지 표시용)
            body = (
                f"[CryptoPanic votes] "
                f"positive={votes.get('positive', 0)} negative={votes.get('negative', 0)} "
                f"important={votes.get('important', 0)} liked={votes.get('liked', 0)} "
                f"disliked={votes.get('disliked', 0)}"
            )

            out.append(RawArticle(
                source=self.source_name,
                url=url,
                title=title,
                body=body,
                published_at=pub,
                precomputed_sentiment=sentiment,
                precomputed_tickers=tickers,
                precomputed_impact=impact,
                precomputed_summary_ko=f"군중 투표 {sentiment:+.2f} (👍{votes.get('positive',0)}/👎{votes.get('negative',0)}, ⭐{votes.get('important',0)})",
            ))

        logger.info("[{}] fetched {} items", self.source_name, len(out))
        return out
