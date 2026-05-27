from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class SentimentScore(Base):
    """뉴스 한 건이 코인 N개에 영향을 줄 때, 코인별로 한 행씩 저장.

    pool 선정 / 매매 결정 시 (ticker, ts) 조건으로 빠르게 평균/추이를 구할 수 있게 함.
    """

    __tablename__ = "sentiment_scores"

    id: Mapped[int] = mapped_column(primary_key=True)
    news_id: Mapped[int] = mapped_column(ForeignKey("news_articles.id"), index=True)
    ticker: Mapped[str] = mapped_column(String(16), index=True)  # "KRW-BTC"
    sentiment: Mapped[float] = mapped_column(Float)
    impact_weight: Mapped[float] = mapped_column(Float, default=1.0)  # low=0.5/med=1/high=1.5
    ts: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


Index("ix_score_ticker_ts", SentimentScore.ticker, SentimentScore.ts)


class CoinPoolEntry(Base):
    """AI가 주기적으로 선정하는 매매 대상 풀."""

    __tablename__ = "coin_pool"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    ticker: Mapped[str] = mapped_column(String(16), index=True)
    rank: Mapped[int] = mapped_column()
    reason: Mapped[str] = mapped_column(String(512))


Index("ix_pool_batch_rank", CoinPoolEntry.batch_ts, CoinPoolEntry.rank)
