from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Float, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class NewsArticle(Base):
    __tablename__ = "news_articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    url: Mapped[str] = mapped_column(String(1024), unique=True)
    title: Mapped[str] = mapped_column(String(512))
    body: Mapped[Optional[str]] = mapped_column(Text, default=None)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # LLM analysis (nullable until analyzed)
    sentiment: Mapped[Optional[float]] = mapped_column(Float, default=None, index=True)
    impact: Mapped[Optional[str]] = mapped_column(String(16), default=None)  # low|medium|high
    tickers: Mapped[Optional[list]] = mapped_column(JSON, default=None)  # ["KRW-BTC", ...]
    summary_ko: Mapped[Optional[str]] = mapped_column(String(512), default=None)
    analyzed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=None)


Index("ix_news_published_sentiment", NewsArticle.published_at, NewsArticle.sentiment)
